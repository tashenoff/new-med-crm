"""
Doctors router - HTTP endpoints for doctor operations
Uses DoctorService, SalaryService, and StatisticsService for business logic
"""
from fastapi import APIRouter, HTTPException, Depends, status
from typing import List, Optional
from datetime import datetime
from bson import ObjectId

# Import doctor models
from models.doctor import (
    Doctor,
    DoctorCreate,
    DoctorUpdate,
    DoctorSchedule,
    DoctorScheduleCreate,
    DoctorScheduleUpdate,
    DoctorScheduleBulkUpdate,
    DoctorWithSchedule
)

from models.room import RoomSchedule

# Import auth dependencies
from models.auth import UserInDB, UserRole
from routers.auth import get_current_active_user, require_role
from database import db

# Import services
from services.doctor_service import DoctorService
from services.monthly_schedule import (
    MonthlyScheduleWrite, ensure_weekly_room_not_conflicting, get_monthly_plan, save_monthly_plan,
)
from services.period_schedule import SchedulePeriodWrite, get_period_schedule, save_period_schedule
from services.salary_service import SalaryService
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from compensation import COMPENSATION_FIELDS
from permission_policy import has_permission


def doctor_response(value, user):
    if has_permission(user, 'payroll_view'):
        return value
    private = set(COMPENSATION_FIELDS) | {'services', 'payment_mode', 'cashback_balance', 'total_cashback_earned', 'currency', 'consultation_currency'}
    def redact(item):
        if isinstance(item, list):
            return [redact(v) for v in item]
        if isinstance(item, dict):
            return {k: redact(v) for k, v in item.items() if k not in private}
        return item
    return JSONResponse(redact(jsonable_encoder(value)))
from services.statistics_service import StatisticsService

# Router
doctors_router = APIRouter(prefix="/doctors", tags=["Doctors"])


# Dependency to get services
def get_doctor_service():
    return DoctorService(db)

def get_salary_service():
    return SalaryService(db)

def get_statistics_service():
    return StatisticsService(db)


# ============================================================================
# Statistics Endpoints (MUST be before parameterized routes!)
# ============================================================================

@doctors_router.get("/statistics")
async def get_doctor_statistics(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DOCTOR])),
    service: StatisticsService = Depends(get_statistics_service)
):
    """Get overall doctor statistics"""
    return await service.get_doctor_statistics(date_from, date_to)


@doctors_router.get("/statistics/individual")
async def get_individual_doctor_statistics(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DOCTOR])),
    service: StatisticsService = Depends(get_statistics_service)
):
    """Get individual doctor statistics with working hours and utilization"""
    return await service.get_individual_doctor_statistics(date_from, date_to)


@doctors_router.get("/salary-report")
async def get_doctor_salary_report(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current_user: UserInDB = Depends(require_role([
        UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DOCTOR,
        UserRole.MARKETER, UserRole.ADMINISTRATOR,
    ])),
    service: SalaryService = Depends(get_salary_service),
    preview: bool = False,
):
    """Get doctor salary report with detailed commission calculations"""
    if not has_permission(current_user, 'payroll_view'):
        raise HTTPException(403, 'Payroll permission required')
    report = await service.get_doctor_salary_report(date_from, date_to)
    if not report["compensation_complete"] and preview is True:
        # Explicit preview only: never expose an incomplete accrual as payable.
        # Leave the strict endpoint unchanged for old clients and finance integrations.
        rows = []
        for original in report["salary_data"]:
            row = dict(original)
            if not row.get("compensation_complete"):
                for key in ("calculated_salary", "total_salary", "consultations_salary",
                            "treatment_plans_salary", "appointments_revenue",
                            "treatment_plans_revenue", "total_revenue"):
                    row[key] = None
            rows.append(row)
        confirmed = [row for row in rows if row.get("compensation_complete")
                     and row.get("calculated_salary") is not None]
        summary = {**report["summary"], "total_salary": None, "salary_percentage": None,
                   "total_revenue": None, "salary_total_complete": False,
                   "confirmed_salary": sum(row["calculated_salary"] for row in confirmed),
                   "confirmed_doctors": len(confirmed)}
        return {**report, "salary_data": rows, "summary": summary, "preview_only": True}
    if not report["compensation_complete"]:
        raise HTTPException(status_code=409, detail={
            "message": "Compensation report is incomplete; accounting data/settings must be resolved before payroll.",
            "accounting_blockers": report["accounting_blockers"],
        })
    return report


