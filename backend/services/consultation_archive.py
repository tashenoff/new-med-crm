"""A declined estimate is neither deletion nor a financial reversal."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

ACTIVE_CONSULTATION_PLAN = {"consultation_archived_at": None}
ARCHIVED_DETAIL = "Консультация в архиве. Оплатить или изменить этот расчёт нельзя."
FINANCE_FIELDS = ("paid_amount", "deposit_amount", "deposit_balance", "extra_deposit", "advance_balance_kzt",
                  "paid_from_deposit", "cash_amount", "amount_paid")
STARTED_STATES = {"completed", "done", "in_progress", "performed", "started", "partially_completed"}


def require_unarchived(document):
    if document.get("consultation_archived_at") is not None:
        raise HTTPException(409, ARCHIVED_DETAIL)


def has_money(value):
    if value is None or value == "":
        return False
    try:
        number = Decimal(str(value))
        return not number.is_finite() or number != 0
    except (InvalidOperation, ValueError):
        return True


def already_used(document):
    """Use exact stored evidence, including legacy rows, not estimated amounts."""
    if (any(document.get(key) for key in ("accounting_events", "appointment_deposit_assignments",
            "appointment_ids", "payments", "receipts", "payment_date", "paid_at", "started_at", "completed_at",
            "performed_at", "completion_date", "paid", "is_paid", "completed", "is_completed", "performed",
            "historical_receipt_ids", "historical_accrual_ids", "appointment_id"))
            or any(has_money(document.get(key)) for key in (*FINANCE_FIELDS, "quantity_completed", "completed_units"))
            or document.get("payment_status") not in (None, "", "unpaid", "pending", "overdue")
            or document.get("status") in STARTED_STATES or document.get("execution_status") in STARTED_STATES):
        return True
    return any(already_used(row)
               for key in ("services", "components", "sessions") for row in (document.get(key) or []))


async def archive_consultation(db, sheet_id, user_id):
    sheet = await db.consultation_sheets.find_one({"id": sheet_id})
    if not sheet:
        return False

    links = await db.treatment_plans.find({"consultation_sheet_id": sheet_id}).limit(2).to_list(2)
    if len(links) > 1 or (links and links[0].get("patient_id") != sheet["patient_id"]):
        raise HTTPException(409, "Не удалось однозначно определить связанный план. Задолженность не меняли.")
    now = datetime.now(timezone.utc)
    if not links:
        if sheet.get("treatment_services"):
            raise HTTPException(409, "У листа с расчётом не найден связанный план. Задолженность не меняли.")
        if sheet.get("archived_at") is not None:
            return True
        # No services, no financial object to mark. Coordinate with any first service edit.
        result = await db.consultation_sheets.update_one(
            {"id": sheet_id, "archived_at": None, "updated_at": sheet.get("updated_at"),
             "treatment_services": sheet.get("treatment_services")},
            {"$set": {"archived_at": now, "archived_by": user_id, "updated_at": now}})
    else:
        plan = links[0]
        if plan.get("consultation_archived_at") is not None:
            return True
        if ((plan.get("status") not in (None, "", "draft", "approved", "pending", "cancelled"))
                or (plan.get("execution_status") not in (None, "", "pending", "cancelled"))
                or already_used(plan)
                or await db.payment_logs.find_one({"plan_id": plan["id"]}, {"_id": 1})
                or await db.payments.find_one({"plan_id": plan["id"]}, {"_id": 1})
                or await db.salary_accruals.find_one({"plan_id": plan["id"]}, {"_id": 1})
                or await db.appointments.find_one(
                    {"patient_id": sheet["patient_id"], "$or": [
                        {"treatment_plan_deposit_claims.plan_id": plan["id"]},
                        {"treatment_plan_id": plan["id"]},
                    ]}, {"_id": 1})):
            raise HTTPException(409, "Нельзя архивировать расчёт: есть оплата, депозит, запись на лечение или выполненная услуга.")
        # The plan is authoritative for both history and financial views. One write;
        # no period where the sheet says archived but the charge still appears.
        snapshot = {key: plan.get(key) for key in (
            "updated_at", "services", "accounting_events", "status", "execution_status", "payment_status",
            "appointment_ids", "appointment_deposit_assignments", "payment_date", "started_at", "completed_at",
            *FINANCE_FIELDS)}
        result = await db.treatment_plans.update_one(
            {"_id": plan["_id"], "consultation_sheet_id": sheet_id,
             **ACTIVE_CONSULTATION_PLAN, **snapshot},
            {"$set": {"consultation_archived_at": now, "consultation_archived_by": user_id, "updated_at": now}})
    if not result.matched_count:
        raise HTTPException(409, "Расчёт изменился. Обновите карточку и проверьте данные перед архивированием.")
    return True
