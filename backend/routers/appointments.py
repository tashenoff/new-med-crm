from crm.services.funnel_journal import FunnelLeadCollection
from services.attribution import checked_attribution, dimensions
from services.appointment_status_policy import guard_appointment_status
from services.appointment_scheduling import validate_booking, needs_booking_validation, resolve_booking_time
from services.monthly_schedule import effective_doctor_schedule, find_doctor_plan
from services.period_schedule import load_schedule_month
from services.service_report_operations import deposit_report_event, CLINIC_TZ
from services.appointment_creator import creator_fields, hide_creator_for_patient
from services.deposit_payment import deposit_payment_fields
from services.booking_deposit_refund import refunded_amount
from permission_policy import has_permission
from fastapi import APIRouter, HTTPException, Depends, status
from pydantic import BaseModel
from typing import List, Optional, Union
from datetime import datetime, date, timedelta, timezone
from enum import Enum
from motor.motor_asyncio import AsyncIOMotorDatabase
import uuid
from bson import ObjectId

# Import appointment models from models module
from models.appointment import (
    AppointmentStatus,
    Appointment,
    AppointmentCreate,
    AppointmentUpdate,
    AppointmentWithDetails
)

# Import auth models and dependencies
from models.auth import UserInDB, UserRole
from dependencies import get_current_active_user, require_role
from services.patient_status import refresh_patient_appointments_count
from services.treatment_plan_service import TreatmentPlanService
from services.accounting_ledger_service import AccountingLedgerService, patient_deposit_balance, money, is_ledger_plan

# Router
appointments_router = APIRouter(prefix="/appointments", tags=["Appointments"])

# Dependency to get database
def get_database() -> AsyncIOMotorDatabase:
    from database import db
    return db

# Additional enums specific to appointments router
class CancelReason(str, Enum):
    patient_request = "patient_request"
    doctor_unavailable = "doctor_unavailable"
    emergency = "emergency"
    other = "other"

# Additional models specific to appointments router
class AppointmentStatusUpdate(BaseModel):
    status: AppointmentStatus
    cancel_reason: Optional[CancelReason] = None
    notes: Optional[str] = None


def require_reserve_booking_access(user):
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.ADMINISTRATOR) or not (
        has_permission(user, "calendar_view") and has_permission(user, "calendar_edit")
    ):
        raise HTTPException(403, "Недостаточно прав для резервной записи")


class BookingTimeRequest(BaseModel):
    reserve_booking: bool = False
    doctor_id: str
    room_id: Optional[str] = None
    appointment_date: str
    appointment_time: str
    end_time: Optional[str] = None
    complex_id: Optional[str] = None


@appointments_router.post("/resolve-time")
async def resolve_new_booking_time(booking: BookingTimeRequest,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database)):
    """Read-only preview shared by calendar, CRM and WhatsApp booking forms."""
    if booking.reserve_booking:
        require_reserve_booking_access(current_user)
    resolved = await resolve_booking_time(db, booking.model_dump())
    return {key: resolved.get(key) for key in ("appointment_date", "appointment_time", "end_time")}


# Helper functions
def appointment_deposit_kzt(appointment):
    amount = money(appointment.get("deposit", 0), "appointment deposit")
    if appointment.get("deposit_type") == "percent":
        if amount > 100:
            raise HTTPException(409, "Invalid percentage appointment deposit")
        amount = (money(appointment.get("price"), "appointment price") * amount / 100).quantize(
            money("0.01", "cent"), rounding="ROUND_HALF_UP")
    return amount


def net_appointment_deposit_kzt(appointment):
    gross = appointment_deposit_kzt(appointment) if appointment.get("deposit") else money(0, "zero")
    net = gross - refunded_amount(appointment)
    if net < 0:
        raise HTTPException(409, "Refund exceeds stored original receipt")
    return net


def appointment_assignments(plans, appointment_id):
    assigned = {}
    for plan in plans:
        events = plan.get("accounting_events", [])
        if is_ledger_plan(plan):
            patient_deposit_balance(events, plan["id"])
        received = [event for event in events if event.get("kind") == "patient_deposit_received"
                    and event.get("appointment_id") == appointment_id]
        legacy = [entry for entry in plan.get("appointment_deposit_assignments", [])
                  if entry.get("appointment_id") == appointment_id]
        if len(received) > 1 or len(legacy) > 1:
            raise HTTPException(409, "Duplicate immutable appointment assignment")
        amounts = [money(entry["amount_kzt"], "appointment assignment") for entry in received + legacy]
        if amounts and (not amounts[0] or any(amount != amounts[0] for amount in amounts)):
            raise HTTPException(409, "Conflicting immutable appointment assignments")
        if not amounts and appointment_id in plan.get("appointment_ids", []):
            raise HTTPException(409, "Unlinked legacy appointment assignment cannot be replayed into ledger plans")
        if amounts:
            assigned[plan["id"]] = amounts[0]
    return assigned


async def release_unfunded_archived_claim(db, source_query, appointment_id, plan):
    # Archive is permanent in this workflow. Its CAS forbids any receipt, and
    # writers separately refuse archives. Release only an unfinished reservation
    # that lost the race; never edit the appointment's deposit or a paid plan.
    if (plan.get("consultation_archived_at") is None or plan.get("accounting_events")
            or appointment_assignments([plan], appointment_id)):
        return False
    await db.appointments.update_one(source_query, {
        "$pull": {"treatment_plan_deposit_claims": {"plan_id": plan["id"]}},
    })
    return True


async def reserve_appointment_deposit(db, source_query, appointment_id, plan_id, requested):
    # Reserve before the plan write. A failed plan write leaves an immutable claim
    # that the same appointment retry replays; another plan cannot spend it.
    for _ in range(5):
        source = await db.appointments.find_one(source_query)
        if not source:
            raise HTTPException(409, "Appointment deposit source disappeared")
        claims = source.get("treatment_plan_deposit_claims", [])
        plans = await db.treatment_plans.find({"patient_id": source["patient_id"]}).sort([
            ("created_at", 1), ("id", 1)]).to_list(None)
        if any(plan["id"] == plan_id and plan.get("consultation_archived_at") is not None for plan in plans):
            return money(0, "zero")
        assigned = appointment_assignments(plans, appointment_id)
        for claim in claims:
            amount = money(claim["amount_kzt"], "reserved appointment deposit")
            if not amount or not isinstance(claim.get("plan_id"), str) or not claim["plan_id"]:
                raise HTTPException(409, "Invalid immutable appointment reservation")
            if claim["plan_id"] in assigned and assigned[claim["plan_id"]] != amount:
                raise HTTPException(409, "Appointment reservation conflicts with immutable history")
            assigned[claim["plan_id"]] = amount
        available = net_appointment_deposit_kzt(source) - sum(assigned.values(), money(0, "zero"))
        if available < 0 or len({claim["plan_id"] for claim in claims}) != len(claims):
            raise HTTPException(409, "Appointment deposit reservations exceed actual receipt")
        previous = next((claim for claim in claims if claim["plan_id"] == plan_id), None)
        if previous:
            return money(previous["amount_kzt"], "reserved appointment deposit")
        if plan_id in assigned or source.get("status") == AppointmentStatus.CANCELLED:
            return money(0, "zero")
        amount = min(requested, available)
        if not amount:
            return amount
        query = dict(source_query, deposit=source.get("deposit"), deposit_type=source.get("deposit_type"),
                     price=source.get("price"), treatment_plan_deposit_claims=source.get("treatment_plan_deposit_claims"),
                     deposit_refunded_kzt=source.get("deposit_refunded_kzt"), status=source.get("status"))
        result = await db.appointments.update_one(query, {"$set": {
            "treatment_plan_deposit_claims": claims + [dict(plan_id=plan_id, amount_kzt=float(amount))]}})
        if result.matched_count:
            return amount
    raise HTTPException(409, "Concurrent appointment reservation; retry unchanged appointment")