@doctors_router.get("/available/{appointment_date}", response_model=List[DoctorWithSchedule])
async def get_available_doctors(
    appointment_date: str,
    appointment_time: Optional[str] = None,
    current_user: UserInDB = Depends(get_current_active_user),
    service: DoctorService = Depends(get_doctor_service)
):
    """Get doctors available on a specific date and optionally time"""
    return doctor_response(await service.get_available_doctors(appointment_date, appointment_time), current_user)


# ============================================================================
# CRUD Endpoints
# ============================================================================

@doctors_router.post("", response_model=Doctor)
async def create_doctor(
    doctor: DoctorCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: DoctorService = Depends(get_doctor_service)
):
    """Create a new doctor"""
    if set(doctor.model_fields_set) & set(COMPENSATION_FIELDS) and not has_permission(current_user, 'payroll_view'):
        raise HTTPException(403, 'Payroll permission required to configure compensation')
    return doctor_response(await service.create_doctor(doctor), current_user)


@doctors_router.get("", response_model=List[Doctor])
async def get_doctors(
    current_user: UserInDB = Depends(get_current_active_user),
    service: DoctorService = Depends(get_doctor_service)
):
    """Get all active doctors"""
    return doctor_response(await service.get_doctors(), current_user)


@doctors_router.get("/{doctor_id}", response_model=Doctor)
async def get_doctor(
    doctor_id: str,
    current_user: UserInDB = Depends(get_current_active_user),
    service: DoctorService = Depends(get_doctor_service)
):
    """Get doctor by ID"""
    return doctor_response(await service.get_doctor_by_id(doctor_id), current_user)


@doctors_router.put("/{doctor_id}", response_model=Doctor)
async def update_doctor(
    doctor_id: str,
    doctor_update: DoctorUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: DoctorService = Depends(get_doctor_service)
):
    """Update doctor"""
    if set(doctor_update.model_fields_set) & set(COMPENSATION_FIELDS) and not has_permission(current_user, 'payroll_view'):
        raise HTTPException(403, 'Payroll permission required to configure compensation')
    return doctor_response(await service.update_doctor(doctor_id, doctor_update), current_user)


@doctors_router.delete("/{doctor_id}")
async def delete_doctor(
    doctor_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: DoctorService = Depends(get_doctor_service)
):
    """Soft delete doctor (mark as inactive)"""
    return await service.delete_doctor(doctor_id)


# ============================================================================
# Doctor Schedule Endpoints
# ============================================================================

@doctors_router.post("/{doctor_id}/schedule", response_model=DoctorSchedule)
async def create_doctor_schedule(
    doctor_id: str,
    schedule: DoctorScheduleCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN]))
):
    """Create a room-backed schedule using the same validation as the main form."""
    result = await create_doctor_schedule_with_room(
        DoctorScheduleWithRoomCreate(**{**schedule.dict(), "doctor_id": doctor_id}),
        current_user=current_user,
    )
    return DoctorSchedule(**result["doctor_schedule"])


@doctors_router.get("/{doctor_id}/schedule", response_model=List[DoctorSchedule])
async def get_doctor_schedule(
    doctor_id: str,
    current_user: UserInDB = Depends(get_current_active_user)
):
    """Get doctor's working schedule"""
    schedules = await db.doctor_schedules.find({
        "doctor_id": doctor_id,
        "is_active": True
    }).sort("day_of_week", 1).to_list(7)  # Max 7 days
    
    return [DoctorSchedule(**schedule) for schedule in schedules]


