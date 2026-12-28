"""Recorded payments for the clinic's UI. Not an accounting-balance projection."""
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import InvalidOperation
from zoneinfo import ZoneInfo

from bson import ObjectId
from fastapi import HTTPException
from models.auth import UserRole
from permission_policy import has_permission
from reporting.service import RECEIPTS
from reporting.internal_principal import clinic_cash_allowed
from services.service_report_amounts import cents

CASH_EVENTS = tuple(sorted(RECEIPTS | {"plan_advance", "patient_deposit_received"}))
MAX_READ = 15_000
CLINIC_TZ = ZoneInfo("Asia/Almaty")
LEGACY_METHODS = {"cash": "Наличные", "card": "Карта", "terminal": "Терминал",
                  "qr": "QR", "transfer": "Перевод", "kaspi": "Kaspi"}
SUMMARY_ROLES = {UserRole.ADMIN, UserRole.SUPER_ADMIN}


def can_view_service_summary(user):
    return (user.role in SUMMARY_ROLES and has_permission(user, "statistics_view")
            and has_permission(user, "finance_view"))


def report_scope(user):
    if can_view_service_summary(user) and (user.role == UserRole.SUPER_ADMIN or clinic_cash_allowed(user)):
        return "all"
    if (user.id and user.role in (SUMMARY_ROLES | {UserRole.ADMINISTRATOR})
            and (has_permission(user, "patients_view") or can_view_service_summary(user))):
        return "mine"
    raise HTTPException(403, "Нет доступа к отчёту по оплатам")


def check_summary_scope(user):
    if not can_view_service_summary(user):
        raise HTTPException(403, "Сводка по всей клинике доступна руководителю")


def deposit_report_event(appointment, old_amount, new_amount, actor_id, now):
    """Called only by authenticated booking writers; same write as deposit change."""
    if new_amount == old_amount:
        return None
    return {
        "kind": "appointment_deposit" if not old_amount else "deposit_correction",
        "amount_kzt": float(new_amount - old_amount),
        "recorded_by": actor_id,
        "occurred_at": now,
        "payment_method_id": appointment.get("payment_type_id"),
        "payment_method_name": appointment.get("payment_type_name"),
    }


def period_bounds(year, month, day=None):
    if day is not None:
        start = datetime(day.year, day.month, day.day, tzinfo=CLINIC_TZ)
        return {"$gte": start.astimezone(timezone.utc), "$lt": (start + timedelta(days=1)).astimezone(timezone.utc)}
    start = datetime(year, month or 1, 1, tzinfo=CLINIC_TZ)
    end = datetime(year + (month is None or month == 12), 1 if month in (None, 12) else month + 1,
                   1, tzinfo=CLINIC_TZ)
    return {"$gte": start.astimezone(timezone.utc), "$lt": end.astimezone(timezone.utc)}


def recorded_row(value, kind, *, service_name=None, price_id=None):
    try:
        amount = cents(value.get("amount_kzt"))
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        raise HTTPException(409, "В журнале есть некорректная сумма") from None
    if not amount:
        return None
    at = value["occurred_at"]
    at = at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at
    return {
        "occurred_at": at.astimezone(CLINIC_TZ).isoformat(timespec="milliseconds"),
        "kind": kind, "_cents": amount, "_actor": value.get("recorded_by"),
        "_method_id": value.get("payment_method_id"),
        "_legacy_method": value.get("payment_method"),
        "_method_name": value.get("payment_method_name"),
        "_sort": at.astimezone(timezone.utc),
        "service_name": service_name, "_price_id": price_id,
    }


async def read_limit(cursor):
    rows = await cursor.to_list(MAX_READ + 1)
    if len(rows) > MAX_READ:
        raise HTTPException(422, "Слишком много операций. Выберите более короткий период.")
    return rows


def event_pipeline(field, conditions, project):
    return [
        {"$match": {field: {"$elemMatch": conditions}}},
        {"$unwind": "$" + field},
        {"$match": {field + "." + key: value for key, value in conditions.items()}},
        {"$project": project},
        {"$limit": MAX_READ + 1},
    ]


def service_position(plan, event):
    row_id, service_id = event.get("service_row_id"), event.get("service_id")
    for row in plan.get("services", []):
        if row_id and row.get("service_row_id") == row_id:
            return row.get("service_name"), row.get("service_id") or service_id
    if service_id:
        names = {row.get("service_name") for row in plan.get("services", []) if row.get("service_id") == service_id}
        if len(names) == 1:
            return names.pop(), service_id
    return None, None


def is_incoming(row):
    return row["kind"] not in ("historical_deposit", "deposit_correction") and row["_cents"] > 0


def price_group(row):
    name = (row["service_name"] or "").strip()
    if row["kind"] == "appointment_deposit":
        return ("unassigned", "deposit"), "Депозиты без позиции прайса"
    if row["kind"] == "plan_advance" and not name:
        return ("unassigned", "advance"), "Авансы без позиции прайса"
    if not name:
        return ("unassigned", "payment"), "Оплаты без позиции прайса"
    price_id = row["_price_id"]
    if price_id:
        return ("price", str(price_id)), name
    return ("name", name.casefold()), name