async def reject_assigned_appointment_edit(db, appointment):
    if appointment.get("treatment_plan_deposit_claims"):
        raise HTTPException(409, "Assigned appointment deposit source is immutable")
    plans = await db.treatment_plans.find({"patient_id": appointment["patient_id"]}).sort([
        ("created_at", 1), ("id", 1)]).to_list(None)
    if appointment_assignments(plans, appointment["id"]):
        raise HTTPException(409, "Assigned appointment deposit source is immutable")


async def apply_deposit_to_treatment_plans(patient_id: str, deposit_amount: float, appointment_id: str, db: AsyncIOMotorDatabase, *, archive_retry=True):
    """Применить депозит записи к планам лечения пациента"""
    if not deposit_amount or deposit_amount <= 0:
        return
    
    reserved_plan_id = None
    try:
        # Находим все активные планы лечения пациента (не завершенные и не отмененные)
        active_plans = await db.treatment_plans.find({"patient_id": patient_id}).sort([
            ("created_at", 1), ("id", 1)]).to_list(None)
        source_query = {"id": appointment_id, "patient_id": patient_id}
        source = await db.appointments.find_one(source_query)
        if not source and ObjectId.is_valid(appointment_id):
            source_query = {"_id": ObjectId(appointment_id), "patient_id": patient_id}
            source = await db.appointments.find_one(source_query)
        if not source or appointment_deposit_kzt(source) != money(deposit_amount, "appointment deposit"):
            raise HTTPException(409, "Appointment deposit must match the actual stored receipt")
        async def record_receipt(plan_id, amount):
            reserved = await db.appointments.find_one(source_query)
            snapshot = ({ "payment_method_id": reserved["payment_type_id"],
                          "payment_method_name": reserved["payment_type_name"] }
                        if reserved and reserved.get("payment_type_id") and reserved.get("payment_type_name") else {})
            return await AccountingLedgerService(db).record_patient_deposit(
                plan_id, appointment_id, float(amount), "appointment:" + appointment_id, **snapshot)

        claims = {claim["plan_id"] for claim in source.get("treatment_plan_deposit_claims", [])}
        for archived in active_plans:
            if archived["id"] in claims and archived.get("consultation_archived_at") is not None:
                await release_unfunded_archived_claim(db, source_query, appointment_id, archived)
        assignments_by_plan = appointment_assignments(active_plans, appointment_id)
        assigned = sum(assignments_by_plan.values(), money(0, "zero"))
        remaining_deposit = net_appointment_deposit_kzt(source) - assigned
        if remaining_deposit < 0:
            raise HTTPException(409, "Appointment deposit is smaller than its immutable assignments")

        
        for plan in active_plans:
            reserved_plan_id = None
            if plan.get("consultation_archived_at") is not None:
                continue
            if is_ledger_plan(plan):
                balance = patient_deposit_balance(plan.get("accounting_events", []), plan["id"])
                if plan["id"] in assignments_by_plan:
                    continue
                pending = next((claim for claim in source.get("treatment_plan_deposit_claims", [])
                                if claim["plan_id"] == plan["id"]), None)
                if pending:
                    reserved_plan_id = plan["id"]
                    amount = await reserve_appointment_deposit(db, source_query, appointment_id, plan["id"],
                        money(pending["amount_kzt"], "reserved appointment deposit"))
                    if amount:
                        await record_receipt(plan["id"], amount)
                        remaining_deposit -= amount
                    continue
                if plan.get("status") in ("completed", "cancelled") or plan.get("payment_status") == "paid":
                    continue
                capacity = sum((money(row.get("total_price"), "total_price") - money(row.get("discount_amount", 0), "discount_amount")
                                for row in plan.get("services", [])), money(0, "zero")) - money(plan.get("paid_amount", 0), "paid_amount") - balance
                amount = min(remaining_deposit, max(money(0, "zero"), capacity))
                if amount:
                    reserved_plan_id = plan["id"]
                    amount = await reserve_appointment_deposit(db, source_query, appointment_id, plan["id"], amount)
                if amount:
                    await record_receipt(plan["id"], amount)
                    remaining_deposit -= amount
                continue
            if plan.get("status") in ("completed", "cancelled") or plan.get("payment_status") == "paid":
                continue
            if any(entry.get("appointment_id") == appointment_id for entry in plan.get("appointment_deposit_assignments", [])):
                continue
            if remaining_deposit <= 0:
                break
            
            total_cost = plan.get("total_cost", 0)
            paid_amount = plan.get("paid_amount", 0)
            current_deposit = plan.get("deposit_amount", 0)
            
            # Сколько еще нужно оплатить
            remaining_to_pay = total_cost - paid_amount - current_deposit
            
            if remaining_to_pay <= 0:
                continue
            
            # Сколько депозита применить к этому плану
            deposit_to_apply = float(min(remaining_deposit, money(remaining_to_pay, "remaining_to_pay")))
            reserved_plan_id = plan["id"]
            deposit_to_apply = float(await reserve_appointment_deposit(
                db, source_query, appointment_id, plan["id"], money(deposit_to_apply, "deposit_to_apply")))
            if not deposit_to_apply:
                continue
            remaining_deposit -= money(deposit_to_apply, "deposit_to_apply")
            
            # Обновляем план
            new_deposit_amount = current_deposit + deposit_to_apply
            new_total_paid = paid_amount + new_deposit_amount
            
            # Определяем новый статус оплаты
            if new_total_paid >= total_cost:
                new_payment_status = "paid"
            elif new_total_paid > 0:
                new_payment_status = "partially_paid"
            else:
                new_payment_status = "unpaid"
            
            # Добавляем ID записи к плану
            appointment_ids = plan.get("appointment_ids", [])
            if appointment_id not in appointment_ids:
                appointment_ids.append(appointment_id)
            assignments = plan.get("appointment_deposit_assignments", []) + [
                {"appointment_id": appointment_id, "amount_kzt": deposit_to_apply}]

            if any(service.get("is_complex") for service in plan.get("services", [])):
                balance = plan.get("deposit_balance")
                if balance is None:
                    balance = current_deposit
                result = await TreatmentPlanService(db).persist_payment_update(
                    {"id": plan["id"], "services": plan.get("services"),
                     "deposit_balance": plan.get("deposit_balance"),
                     "appointment_deposit_assignments": plan.get("appointment_deposit_assignments")},
                    {"deposit_amount": new_deposit_amount,
                     "deposit_balance": balance + deposit_to_apply,
                     "appointment_ids": appointment_ids,
                     "appointment_deposit_assignments": assignments,
                     "updated_at": datetime.utcnow()}
                )
                if not result.matched_count:
                    raise HTTPException(409, "Concurrent appointment assignment; retry")
                continue
            
            result = await TreatmentPlanService(db).persist_payment_update(
                {"id": plan["id"], "deposit_amount": plan.get("deposit_amount"),
                 "appointment_deposit_assignments": plan.get("appointment_deposit_assignments")},
                {
                    "deposit_amount": new_deposit_amount,
                    "payment_status": new_payment_status,
                    "appointment_ids": appointment_ids,
                    "appointment_deposit_assignments": assignments,
                    "updated_at": datetime.utcnow()
                }
            )
            if not result.matched_count:
                raise HTTPException(409, "Concurrent appointment assignment; retry")
            
            print(f"Депозит {deposit_to_apply}_tng применен к плану лечения {plan['id']} пациента {patient_id}")
        
        if remaining_deposit > 0:
            print(f"Остаток депозита {remaining_deposit}_tng будет применен к следующим планам лечения")
    
    except HTTPException as exc:
        if archive_retry and exc.status_code == 409 and reserved_plan_id:
            current = await db.treatment_plans.find_one({"id": reserved_plan_id})
            if current and await release_unfunded_archived_claim(db, source_query, appointment_id, current):
                return await apply_deposit_to_treatment_plans(
                    patient_id, deposit_amount, appointment_id, db, archive_retry=False)
        raise
    except Exception as e:
        raise HTTPException(503, "Patient deposit assignment failed; retry the appointment operation") from e