@doctors_router.get("/{doctor_id}/schedule-month")
async def get_doctor_schedule_month(
    doctor_id: str,
    month: str,
    current_user: UserInDB = Depends(get_current_active_user),
):
    return await get_monthly_plan(db, doctor_id, month)


@doctors_router.put("/{doctor_id}/schedule-month")
async def put_doctor_schedule_month(
    doctor_id: str,
    body: MonthlyScheduleWrite,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
):
    return await save_monthly_plan(db, doctor_id, body)


@doctors_router.get("/{doctor_id}/schedule-period")
async def get_doctor_schedule_period(doctor_id: str, date_from: str, date_to: str,
    current_user: UserInDB = Depends(get_current_active_user)):
    return await get_period_schedule(db, doctor_id, date_from, date_to)


@doctors_router.put("/{doctor_id}/schedule-period")
async def put_doctor_schedule_period(doctor_id: str, body: SchedulePeriodWrite,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN]))):
    return await save_period_schedule(db, doctor_id, body)


@doctors_router.put("/{doctor_id}/schedule/{schedule_id}", response_model=DoctorSchedule)
async def update_doctor_schedule(
    doctor_id: str,
    schedule_id: str,
    schedule_update: DoctorScheduleUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN]))
):
    """Update doctor's working schedule"""
    # Сначала получаем текущее расписание (до изменений) для поиска связанной записи в room_schedules
    current_schedule = await db.doctor_schedules.find_one({"id": schedule_id, "doctor_id": doctor_id})
    if not current_schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")
    
    update_dict = schedule_update.model_dump(exclude_none=True)
    prospective = {**current_schedule, **update_dict}
    start_time = datetime.strptime(prospective["start_time"], "%H:%M").time()
    end_time = datetime.strptime(prospective["end_time"], "%H:%M").time()
    if start_time >= end_time:
        raise HTTPException(400, "Время начала должно быть раньше времени окончания")
    old_room_query = {key: current_schedule[key] for key in
                      ("doctor_id", "day_of_week", "start_time", "end_time")}
    linked_room = await db.room_schedules.find_one(old_room_query)
    room_id = prospective.get("room_id") or (linked_room or {}).get("room_id")
    if room_id:
        room_queries = [{"id": room_id}, {"_id": room_id}]
        if ObjectId.is_valid(room_id):
            room_queries.append({"_id": ObjectId(room_id)})
        room = await db.rooms.find_one({"$or": room_queries, "is_active": True})
        if not room and ("room_id" in update_dict or prospective.get("is_active", True)):
            raise HTTPException(404, "Кабинет не найден")
        prospective["room_id"] = room_id
        update_dict["room_id"] = room_id
    if prospective.get("is_active", True):
        other = await db.doctor_schedules.find_one({
            "doctor_id": doctor_id, "day_of_week": prospective["day_of_week"],
            "is_active": True, "id": {"$ne": schedule_id}})
        if other:
            raise HTTPException(400, "Schedule already exists for this day")
        if room_id:
            await ensure_weekly_room_not_conflicting(db, room_id, doctor_id, prospective["day_of_week"],
                                                    start_time.strftime("%H:%M"), end_time.strftime("%H:%M"))
            schedules = await db.room_schedules.find({"room_id": room_id,
                "day_of_week": prospective["day_of_week"], "is_active": True}).to_list(None)
            for other in schedules:
                if linked_room and other == linked_room:
                    continue
                if start_time < datetime.strptime(other["end_time"], "%H:%M").time() and datetime.strptime(other["start_time"], "%H:%M").time() < end_time:
                    raise HTTPException(400, "Кабинет занят в это время")

    # Validate both projections before either is changed.
    update_dict["updated_at"] = datetime.utcnow()
    result = await db.doctor_schedules.update_one(
        {"id": schedule_id, "doctor_id": doctor_id}, {"$set": update_dict})
    if not result.matched_count:
        raise HTTPException(404, "Schedule not found")
    room_update = {key: prospective[key] for key in
                   ("day_of_week", "start_time", "end_time", "is_active") if key in prospective}
    room_update["updated_at"] = update_dict["updated_at"]
    if room_id:
        room_update["room_id"] = room_id
    if linked_room:
        room_query = {"id": linked_room["id"]} if linked_room.get("id") else old_room_query
        await db.room_schedules.update_one(room_query, {"$set": room_update})
    elif room_id:
        await db.room_schedules.insert_one(RoomSchedule(doctor_id=doctor_id, **room_update).dict())
    updated_schedule = await db.doctor_schedules.find_one({"id": schedule_id})
    return DoctorSchedule(**updated_schedule)