def incoming_for_day(rows, methods, *, include_price=False):
    groups = {}
    prices = {}
    excluded = {}
    refunds = {}
    for row in rows:
        token, kind, amount = row["_method_token"], row["kind"], row["_cents"]
        if not is_incoming(row):
            if kind == "appointment_deposit_refund" and amount < 0:
                entry = refunds.setdefault(token, {"id": token, "name": methods[token], "refunded_minor": 0, "count": 0})
                entry["refunded_minor"] -= amount
                entry["count"] += 1
                continue
            reason = kind if kind in ("historical_deposit", "deposit_correction") else "unverified_negative"
            entry = excluded.setdefault(reason, {"kind": reason, "count": 0, "amount_minor": 0})
            entry["amount_minor"] += amount
            entry["count"] += 1
            continue
        method_name = methods[token]
        entry = groups.setdefault(token, {"id": token, "name": method_name,
                                           "received_minor": 0, "count": 0})
        entry["received_minor"] += amount
        entry["count"] += 1
        if include_price:
            group_key, group_name = price_group(row)
            group = prices.setdefault(group_key, {"id": ":".join(group_key), "name": group_name,
                                                  "received_minor": 0, "count": 0})
            group["name"] = min(group["name"], group_name, key=lambda name: (name.casefold(), name))
            group["received_minor"] += amount
            group["count"] += 1
    return {
        **({"price_positions": sorted(prices.values(), key=lambda group: (
            group["id"].startswith("unassigned:"), -group["received_minor"], group["name"].casefold(), group["id"]
        ))} if include_price else {}),
        "methods": sorted(groups.values(), key=lambda group: group["name"].casefold()),
        "excluded": sorted(excluded.values(), key=lambda entry: entry["kind"]),
        "refunded_minor": sum(group["refunded_minor"] for group in refunds.values()),
        "refund_methods": sorted(refunds.values(), key=lambda group: group["name"].casefold()),
        "received_minor": sum(group["received_minor"] for group in groups.values()),
        "count": sum(group["count"] for group in groups.values()),
    }


async def employee_names(db, clinic, clinic_match, authors):
    """Clinic cashiers can be selected even with no payments in the chosen period."""
    roles = [role.value for role in SUMMARY_ROLES | {UserRole.ADMINISTRATOR}]
    author_ids = sorted(authors)
    legacy_ids = author_ids + [ObjectId(key) for key in author_ids if ObjectId.is_valid(key)]
    accounts = await read_limit(db.users.find(
        {"$and": [clinic_match, {"$or": [
            {"role": {"$in": roles}, "is_active": {"$ne": False}},
            {"id": {"$in": author_ids}},
            {"_id": {"$in": legacy_ids}},
        ]}]},
        {"id": 1, "full_name": 1, "login": 1, "role": 1, "is_active": 1}))
    account_ids = [str(row.get("id") or row["_id"]) for row in accounts]
    staff = {row["_id"]: row for row in await read_limit(db.staff.find(
        {"_id": {"$in": account_ids}}, {"clinic_id": 1, "role": 1, "is_active": 1}))} if account_ids else {}
    names = {}
    for key, account in zip(account_ids, accounts):
        member = staff.get(key)
        if member and member.get("clinic_id", clinic) != clinic:
            continue
        # Keep former staff selectable when they actually accepted a payment.
        if key not in authors and (not account.get("is_active", True) or
                (member and (not member.get("is_active", True) or member.get("role") != account.get("role")))):
            continue
        names[key] = account.get("full_name") or account.get("login")
    return names