async def check_doctor_availability(doctor_id: str, appointment_date: str, appointment_time: str, db: AsyncIOMotorDatabase):
    """Check if doctor is available on the given date and time"""
    try:
        schedules = await effective_doctor_schedule(db, doctor_id, appointment_date)
        schedule = schedules[0] if schedules else None
        
        if not schedule:
            return False, f"Врач не работает в этот день недели"
        
        # Check if appointment time is within working hours
        appointment_time_obj = datetime.strptime(appointment_time, "%H:%M").time()
        start_time_obj = datetime.strptime(schedule["start_time"], "%H:%M").time()
        end_time_obj = datetime.strptime(schedule["end_time"], "%H:%M").time()
        
        if not (start_time_obj <= appointment_time_obj <= end_time_obj):
            return False, f"Врач не работает в это время. Рабочие часы: {schedule['start_time']}-{schedule['end_time']}"
        
        return True, "Врач доступен"
        
    except Exception as e:
        return False, f"Ошибка при проверке расписания: {str(e)}"


async def _send_appointment_notifications(db, existing, updated):
    """Разослать уведомления по правилам на основе перехода «было -> стало».
    Срабатывает на: неявку, отмену, завершение (обратная связь) и перенос записи.
    Срабатывает только при изменении (переходе), чтобы не слать повторно."""
    try:
        from services.notification_sender import NotificationSender
        patient = await db.patients.find_one({"id": (updated or existing).get("patient_id")})
        if not patient or not patient.get("phone"):
            return
        doctor_name = "Врач"
        doctor = await db.doctors.find_one({"id": (updated or existing).get("doctor_id")})
        if doctor:
            doctor_name = doctor.get("full_name", "Врач")
        cabinet_name = None
        rid = (updated or existing).get("room_id")
        if rid:
            room = await db.rooms.find_one({"id": rid})
            if room:
                cabinet_name = room.get("name", "")
        sender = NotificationSender(db)
        old_status = existing.get("status")
        new_status = updated.get("status")
        base = {
            "patient_phone": patient.get("phone"),
            "patient_name": patient.get("full_name") or patient.get("name", "Пациент"),
            "doctor_name": doctor_name,
            "appointment_date": updated.get("appointment_date", ""),
            "appointment_time": updated.get("appointment_time", ""),
            "cabinet": cabinet_name,
        }
        # Статусные переходы (только при реальной смене статуса)
        if new_status == AppointmentStatus.NO_SHOW.value and old_status != AppointmentStatus.NO_SHOW.value:
            await sender.send_appointment_no_show_notification(**base)
        elif new_status == AppointmentStatus.CANCELLED.value and old_status != AppointmentStatus.CANCELLED.value:
            await sender.send_appointment_cancelled_notification(**base)
        elif new_status == AppointmentStatus.COMPLETED.value and old_status != AppointmentStatus.COMPLETED.value:
            await sender.send_appointment_completed_notification(**base)
            # Запускаем опрос обратной связи (ждём оценку 1-10)
            try:
                from services.feedback_service import FeedbackService
                await FeedbackService(db).start_survey(
                    appointment=updated,
                    patient_name=base["patient_name"],
                    phone=base["patient_phone"],
                    doctor_name=base["doctor_name"],
                )
            except Exception as fe:
                print(f"Не удалось запустить опрос обратной связи: {fe}")
        # Перенос: изменилась дата или время
        if (updated.get("appointment_date") != existing.get("appointment_date")
                or updated.get("appointment_time") != existing.get("appointment_time")):
            await sender.send_appointment_rescheduled_notification(
                old_date=existing.get("appointment_date", ""),
                old_time=existing.get("appointment_time", ""),
                **base,
            )
    except Exception as e:
        print(f"Не удалось отправить уведомления: {str(e)}")


# Appointment endpoints
@appointments_router.post("", response_model=Appointment)