@doctors_router.put("/{doctor_id}/schedule/bulk")
async def bulk_update_doctor_schedules(
    doctor_id: str,
    bulk_update: DoctorScheduleBulkUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN]))
):
    """
    Bulk update multiple doctor schedule entries at once.
    Updates time and optionally room assignment for all specified schedule IDs.
    """
    if not bulk_update.schedule_ids:
        raise HTTPException(status_code=400, detail="Не указаны ID расписаний для обновления")
    
    if not bulk_update.start_time and not bulk_update.end_time:
        raise HTTPException(status_code=400, detail="Укажите время начала или окончания")
    
    # Validate time format
    try:
        if bulk_update.start_time:
            datetime.strptime(bulk_update.start_time, "%H:%M")
        if bulk_update.end_time:
            datetime.strptime(bulk_update.end_time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный формат времени. Используйте HH:MM")
    
    updated_count = 0
    room_updated_count = 0
    errors = []
    
    # Build update dict for doctor_schedules
    schedule_update_dict = {"updated_at": datetime.utcnow()}
    if bulk_update.start_time:
        schedule_update_dict["start_time"] = bulk_update.start_time
    if bulk_update.end_time:
        schedule_update_dict["end_time"] = bulk_update.end_time
    
    for schedule_id in bulk_update.schedule_ids:
        try:
            # Get current schedule to find related room_schedule
            current_schedule = await db.doctor_schedules.find_one({
                "id": schedule_id, 
                "doctor_id": doctor_id
            })
            
            if not current_schedule:
                errors.append(f"Расписание {schedule_id} не найдено")
                continue
            
            # Update doctor schedule
            result = await db.doctor_schedules.update_one(
                {"id": schedule_id, "doctor_id": doctor_id},
                {"$set": schedule_update_dict}
            )
            
            if result.modified_count > 0:
                updated_count += 1
            
            # Update related room_schedule if exists
            room_schedule_query = {
                "doctor_id": doctor_id,
                "day_of_week": current_schedule["day_of_week"],
                "start_time": current_schedule["start_time"],
                "end_time": current_schedule["end_time"],
                "is_active": True
            }
            
            room_update_dict = {"updated_at": datetime.utcnow()}
            if bulk_update.start_time:
                room_update_dict["start_time"] = bulk_update.start_time
            if bulk_update.end_time:
                room_update_dict["end_time"] = bulk_update.end_time
            if bulk_update.room_id:
                room_update_dict["room_id"] = bulk_update.room_id
            
            room_result = await db.room_schedules.update_one(
                room_schedule_query,
                {"$set": room_update_dict}
            )
            
            if room_result.modified_count > 0:
                room_updated_count += 1
                
        except Exception as e:
            errors.append(f"Ошибка обновления {schedule_id}: {str(e)}")
    
    return {
        "updated_count": updated_count,
        "room_updated_count": room_updated_count,
        "total_requested": len(bulk_update.schedule_ids),
        "errors": errors,
        "message": f"Обновлено {updated_count} из {len(bulk_update.schedule_ids)} записей расписания"
    }


@doctors_router.delete("/{doctor_id}/schedule/{schedule_id}")
async def delete_doctor_schedule(
    doctor_id: str,
    schedule_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN]))
):
    """Delete doctor's working schedule"""
    # Сначала получаем расписание для поиска связанной записи в room_schedules
    current_schedule = await db.doctor_schedules.find_one({"id": schedule_id, "doctor_id": doctor_id})
    if not current_schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")
    
    # Деактивируем doctor_schedule
    result = await db.doctor_schedules.update_one(
        {"id": schedule_id, "doctor_id": doctor_id}, 
        {"$set": {"is_active": False, "updated_at": datetime.utcnow()}}
    )
    
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Schedule not found")
    
    # ВАЖНО: Также деактивируем связанную запись в room_schedules
    room_schedule_query = {
        "doctor_id": doctor_id,
        "day_of_week": current_schedule["day_of_week"],
        "start_time": current_schedule["start_time"],
        "end_time": current_schedule["end_time"],
        "is_active": True
    }
    
    room_delete_result = await db.room_schedules.update_one(
        room_schedule_query,
        {"$set": {"is_active": False, "updated_at": datetime.utcnow()}}
    )
    
    if room_delete_result.modified_count > 0:
        print(f"Также деактивирована связанная запись в room_schedules для врача {doctor_id}")
    
    return {"message": "Schedule deleted successfully"}