async def load_report(db, *, scope, user_id, year, month, method_id, actor_id, page, page_size, day=None):
    if scope != "all" and actor_id is not None and actor_id != user_id:
        raise HTTPException(403, "Доступны только свои платежи")
    actor = user_id if scope == "mine" else None
    period = period_bounds(year, month, day)
    owner = {"recorded_by": actor} if actor else {}
    kinds = [kind for kind in CASH_EVENTS if not actor or kind != "patient_deposit_received"]
    plan_rows = await read_limit(db.treatment_plans.aggregate(event_pipeline(
        "accounting_events", {"kind": {"$in": kinds}, "occurred_at": period, **owner},
        {"_id": 0, "accounting_events": 1, "services.service_row_id": 1,
         "services.service_id": 1, "services.service_name": 1})))
    booking_rows = await read_limit(db.appointments.aggregate(event_pipeline(
        "deposit_report_events", {"occurred_at": period, **owner}, {"_id": 0, "deposit_report_events": 1})))
    # A legacy writer saved explicit top-ups here, independent of current ledger advances.
    clinic = os.environ.get("APP_CLINIC_ID", os.environ.get("CONSENT_CLINIC_ID", "clinic"))
    clinic_match = {"$or": [{"clinic_id": clinic}, {"clinic_id": {"$exists": False}}]}
    legacy_query = {"type": "deposit_topup", "paid_at": period, **clinic_match,
                    **({"paid_by_id": actor} if actor else {})}
    legacy_rows = await read_limit(db.payment_logs.find(legacy_query,
        {"_id": 0, "amount": 1, "payment_method": 1, "paid_at": 1, "paid_by_id": 1,
         "clinic_id": 1}).limit(MAX_READ + 1))

    old_source_ids = {entry["accounting_events"].get("appointment_id") for entry in plan_rows
                      if entry["accounting_events"]["kind"] == "patient_deposit_received"}
    recorded_sources = set()
    if old_source_ids:
        originals = db.appointments.find(
            {"id": {"$in": sorted(value for value in old_source_ids if value)},
             "deposit_report_events.kind": "appointment_deposit"}, {"_id": 0, "id": 1})
        recorded_sources = {row["id"] for row in await read_limit(originals)}

    rows = []
    for plan in plan_rows:
        event = plan["accounting_events"]
        kind = event["kind"]
        if kind == "patient_deposit_received":
            if not event.get("appointment_id") or event["appointment_id"] in recorded_sources:
                continue
            # The old ledger saved the system assigning funds, not the employee receiving them.
            event = {**event, "recorded_by": None}
            kind = "historical_deposit"
        name, price_id = service_position(plan, event)
        rows.append(recorded_row(event, kind, service_name=name, price_id=price_id))
    for booking in booking_rows:
        event = booking["deposit_report_events"]
        rows.append(recorded_row(event, event["kind"]))
    for payment in legacy_rows:
        rows.append(recorded_row({"occurred_at": payment["paid_at"], "amount_kzt": payment.get("amount"),
                                  "recorded_by": payment.get("paid_by_id"),
                                  "payment_method": payment.get("payment_method")}, "plan_advance"))
    rows = [row for row in rows if row is not None]
    if len(rows) > MAX_READ:
        raise HTTPException(422, "Слишком много операций. Выберите более короткий период.")

    # Resolve a current name only when the receipt has no historical label.
    method_keys = {key for row in rows for key in (row["_method_id"], row["_legacy_method"]) if key}
    method_catalog = await read_limit(db.payment_types.find(
        {"$and": [clinic_match, {"$or": [{"is_active": True}, {"id": {"$in": sorted(method_keys)}}]}]},
        {"_id": 0, "id": 1, "name": 1, "is_active": 1}))
    method_names = {method["id"]: method["name"] for method in method_catalog if method.get("id") and method.get("name")}
    catalog_ids_by_name = defaultdict(list)
    for key, name in method_names.items():
        catalog_ids_by_name[name.strip().casefold()].append(key)
    display_methods = {method["id"]: method["name"] for method in method_catalog
                       if method.get("is_active") and method.get("id") and method.get("name")}
    names = await employee_names(db, clinic, clinic_match,
                                 {row["_actor"] for row in rows if row["_actor"]}) if scope == "all" else {}
    selected = []
    for row in rows:
        owner_id, key, legacy, name = (row.pop(field) for field in
                                       ("_actor", "_method_id", "_legacy_method", "_method_name"))
        if not key and legacy in method_names:
            key = legacy
        known_label = name or method_names.get(key) or LEGACY_METHODS.get(legacy) or legacy
        if not key and known_label:
            ids = catalog_ids_by_name[known_label.strip().casefold()]
            if len(ids) == 1:
                key = ids[0]
        token = ("id:" + key) if key else ("name:" + known_label.casefold()) if known_label else "unknown"
        label = known_label or "Не указан"
        if key:
            display_methods.setdefault(key, label)
        row.update(payment_method=label, _method_token=token)
        if scope == "all":
            row["employee"] = names.get(owner_id) or "Не указан"
        if (not method_id or token == method_id) and (not actor_id or owner_id == actor_id):
            selected.append(row)
    methods = {"id:" + key: label for key, label in display_methods.items()}
    for row in rows:
        methods.setdefault(row["_method_token"], row["payment_method"])
    if method_id and method_id not in methods:
        raise HTTPException(422, "Неизвестный способ оплаты")
    daily = incoming_for_day(selected, methods, include_price=True) if day is not None else None
    if daily is not None and scope == "all" and (actor_id or method_id):
        clinic = incoming_for_day(rows, methods)
        daily["clinic_received_minor"] = clinic["received_minor"]
        daily["clinic_count"] = clinic["count"]
    if day is not None:
        selected = [row for row in selected if is_incoming(row) or row["kind"] == "appointment_deposit_refund"]
    selected.sort(key=lambda row: row["_sort"], reverse=True)
    total = sum(row["_cents"] for row in selected)
    items = selected[(page - 1) * page_size:page * page_size]
    for row in items:
        row["amount"] = row.pop("_cents") / 100
        row.pop("_method_token")
        row.pop("_sort")
        row.pop("_price_id")
    return {
        "scope": scope, "items": items, "count": len(selected), "total": total / 100, "page": page,
        **({"day": day.isoformat(), "daily": daily} if day is not None else {}),
        "payment_methods": [{"id": key, "name": label} for key, label in
                            sorted(methods.items(), key=lambda entry: entry[1].casefold())],
        "employees": [{"id": key, "name": label} for key, label in
                      sorted(names.items(), key=lambda entry: (entry[1] or "").casefold()) if label] if scope == "all" else [],
    }