# Appointment endpoints
@appointments_router.post("", response_model=Appointment)
async def create_appointment(
    appointment: AppointmentCreate,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database)
):

    if appointment.reserve_booking:
        require_reserve_booking_access(current_user)
        if not appointment.room_id:
            raise HTTPException(400, "Выберите кабинет для резервной записи")

    # Check if patient exists
    # Пациенты могут иметь поле id, или быть старыми без id (только _id)
    try:
        patient = await db.patients.find_one({
            "$or": [
                {"id": appointment.patient_id},
                {"_id": appointment.patient_id},
                {"_id": ObjectId(appointment.patient_id)}  # Try as ObjectId
            ]
        })
    except:
        # If ObjectId conversion fails, search only by string id
        patient = await db.patients.find_one({"id": appointment.patient_id})
    
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    
    # Check if doctor exists - check multiple ID formats
    doctor_search_queries = [
        {"id": appointment.doctor_id},
        {"_id": appointment.doctor_id}
    ]
    if len(appointment.doctor_id) == 24:
        try:
            doctor_search_queries.append({"_id": ObjectId(appointment.doctor_id)})
        except:
            pass
    
    doctor = await db.doctors.find_one({
        "$or": doctor_search_queries,
        "is_active": True
    })
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")
    
    # Patients can only create appointments for themselves
    if current_user.role == UserRole.PATIENT and current_user.patient_id != appointment.patient_id:
        raise HTTPException(status_code=403, detail="You can only create appointments for yourself")
    
    appointment_dict = appointment.dict()
    if appointment.deposit and appointment.deposit > 0 and appointment.payment_type_id is not None:
        appointment_dict.update(await deposit_payment_fields(db, appointment.payment_type_id))
    appointment_dict.update(await checked_attribution(db, appointment_dict))

    # Резолюция кабинета, если не передан: берём room_schedule врача на этот день недели.
    # Без этого записи из комплексной услуги (room_id=None) при открытии в календаре
    # показывают пустой кабинет и врач не находится по расписанию.
    if not appointment_dict.get("room_id") and appointment_dict.get("doctor_id"):
        try:
            appointment_datetime = datetime.strptime(appointment.appointment_date, "%Y-%m-%d")
        except (TypeError, ValueError):
            appointment_datetime = None
        if appointment_datetime is not None:
            day = appointment_datetime.date().isoformat()
            monthly = await load_schedule_month(db, day)
            if find_doctor_plan(monthly, appointment.doctor_id, day) is not None:
                rows = await effective_doctor_schedule(db, appointment.doctor_id, day, monthly)
                room_sched = rows[0] if rows else None
            else:
                room_sched = await db.room_schedules.find_one({
                    "doctor_id": appointment.doctor_id,
                    "day_of_week": appointment_datetime.weekday(),
                    "is_active": True,
                })
            if room_sched and room_sched.get("room_id"):
                appointment_dict["room_id"] = room_sched["room_id"]

    appointment_dict = await resolve_booking_time(db, appointment_dict)
    guard_appointment_status(appointment.dict(), appointment.status)
    appointment_obj = Appointment(**appointment_dict)
    appointment_doc = {**appointment_obj.dict(), **creator_fields(current_user)}
    if (appointment_obj.deposit or 0) > 0 and current_user.role != UserRole.PATIENT:
        entry = deposit_report_event(appointment_doc, 0, appointment_deposit_kzt(appointment_doc),
                                     current_user.id, datetime.utcnow())
        if entry:
            appointment_doc["deposit_report_events"] = [entry]
    await db.appointments.insert_one(appointment_doc)

    if appointment_obj.status == AppointmentStatus.COMPLETED:
        await refresh_patient_appointments_count(db, appointment.patient_id)
    
    # Вычисляем фактическую сумму депозита
    deposit_amount = 0
    if appointment.deposit and appointment.deposit > 0:
        deposit_amount = float(appointment_deposit_kzt(appointment_obj.dict()))
        
        await apply_deposit_to_treatment_plans(
            patient_id=appointment.patient_id,
            deposit_amount=deposit_amount,
            appointment_id=appointment_obj.id,
            db=db
        )
        print(f"Депозит {deposit_amount}_tng из записи {appointment_obj.id} применен к планам лечения")
    
    # Синхронизируем с CRM - либо обновляем существующий лид, либо создаём новый
    try:
        # Поиск лида по номеру телефона пациента или по ID записи
        patient_phone = patient.get('phone')
        patient_name = patient.get('full_name') or patient.get('name', 'Пациент')
        
        if patient_phone:
            # Ищем лид с таким телефоном
            lead = await db.crm_leads.find_one({
                "phone": {"$regex": patient_phone[-9:]}  # Поиск по последним 9 цифрам
            })
            
            if lead:
                from crm.services.lead_service import LeadService
                lead = await LeadService(db).canonical_document(lead["id"])
            if lead and lead.get("status") not in ("rejected", "qualified", "lost"):
                # Обновляем существующий лид с данными о записи
                update_data = {
                    "converted_to_appointment_id": appointment_obj.id,
                    "converted_to_client_id": appointment.patient_id,
                    "appointment_price": appointment.price or 0,
                    "deposit_amount": deposit_amount,
                    "deposit_type": appointment.deposit_type,
                    "status": "contacted",  # Статус "Записан на приём"
                    "updated_at": datetime.utcnow()
                }
                
                await FunnelLeadCollection(db, cause='appointment_created').update_one(
                    {"id": lead["id"]},
                    {"$set": update_data, "$unset": {"kanban_column_id": ""}}
                )
                print(f"Лид {lead['id']} обновлен - статус 'Записан на приём', депозит {deposit_amount}_tng")
            elif not lead:
                # Создаём новый лид для пациента записанного через календарь
                lead_id = str(uuid.uuid4())
                
                # Определяем источник
                source = appointment_dict.get('source') or 'other'
                source_id = appointment_dict.get('source_id')
                
                # Разбираем ФИО на части
                name_parts = patient_name.split() if patient_name else []
                first_name = name_parts[0] if len(name_parts) > 0 else ''
                last_name = name_parts[1] if len(name_parts) > 1 else ''
                middle_name = ' '.join(name_parts[2:]) if len(name_parts) > 2 else ''
                
                new_lead = {
                    "id": lead_id,
                    "first_name": first_name,
                    "last_name": last_name,
                    "middle_name": middle_name,
                    "phone": patient_phone,
                    "email": patient.get('email', ''),
                    "source": source,
                    "source_id": source_id,
                    **{key: appointment_dict.get(key) for key in ('source_name', 'channel_id', 'channel_name', 'campaign_id', 'campaign_name')},
                    "status": "contacted",  # Статус "Записан на приём"
                    "description": f"Автоматически создан при записи через календарь",
                    "converted_to_client_id": appointment.patient_id,
                    "converted_to_appointment_id": appointment_obj.id,
                    "appointment_price": appointment.price or 0,
                    "deposit_amount": deposit_amount,
                    "deposit_type": appointment.deposit_type,
                    "created_at": datetime.utcnow(),
                    "updated_at": datetime.utcnow()
                }
                
                await FunnelLeadCollection(db, cause='appointment_created').insert_one(new_lead)
                print(f"Создан новый лид {lead_id} для пациента {patient_name} - статус 'Записан на приём'")
    except Exception as e:
        print(f"Не удалось синхронизировать с CRM: {str(e)}")
    
    # Отправка автоматических уведомлений
    try:
        from services.notification_sender import NotificationSender
        notification_sender = NotificationSender(db)
        
        # Получаем имя пациента
        patient_name = patient.get('full_name') or patient.get('name', 'Пациент')
        
        # Получаем имя врача
        doctor_name = doctor.get('full_name', 'Врач')
        
        # Получаем информацию о кабинете если указан
        cabinet_name = None
        if appointment_obj.room_id:
            room = await db.rooms.find_one({"id": appointment_obj.room_id})
            if room:
                cabinet_name = room.get('name', '')
        
        # Отправляем уведомление о создании записи
        await notification_sender.send_appointment_created_notification(
            patient_phone=patient.get('phone'),
            patient_name=patient_name,
            doctor_name=doctor_name,
            appointment_date=appointment_obj.appointment_date,
            appointment_time=appointment_obj.appointment_time,
            cabinet=cabinet_name,
            patient_id=appointment.patient_id, appointment_id=appointment_obj.id,
        )
    except Exception as e:
        # Не прерываем создание записи если не удалось отправить уведомление
        print(f"Не удалось отправить уведомление: {str(e)}")
    
    return appointment_obj