# ============================================================================
# Combined Schedule Endpoint (Doctor + Room)
# ============================================================================

from pydantic import BaseModel

class DoctorScheduleWithRoomCreate(DoctorScheduleCreate):
    """Model for creating doctor schedule with room assignment"""
    doctor_id: str
    day_of_week: int
    start_time: str
    end_time: str



@doctors_router.post("/schedule/with-room")
async def create_doctor_schedule_with_room(
    schedule_data: DoctorScheduleWithRoomCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN]))
):
    """
    Create doctor's working schedule with automatic room assignment.
    A room assignment is required:
    - Checks room availability for the given day and time
    - Creates both doctor schedule and room schedule entries
    """
    doctor_id = schedule_data.doctor_id
    
    # Check if doctor exists
    search_queries = [
        {"id": doctor_id},
        {"_id": doctor_id}
    ]
    if len(doctor_id) == 24:
        try:
            search_queries.append({"_id": ObjectId(doctor_id)})
        except:
            pass
    
    doctor = await db.doctors.find_one({
        "$or": search_queries,
        "is_active": True
    })
    
    if not doctor:
        raise HTTPException(status_code=404, detail="Врач не найден")
    
    # Validate day_of_week (0-6)
    if schedule_data.day_of_week < 0 or schedule_data.day_of_week > 6:
        raise HTTPException(status_code=400, detail="Неверный день недели. Должен быть 0-6")
    
    # Validate time format
    try:
        start_dt = datetime.strptime(schedule_data.start_time, "%H:%M")
        end_dt = datetime.strptime(schedule_data.end_time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный формат времени. Используйте HH:MM")
    
    if start_dt >= end_dt:
        raise HTTPException(status_code=400, detail="Время начала должно быть раньше времени окончания")
    
    # Check for existing doctor schedule for this day
    existing_doctor_schedule = await db.doctor_schedules.find_one({
        "doctor_id": doctor_id,
        "day_of_week": schedule_data.day_of_week,
        "is_active": True
    })
    
    if existing_doctor_schedule:
        raise HTTPException(status_code=400, detail="У врача уже есть расписание на этот день")
    
    # If room_id provided, check room availability
    room_schedule_created = None
    if schedule_data.room_id:
        # Check room exists
        room_search_queries = [
            {"id": schedule_data.room_id},
            {"_id": schedule_data.room_id}
        ]
        if len(schedule_data.room_id) == 24:
            try:
                room_search_queries.append({"_id": ObjectId(schedule_data.room_id)})
            except:
                pass
        
        room = await db.rooms.find_one({
            "$or": room_search_queries,
            "is_active": True
        })
        
        if not room:
            raise HTTPException(status_code=404, detail="Кабинет не найден")
        
        await ensure_weekly_room_not_conflicting(db, schedule_data.room_id, doctor_id, schedule_data.day_of_week,
                                                start_dt.strftime("%H:%M"), end_dt.strftime("%H:%M"))

        # Check for time conflicts in the room
        conflicting_schedules = await db.room_schedules.find({
            "room_id": schedule_data.room_id,
            "day_of_week": schedule_data.day_of_week,
            "is_active": True,
            "$or": [
                # New schedule starts during existing schedule
                {
                    "start_time": {"$lte": schedule_data.start_time},
                    "end_time": {"$gt": schedule_data.start_time}
                },
                # New schedule ends during existing schedule
                {
                    "start_time": {"$lt": schedule_data.end_time},
                    "end_time": {"$gte": schedule_data.end_time}
                },
                # New schedule encompasses existing schedule
                {
                    "start_time": {"$gte": schedule_data.start_time},
                    "end_time": {"$lte": schedule_data.end_time}
                }
            ]
        }).to_list(None)
        
        if conflicting_schedules:
            # Get conflicting doctor info
            conflict_info = []
            for conflict in conflicting_schedules:
                conflict_doctor = await db.doctors.find_one({
                    "$or": [{"id": conflict["doctor_id"]}, {"_id": conflict["doctor_id"]}]
                })
                doctor_name = conflict_doctor["full_name"] if conflict_doctor else "Неизвестный врач"
                conflict_info.append(f"{doctor_name} ({conflict['start_time']}-{conflict['end_time']})")
            
            raise HTTPException(
                status_code=400, 
                detail=f"Кабинет занят в это время: {', '.join(conflict_info)}"
            )
        
        # Create room schedule
        room_schedule = RoomSchedule(
            room_id=schedule_data.room_id,
            doctor_id=doctor_id,
            day_of_week=schedule_data.day_of_week,
            start_time=schedule_data.start_time,
            end_time=schedule_data.end_time
        )
        await db.room_schedules.insert_one(room_schedule.dict())
        room_schedule_created = room_schedule
    
    # Create doctor schedule
    doctor_schedule = DoctorSchedule(
        room_id=schedule_data.room_id,
        doctor_id=doctor_id,
        day_of_week=schedule_data.day_of_week,
        start_time=schedule_data.start_time,
        end_time=schedule_data.end_time
    )
    await db.doctor_schedules.insert_one(doctor_schedule.dict())
    
    return {
        "doctor_schedule": doctor_schedule.dict(),
        "room_schedule": room_schedule_created.dict() if room_schedule_created else None,
        "message": "Расписание успешно создано"
    }


@doctors_router.get("/schedule/check-room-availability/{room_id}")
async def check_room_availability(
    room_id: str,
    day_of_week: int,
    start_time: str,
    end_time: str,
    current_user: UserInDB = Depends(get_current_active_user)
):
    """
    Check if a room is available for the given day and time.
    Returns available time slots and any conflicts.
    """
    # Get all schedules for this room on this day
    room_schedules = await db.room_schedules.find({
        "room_id": room_id,
        "day_of_week": day_of_week,
        "is_active": True
    }).sort("start_time", 1).to_list(None)
    
    conflicts = []
    for schedule in room_schedules:
        # Check for time overlap
        schedule_start = schedule["start_time"]
        schedule_end = schedule["end_time"]
        
        has_conflict = (
            (start_time >= schedule_start and start_time < schedule_end) or
            (end_time > schedule_start and end_time <= schedule_end) or
            (start_time <= schedule_start and end_time >= schedule_end)
        )
        
        if has_conflict:
            # Get doctor info
            doctor = await db.doctors.find_one({
                "$or": [{"id": schedule["doctor_id"]}, {"_id": schedule["doctor_id"]}]
            })
            conflicts.append({
                "doctor_name": doctor["full_name"] if doctor else "Неизвестный врач",
                "doctor_id": schedule["doctor_id"],
                "start_time": schedule_start,
                "end_time": schedule_end
            })
    
    return {
        "room_id": room_id,
        "day_of_week": day_of_week,
        "requested_time": f"{start_time}-{end_time}",
        "is_available": len(conflicts) == 0,
        "conflicts": conflicts,
        "existing_schedules": [
            {
                "doctor_id": s["doctor_id"],
                "start_time": s["start_time"],
                "end_time": s["end_time"]
            } for s in room_schedules
        ]
    }