@appointments_router.get("", response_model=List[AppointmentWithDetails])
async def get_appointments(
    date_from: Optional[str] = None, 
    date_to: Optional[str] = None,
    patient_id: Optional[str] = None,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database)
):
    try:
        query = {}
        
        # Фильтр по patient_id из query параметра (для модальных окон HMS данных)
        if patient_id:
            query["patient_id"] = patient_id
        # Role-based filtering
        elif current_user.role == UserRole.PATIENT:
            query["patient_id"] = current_user.patient_id
        elif current_user.role == UserRole.DOCTOR:
            # ИСПРАВЛЕНИЕ: Ищем записи по doctor_id и также по _id врача
            # Это нужно для совместимости со старыми записями, где doctor_id мог быть MongoDB _id
            doctor_id = current_user.doctor_id
            if doctor_id:
                # Получаем информацию о враче чтобы найти его _id
                doctor = await db.doctors.find_one({
                    "$or": [
                        {"id": doctor_id},
                        {"_id": doctor_id}
                    ]
                })
                if doctor:
                    # Собираем все возможные ID врача для поиска записей
                    possible_ids = [doctor_id]
                    if doctor.get("_id") and str(doctor["_id"]) != doctor_id:
                        possible_ids.append(str(doctor["_id"]))
                    if doctor.get("id") and doctor["id"] != doctor_id:
                        possible_ids.append(doctor["id"])
                    
                    # Убираем дубликаты
                    possible_ids = list(set(possible_ids))
                    
                    if len(possible_ids) > 1:
                        query["doctor_id"] = {"$in": possible_ids}
                    else:
                        query["doctor_id"] = doctor_id
                else:
                    query["doctor_id"] = doctor_id
            else:
                # Если doctor_id не установлен, используем id пользователя
                query["doctor_id"] = current_user.id
        # Admins can see all appointments
        
        if date_from or date_to:
            date_query = {}
            if date_from:
                date_query["$gte"] = date_from
            if date_to:
                date_query["$lte"] = date_to
            query["appointment_date"] = date_query
        
        # Aggregate appointments with patient and doctor details
        pipeline = [
            {"$match": query},
            # Lookup patients - улучшенная логика
            {
                "$lookup": {
                    "from": "patients",
                    "let": {"patient_id_str": "$patient_id"},
                    "pipeline": [
                        {
                            "$match": {
                                "$expr": {
                                    "$or": [
                                        {"$eq": ["$id", "$$patient_id_str"]},
                                        {"$eq": [{"$toString": "$_id"}, "$$patient_id_str"]}
                                    ]
                                }
                            }
                        },
                        {
                            "$addFields": {
                                "full_name": {"$ifNull": ["$full_name", "$name"]}
                            }
                        },
                        {"$limit": 1}
                    ],
                    "as": "patient"
                }
            },
            # Lookup doctors - улучшенная логика для поддержки разных ID
            {
                "$lookup": {
                    "from": "doctors",
                    "let": {"doctor_id_str": "$doctor_id"},
                    "pipeline": [
                        {
                            "$match": {
                                "$expr": {
                                    "$or": [
                                        {"$eq": ["$id", "$$doctor_id_str"]},
                                        {"$eq": ["$_id", "$$doctor_id_str"]},
                                        {"$eq": [{"$toString": "$_id"}, "$$doctor_id_str"]}
                                    ]
                                }
                            }
                        },
                        {"$limit": 1}
                    ],
                    "as": "doctor"
                }
            },
            # Добавляем фильтры чтобы пропустить записи без пациента или врача
            {
                "$match": {
                    "patient": {"$ne": []},
                    "doctor": {"$ne": []}
                }
            },
            {"$unwind": "$patient"},
            {"$unwind": "$doctor"},
            {
                "$project": {
                    "_id": 0,
                    "id": 1,
                    "patient_id": 1,
                    "doctor_id": 1,
                    "room_id": {"$ifNull": ["$room_id", None]},
                    "appointment_date": 1,
                    "appointment_time": 1,
                    "end_time": {"$ifNull": ["$end_time", None]},
                    "price": {"$ifNull": ["$price", 0]},
                    "deposit_type": {"$ifNull": ["$deposit_type", None]},
                    "deposit": {"$ifNull": ["$deposit", None]},
                    "reserve_booking": {"$ifNull": ["$reserve_booking", False]},
                    "deposit_refunded_kzt": {"$ifNull": ["$deposit_refunded_kzt", 0]},
                    "payment_type_id": {"$ifNull": ["$payment_type_id", None]},
                    "payment_type_name": {"$ifNull": ["$payment_type_name", None]},
                    "source": {"$ifNull": ["$source", None]},
                    "source_id": {"$ifNull": ["$source_id", None]},
                    "source_name": {"$ifNull": ["$source_name", None]},
                    "channel_id": {"$ifNull": ["$channel_id", None]},
                    "channel_name": {"$ifNull": ["$channel_name", None]},
                    "campaign_id": {"$ifNull": ["$campaign_id", None]},
                    "campaign_name": {"$ifNull": ["$campaign_name", None]},
                    "status": 1,
                    "reason": {"$ifNull": ["$reason", ""]},
                    "notes": {"$ifNull": ["$notes", ""]},
                    "patient_notes": {"$ifNull": ["$patient_notes", ""]},
                    "created_by": 1,
                    "created_by_role": 1,
                    "creation_source": {"$ifNull": ["$creation_source", "unknown"]},
                    "created_at": 1,
                    "updated_at": 1,
                    "patient_name": "$patient.full_name",
                    "doctor_name": "$doctor.full_name",
                    "doctor_specialty": {
                        "$ifNull": [
                            {"$arrayElemAt": ["$doctor.specialties", 0]},
                            {"$ifNull": ["$doctor.specialty", ""]}
                        ]
                    },
                    "doctor_color": {"$ifNull": ["$doctor.calendar_color", "#3b82f6"]}
                }
            },
            {"$sort": {"appointment_date": 1, "appointment_time": 1}}
        ]
        
        print(f"Запрос appointments с query: {query}")
        appointments = await db.appointments.aggregate(pipeline).to_list(length=None if patient_id else 10000)
        print(f"Загружено {len(appointments)} appointments")
        
        return [AppointmentWithDetails(**hide_creator_for_patient(appointment, current_user)) for appointment in appointments]
    
    except Exception as e:
        print(f"Ошибка в get_appointments: {str(e)}")
        print(f"Тип ошибки: {type(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Ошибка при загрузке записей: {str(e)}")


@appointments_router.get("/creation-statistics")
async def appointment_creation_statistics(
    date_from: date, date_to: date,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
):
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPER_ADMIN) or not has_permission(current_user, "calendar_view"):
        raise HTTPException(403, "Clinic booking statistics require management access")
    if date_to < date_from or (date_to - date_from).days > 365 or date_to == date.max:
        raise HTTPException(422, "Select a creation period of at most 366 days")
    start = datetime.combine(date_from, datetime.min.time(), tzinfo=CLINIC_TZ).astimezone(timezone.utc)
    end = datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=CLINIC_TZ).astimezone(timezone.utc)
    rows = await db.appointments.aggregate([
        {"$match": {"created_at": {"$gte": start, "$lt": end}}},
        {"$group": {"_id": {"created_by": "$created_by", "role": "$created_by_role",
                            "source": "$creation_source"}, "count": {"$sum": 1}}},
    ]).to_list(None)
    counts = []
    for row in rows:
        identity = row["_id"]
        source = identity.get("source") or "unknown"
        if source == "staff" and not identity.get("created_by"):
            source = "unknown"
        counts.append({"created_by": identity.get("created_by") if source == "staff" else None,
                       "created_by_role": identity.get("role"),
                       "creation_source": source, "count": row["count"]})
    return {"date_from": date_from, "date_to": date_to, "timezone": str(CLINIC_TZ),
            "basis": "appointment_created_at", "coverage": "existing_appointments_including_cancelled_excludes_deleted",
            "total": sum(row["count"] for row in counts),
            "unknown_count": sum(row["count"] for row in counts if row["creation_source"] == "unknown"),
            "items": counts}


@appointments_router.get("/{appointment_id}", response_model=AppointmentWithDetails)
async def get_appointment(
    appointment_id: str,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database)
):
    pipeline = [
        {"$match": {"id": appointment_id}},
        # Lookup patients
        {
            "$lookup": {
                "from": "patients",
                "let": {"patient_id_str": "$patient_id"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$or": [
                                    {"$eq": ["$id", "$$patient_id_str"]},
                                    {"$eq": [{"$toString": "$_id"}, "$$patient_id_str"]}
                                ]
                            }
                        }
                    },
                    {
                        "$addFields": {
                            "full_name": {"$ifNull": ["$full_name", "$name"]}
                        }
                    }
                ],
                "as": "patient"
            }
        },
        # Lookup doctors - улучшенная логика
        {
            "$lookup": {
                "from": "doctors",
                "let": {"doctor_id_str": "$doctor_id"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$or": [
                                    {"$eq": ["$id", "$$doctor_id_str"]},
                                    {"$eq": ["$_id", "$$doctor_id_str"]},
                                    {"$eq": [{"$toString": "$_id"}, "$$doctor_id_str"]}
                                ]
                            }
                        }
                    },
                    {"$limit": 1}
                ],
                "as": "doctor"
            }
        },
        {"$unwind": "$patient"},
        {"$unwind": "$doctor"},
        {
            "$project": {
                "_id": 0,
                "id": 1,
                "patient_id": 1,
                "doctor_id": 1,
                "room_id": {"$ifNull": ["$room_id", None]},
                "appointment_date": 1,
                "appointment_time": 1,
                "end_time": {"$ifNull": ["$end_time", None]},
                "price": {"$ifNull": ["$price", None]},
                "deposit_type": {"$ifNull": ["$deposit_type", None]},
                "deposit": {"$ifNull": ["$deposit", None]},
                    "reserve_booking": {"$ifNull": ["$reserve_booking", False]},
                    "deposit_refunded_kzt": {"$ifNull": ["$deposit_refunded_kzt", 0]},
                "payment_type_id": {"$ifNull": ["$payment_type_id", None]},
                "payment_type_name": {"$ifNull": ["$payment_type_name", None]},
                "source": {"$ifNull": ["$source", None]},
                "source_id": {"$ifNull": ["$source_id", None]},
                "source_name": {"$ifNull": ["$source_name", None]},
                "channel_id": {"$ifNull": ["$channel_id", None]},
                "channel_name": {"$ifNull": ["$channel_name", None]},
                "campaign_id": {"$ifNull": ["$campaign_id", None]},
                "campaign_name": {"$ifNull": ["$campaign_name", None]},
                "status": 1,
                "reason": 1,
                "notes": 1,
                "patient_notes": {"$ifNull": ["$patient_notes", None]},
                "created_by": 1,
                "created_by_role": 1,
                "creation_source": {"$ifNull": ["$creation_source", "unknown"]},
                "created_at": 1,
                "updated_at": 1,
                "patient_name": "$patient.full_name",
                "doctor_name": "$doctor.full_name",
                "doctor_specialty": {
                        "$ifNull": [
                            {"$arrayElemAt": ["$doctor.specialties", 0]},
                            {"$ifNull": ["$doctor.specialty", None]}
                        ]
                    },
                    "doctor_color": "$doctor.calendar_color"
            }
        }
    ]
    
    appointments = await db.appointments.aggregate(pipeline).to_list(1)
    if not appointments:
        raise HTTPException(status_code=404, detail="Appointment not found")
    
    appointment = appointments[0]
    
    # Check access rights
    if current_user.role == UserRole.PATIENT and current_user.patient_id != appointment["patient_id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    elif current_user.role == UserRole.DOCTOR and current_user.doctor_id != appointment["doctor_id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    
    return AppointmentWithDetails(**hide_creator_for_patient(appointment, current_user))


@appointments_router.put("/{appointment_id}", response_model=Appointment)
async def update_appointment(
    appointment_id: str,
    appointment_update: AppointmentUpdate,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database)
):
    # Check if appointment exists
    existing = await db.appointments.find_one({"id": appointment_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Appointment not found")
    
    # Check access rights
    if current_user.role == UserRole.PATIENT:
        if current_user.patient_id != existing["patient_id"]:
            raise HTTPException(status_code=403, detail="Access denied")
        # Patients can only update limited fields
        allowed_fields = {"reason", "notes"}
        update_dict = {k: v for k, v in appointment_update.dict().items() 
                      if v is not None and k in allowed_fields}
    elif current_user.role == UserRole.DOCTOR:
        if current_user.doctor_id != existing["doctor_id"]:
            raise HTTPException(status_code=403, detail="Access denied")
        # Doctors can update more fields but not reassign to other doctors
        update_dict = {k: v for k, v in appointment_update.dict().items() if v is not None}
        if "doctor_id" in update_dict and update_dict["doctor_id"] != current_user.doctor_id:
            del update_dict["doctor_id"]  # Don't allow doctors to reassign appointments
    else:  # Admin
        update_dict = {k: v for k, v in appointment_update.dict().items() if v is not None}

    supplied = appointment_update.model_dump(exclude_unset=True)
    if current_user.role != UserRole.PATIENT and {'source_id', 'channel_id', 'campaign_id'}.intersection(supplied):
        update_dict.update(await checked_attribution(db, {key: supplied[key] for key in ('source_id', 'channel_id', 'campaign_id', 'source') if key in supplied}, existing))
    
    if ("status" in update_dict and update_dict["status"] != existing.get("status")) or (
            "appointment_date" in update_dict and update_dict["appointment_date"] != existing.get("appointment_date")):
        guard_appointment_status({**existing, **update_dict}, update_dict.get("status", existing.get("status")))

    prospective = {**existing, **update_dict}
    has_deposit = (prospective.get("deposit") or 0) > 0
    had_deposit = (existing.get("deposit") or 0) > 0
    receipt_fields = ("patient_id", "deposit", "deposit_type", "price", "payment_type_id")
    receipt_changed = any(key in update_dict and update_dict[key] != existing.get(key)
                          for key in receipt_fields)
    # Never undo a recorded return through a normal booking edit.
    if refunded_amount(existing) and (receipt_changed or prospective.get("status") != AppointmentStatus.CANCELLED):
        raise HTTPException(409, "Refunded booking is immutable; create a new appointment")
    if had_deposit and receipt_changed and (existing.get("status") == AppointmentStatus.CANCELLED or prospective.get("status") == AppointmentStatus.CANCELLED):
        raise HTTPException(409, "Use the dedicated booking refund instead of editing a cancelled receipt")
    query = {"id": appointment_id, "deposit_refunded_kzt": existing.get("deposit_refunded_kzt")}
    if receipt_changed:
        await reject_assigned_appointment_edit(db, existing)
        query.update({key: existing.get(key) for key in receipt_fields})
        query["treatment_plan_deposit_claims"] = existing.get("treatment_plan_deposit_claims")

        method_changed = prospective.get("payment_type_id") != existing.get("payment_type_id")
        method = prospective.get("payment_type_id")
        if has_deposit and (method_changed or (not had_deposit and method)):
            update_dict.update(await deposit_payment_fields(db, method))
        elif had_deposit and not has_deposit:
            update_dict.update(payment_type_id=None, payment_type_name=None)
        # The selected method, like the amount, cannot rewrite an assigned receipt.
        update_dict["deposit_assignment_pending"] = appointment_deposit_kzt({**existing, **update_dict}) > 0
    update_dict["updated_at"] = datetime.utcnow()
    
    prospective = {**existing, **update_dict}
    if needs_booking_validation(existing, prospective):
        if prospective.get("reserve_booking") or bool(existing.get("reserve_booking")) != bool(prospective.get("reserve_booking")):
            require_reserve_booking_access(current_user)
        await validate_booking(db, prospective, appointment_id)

    operation = {"$set": update_dict}
    if receipt_changed and current_user.role != UserRole.PATIENT:
        old_amount = appointment_deposit_kzt(existing) if had_deposit else 0
        new_amount = appointment_deposit_kzt(prospective) if has_deposit else 0
        source = prospective if new_amount > old_amount else existing
        entry = deposit_report_event(source, old_amount, new_amount, current_user.id, update_dict["updated_at"])
        if entry:
            operation["$push"] = {"deposit_report_events": entry}
    result = await db.appointments.update_one(query, operation)
    if not result.matched_count:
        raise HTTPException(409, "Concurrent appointment receipt assignment; retry edit")

    updated_appointment = await db.appointments.find_one({"id": appointment_id})

    # Retry only sources marked by this operation, never backfill historical
    # appointments on an unrelated save. Immutable claims replay failed writes.
    if updated_appointment.get("deposit_assignment_pending"):
        await apply_deposit_to_treatment_plans(updated_appointment["patient_id"],
            float(appointment_deposit_kzt(updated_appointment)), appointment_id, db)
        confirmed = {key: updated_appointment.get(key) for key in receipt_fields}
        result = await db.appointments.update_one({"id": appointment_id,
            "deposit_assignment_pending": True, **confirmed}, {"$set": {"deposit_assignment_pending": False}})
        if not result.matched_count:
            raise HTTPException(409, "Concurrent appointment deposit update; retry unchanged appointment")
        updated_appointment = await db.appointments.find_one({"id": appointment_id})

    if "status" in update_dict:
        await refresh_patient_appointments_count(db, updated_appointment["patient_id"])

    # Автоуведомления по переходу статуса/расписания (неявка, отмена, завершение, перенос)
    await _send_appointment_notifications(db, existing, updated_appointment)

    # Синхронизация статуса лида в CRM при изменении статуса записи
    if "status" in update_dict:
        try:
            from crm.services.lead_service import LeadService
            lead_service = LeadService(db)
            await lead_service.sync_lead_from_appointment_status(
                patient_id=updated_appointment["patient_id"],
                appointment_status=update_dict["status"],
                appointment_id=appointment_id
            )
        except Exception as e:
            print(f"Не удалось синхронизировать статус лида: {str(e)}")
    
    return Appointment(**updated_appointment)


@appointments_router.patch("/{appointment_id}/status", response_model=Appointment)
async def update_appointment_status(
    appointment_id: str,
    status_update: AppointmentStatusUpdate,
    current_user: UserInDB = Depends(get_current_active_user),
    db: AsyncIOMotorDatabase = Depends(get_database)
):
    """Обновить только статус записи"""
    existing = await db.appointments.find_one({"id": appointment_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Appointment not found")

    if refunded_amount(existing) and status_update.status != AppointmentStatus.CANCELLED:
        raise HTTPException(409, "Refunded booking cannot be reopened; create a new appointment")
    prospective = {**existing, "status": status_update.status}
    if needs_booking_validation(existing, prospective):
        if prospective.get("reserve_booking") or bool(existing.get("reserve_booking")) != bool(prospective.get("reserve_booking")):
            require_reserve_booking_access(current_user)
        await validate_booking(db, prospective, appointment_id)
    guard_appointment_status(existing, status_update.status)
    update_dict = status_update.model_dump(exclude_none=True)
    update_dict["updated_at"] = datetime.utcnow()

    result = await db.appointments.update_one(
        {"id": appointment_id, "deposit_refunded_kzt": existing.get("deposit_refunded_kzt")},
        {"$set": update_dict}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Appointment not found")

    updated_appointment = await db.appointments.find_one({"id": appointment_id})

    if "status" in update_dict:
        await refresh_patient_appointments_count(db, updated_appointment["patient_id"])

    # Автоуведомления по переходу статуса/расписания (неявка, отмена, завершение, перенос)
    await _send_appointment_notifications(db, existing, updated_appointment)

    # Синхронизация статуса лида в CRM при изменении статуса записи
    if "status" in update_dict:
        try:
            from crm.services.lead_service import LeadService
            lead_service = LeadService(db)
            await lead_service.sync_lead_from_appointment_status(
                patient_id=updated_appointment["patient_id"],
                appointment_status=update_dict["status"],
                appointment_id=appointment_id
            )
        except Exception as e:
            print(f"Не удалось синхронизировать статус лида: {str(e)}")

    return Appointment(**updated_appointment)


class BookingRefundRequest(BaseModel):
    amount_kzt: float
    payment_type_id: str


def require_booking_refund_access(user):
    if (user.role not in (UserRole.ADMIN, UserRole.ADMINISTRATOR, UserRole.SUPER_ADMIN)
            or not getattr(user, "id", None)
            or not all(has_permission(user, key) for key in ("calendar_view", "calendar_edit", "patients_view"))):
        raise HTTPException(403, "No permission to record a booking refund")


async def booking_refund_quote(db, appointment):
    if appointment.get("status") != AppointmentStatus.CANCELLED:
        raise HTTPException(409, "Сначала сохраните отмену записи.")
    gross = appointment_deposit_kzt(appointment) if appointment.get("deposit") else money(0, "zero")
    already = refunded_amount(appointment)
    if already:
        event = next(e for e in appointment["deposit_report_events"] if e["kind"] == "appointment_deposit_refund")
        return {"received_kzt": float(gross), "refundable_kzt": 0, "refunded_kzt": float(already),
                "refund": event, "payment_type_id": appointment.get("payment_type_id")}
    plans = await db.treatment_plans.find({"patient_id": appointment["patient_id"]}).to_list(None)
    assigned = appointment_assignments(plans, appointment["id"])
    claims = appointment.get("treatment_plan_deposit_claims") or []
    for claim in claims:
        key = claim.get("plan_id")
        if not key or assigned.get(key) != money(claim.get("amount_kzt"), "deposit reservation"):
            raise HTTPException(409, "Есть незавершённое зачисление предоплаты. Сначала завершите финансовую операцию.")
    if len({c["plan_id"] for c in claims}) != len(claims):
        raise HTTPException(409, "Conflicting deposit reservations")
    # Legacy balances may have consumed the booking receipt without source attribution.
    for plan in plans:
        if is_ledger_plan(plan):
            continue
        legacy = plan.get("appointment_deposit_assignments") or []
        if (plan.get("deposit_amount") or plan.get("deposit_balance")) and not legacy:
            raise HTTPException(409, "История старого депозита не позволяет безопасно определить остаток для возврата.")
        for row in plan.get("services", []):
            targets = row.get("components", []) if row.get("is_complex") else row.get("sessions", []) if row.get("is_course") and row.get("payment_type") == "per_session" else [row]
            if any(target.get("paid_from_deposit") for target in targets) and not legacy:
                raise HTTPException(409, "Предоплата могла быть использована для старого лечения.")
    assigned_total = sum(assigned.values(), money(0, "zero"))
    available = net_appointment_deposit_kzt(appointment) - assigned_total
    if available < 0:
        raise HTTPException(409, "Appointment assignments exceed original receipt")
    return {"received_kzt": float(gross), "assigned_kzt": float(assigned_total),
            "refundable_kzt": float(available), "refunded_kzt": 0,
            "payment_type_id": appointment.get("payment_type_id")}


@appointments_router.get("/{appointment_id}/deposit-refund")
async def get_booking_refund(appointment_id: str,
    current_user: UserInDB = Depends(get_current_active_user), db: AsyncIOMotorDatabase = Depends(get_database)):
    require_booking_refund_access(current_user)
    source = await db.appointments.find_one({"id": appointment_id})
    if not source:
        raise HTTPException(404, "Appointment not found")
    return await booking_refund_quote(db, source)


@appointments_router.post("/{appointment_id}/deposit-refund")
async def record_booking_refund(appointment_id: str, request: BookingRefundRequest,
    current_user: UserInDB = Depends(get_current_active_user), db: AsyncIOMotorDatabase = Depends(get_database)):
    require_booking_refund_access(current_user)
    source = await db.appointments.find_one({"id": appointment_id})
    if not source:
        raise HTTPException(404, "Appointment not found")
    quote = await booking_refund_quote(db, source)
    expected = money(request.amount_kzt, "refund amount")
    if quote["refunded_kzt"]:
        if expected == money(quote["refunded_kzt"], "refund amount") and request.payment_type_id == quote["refund"]["payment_method_id"]:
            return quote
        raise HTTPException(409, "Возврат уже оформлен.")
    if not expected or expected != money(quote["refundable_kzt"], "available refund"):
        raise HTTPException(409, "Доступный остаток изменился или уже зачислен в план лечения.")
    method = await deposit_payment_fields(db, request.payment_type_id)
    now = datetime.utcnow()
    event = {"kind": "appointment_deposit_refund", "event_id": str(uuid.uuid4()),
             "amount_kzt": -float(expected), "occurred_at": now,
             "recorded_by": current_user.id, "payment_method_id": method["payment_type_id"],
             "payment_method_name": method["payment_type_name"]}
    # Single-document CAS races with existing reservation/receipt/edit writers.
    fields = ("status", "patient_id", "deposit", "deposit_type", "price", "payment_type_id",
              "deposit_refunded_kzt", "treatment_plan_deposit_claims", "deposit_report_events", "updated_at")
    result = await db.appointments.update_one({"id": appointment_id, **{key: source.get(key) for key in fields}},
        {"$set": {"deposit_refunded_kzt": float(expected), "updated_at": now,
                  "deposit_report_events": (source.get("deposit_report_events") or []) + [event]}})
    if not result.matched_count:
        raise HTTPException(409, "Запись изменилась. Обновите данные перед повторным оформлением.")
    return await booking_refund_quote(db, await db.appointments.find_one({"id": appointment_id}))


@appointments_router.delete("/{appointment_id}")
async def delete_appointment(
    appointment_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    db: AsyncIOMotorDatabase = Depends(get_database)
):
    existing = await db.appointments.find_one({"id": appointment_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if refunded_amount(existing):
        raise HTTPException(409, "Refunded booking financial history cannot be deleted")
    await reject_assigned_appointment_edit(db, existing)
    query = {"id": appointment_id, "treatment_plan_deposit_claims": existing.get("treatment_plan_deposit_claims"), "deposit_refunded_kzt": existing.get("deposit_refunded_kzt")}
    query.update({key: existing.get(key) for key in ("patient_id", "deposit", "deposit_type", "price")})
    result = await db.appointments.delete_one(query)
    if result.deleted_count == 0:
        raise HTTPException(409, "Concurrent appointment receipt assignment; deletion blocked")
    await refresh_patient_appointments_count(db, existing.get("patient_id"))
    return {"message": "Appointment deleted successfully"}
