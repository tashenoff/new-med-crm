"""Date-specific monthly schedules without rewriting recurring weekly templates."""
import re
from datetime import date, datetime, timedelta, timezone

from bson import ObjectId
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from pymongo.errors import DuplicateKeyError

INACTIVE_VISITS = ("cancelled", "no_show")
MONTH_FORMAT = re.compile(r"20\d\d-(0[1-9]|1[0-2])\Z")
DATE_FORMAT = re.compile(r"20\d\d-\d\d-\d\d\Z")
TIME_FORMAT = re.compile(r"([01]\d|2[0-3]):[0-5]\d\Z")


def parse_date(value):
    try:
        if not DATE_FORMAT.fullmatch(value):
            raise ValueError
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(400, "Некорректная дата. Формат: ГГГГ-ММ-ДД.") from None


def month_bounds(month):
    if not MONTH_FORMAT.fullmatch(month):
        raise HTTPException(400, "Выберите месяц в формате ГГГГ-ММ.")
    first = date.fromisoformat(f"{month}-01")
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1)


class MonthlyShift(BaseModel):
    date: str
    room_id: str = Field(min_length=1, max_length=128)
    start_time: str
    end_time: str

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_time(cls, value):
        if not TIME_FORMAT.fullmatch(value):
            raise ValueError("Укажите время в формате ЧЧ:ММ")
        return value

    @field_validator("room_id")
    @classmethod
    def validate_room(cls, value):
        if not value.strip():
            raise ValueError("Выберите кабинет")
        return value.strip()


class MonthlyScheduleWrite(BaseModel):
    month: str
    revision: int = Field(ge=0)
    # null restores the underlying weekly plan, not an all-days-off monthly plan.
    shifts: list[MonthlyShift] | None = Field(max_length=31)


def _id_query(value):
    ids = [{"id": value}, {"_id": value}]
    if ObjectId.is_valid(value):
        ids.append({"_id": ObjectId(value)})
    return {"$or": ids, "is_active": True}


def visit_interval(visit):
    def minutes(value):
        parsed = datetime.strptime(value, "%H:%M")
        return parsed.hour * 60 + parsed.minute
    try:
        start = minutes(visit["appointment_time"])
        end = minutes(visit["end_time"]) if visit.get("end_time") else start + 30
    except (ValueError, TypeError, KeyError):
        raise HTTPException(409, "Проверьте время уже существующей записи.") from None
    return start, end


def _as_row(doctor_id, shift):
    return {**shift, "id": f"monthly:{doctor_id}:{shift['date']}",
            "doctor_id": doctor_id, "day_of_week": parse_date(shift["date"]).weekday(),
            "is_active": True}


def find_doctor_plan(document, doctor_id):
    return next((plan for plan in document.get("plans", []) if plan["doctor_id"] == doctor_id), None)


async def get_monthly_plan(db, doctor_id, month):
    month_bounds(month)
    doc = await db.doctor_monthly_schedules.find_one({"_id": month}) or {}
    plan = find_doctor_plan(doc, doctor_id)
    return {"month": month, "revision": doc.get("revision", 0),
            "shifts": plan["shifts"] if plan is not None else None}


async def monthly_plans_for_range(db, date_from, date_to):
    lower, upper = parse_date(date_from), parse_date(date_to)
    if upper < lower or (upper - lower).days > 92:
        raise HTTPException(400, "Укажите период не длиннее 93 дней.")
    return await db.doctor_monthly_schedules.find({
        "_id": {"$gte": date_from[:7], "$lte": date_to[:7]},
    }).to_list(None)


def monthly_room_info(room_id, documents, date_from, date_to):
    rows, overrides = [], []
    for doc in documents:
        override = {"month": doc["_id"], "doctor_ids": []}
        for plan in doc["plans"]:
            doctor_id = plan["doctor_id"]
            override["doctor_ids"].append(doctor_id)
            rows.extend(_as_row(doctor_id, shift) for shift in plan["shifts"]
                        if shift["room_id"] == room_id and date_from <= shift["date"] <= date_to)
        overrides.append(override)
    return rows, overrides


async def effective_room_schedule(db, room_id, day, weekly_rows):
    date_str = parse_date(day).isoformat()
    doc = await db.doctor_monthly_schedules.find_one({"_id": date_str[:7]})
    rows, overrides = monthly_room_info(room_id, [doc] if doc else [], date_str, date_str)
    excluded = set(overrides[0]["doctor_ids"]) if overrides else set()
    weekday = parse_date(day).weekday()
    return sorted(rows + [row for row in weekly_rows if row["doctor_id"] not in excluded
                          and row["day_of_week"] == weekday], key=lambda row: row["start_time"])


async def effective_doctor_schedule(db, doctor_id, day, monthly=None):
    """An existing monthly plan owns that month, including its days off."""
    check = parse_date(day)
    if monthly is None:
        monthly = await db.doctor_monthly_schedules.find_one({"_id": day[:7]}) or {}
    plan = find_doctor_plan(monthly, doctor_id)
    if plan is not None:
        return [_as_row(doctor_id, shift) for shift in plan["shifts"] if shift["date"] == day]
    return await db.doctor_schedules.find({
        "doctor_id": doctor_id, "day_of_week": check.weekday(), "is_active": True,
    }).sort("start_time", 1).to_list(None)


async def ensure_weekly_room_not_conflicting(db, room_id, doctor_id, weekday, start, end):
    """A new weekly rule must not double-book a room on an already-planned date."""
    today = datetime.now(timezone(timedelta(hours=5))).date()
    docs = await db.doctor_monthly_schedules.find({"_id": {"$gte": today.strftime("%Y-%m")}}).to_list(None)
    for doc in docs:
        if any(plan["doctor_id"] == doctor_id for plan in doc["plans"]):
            continue
        for plan in doc["plans"]:
            for shift in plan["shifts"]:
                day = parse_date(shift["date"])
                if (day >= today and day.weekday() == weekday and shift["room_id"] == room_id
                    and start < shift["end_time"] and shift["start_time"] < end):
                    raise HTTPException(409, f"{day:%d.%m.%Y}: кабинет занят по месячному графику.")


async def _weekly_rooms_for_doctor(db, doctor_id):
    return await db.room_schedules.find({"doctor_id": doctor_id, "is_active": True}).to_list(None)


async def save_monthly_plan(db, doctor_id, request):
    start, end = month_bounds(request.month)
    doctor = await db.doctors.find_one(_id_query(doctor_id), {"id": 1})
    if not doctor:
        raise HTTPException(404, "Врач не найден.")
    doctor_id = doctor.get("id") or doctor_id

    collection = db.doctor_monthly_schedules
    doc = await collection.find_one({"_id": request.month})
    if request.revision != (doc or {}).get("revision", 0):
        raise HTTPException(409, "График уже изменили. Загрузите его заново.")
    plans = (doc or {}).get("plans", [])
    others = [plan for plan in plans if plan["doctor_id"] != doctor_id]
    shifts = None if request.shifts is None else []
    if shifts is None:
        weekly_rooms = await _weekly_rooms_for_doctor(db, doctor_id)
        weekly_doctor = await db.doctor_schedules.find({"doctor_id": doctor_id, "is_active": True}).to_list(None)
        by_time = {(row["day_of_week"], row["start_time"], row["end_time"]): row["room_id"]
                   for row in weekly_rooms}
        templates = [{**row, "room_id": row.get("room_id") or by_time.get(
            (row["day_of_week"], row["start_time"], row["end_time"]))} for row in weekly_doctor]
        new_rows = []
        for index in range((end - start).days):
            day = start + timedelta(days=index)
            new_rows.extend({**row, "date": day.isoformat()} for row in templates
                            if row["day_of_week"] == day.weekday())
    else:
        seen = set()
        available_ids = {}
        for incoming in request.shifts:
            day = parse_date(incoming.date)
            if not start <= day < end or incoming.date in seen:
                raise HTTPException(400, "Каждая дата должна быть в выбранном месяце и встречаться один раз.")
            if incoming.start_time >= incoming.end_time:
                raise HTTPException(400, f"{day:%d.%m.%Y}: окончание должно быть позже начала.")
            seen.add(incoming.date)
            if incoming.room_id not in available_ids:
                room = await db.rooms.find_one(_id_query(incoming.room_id), {"id": 1})
                if not room:
                    raise HTTPException(404, f"{day:%d.%m.%Y}: кабинет не найден или отключён.")
                available_ids[incoming.room_id] = room.get("id") or incoming.room_id
            shifts.append({**incoming.model_dump(), "room_id": available_ids[incoming.room_id]})
        shifts.sort(key=lambda s: s["date"])
        new_rows = shifts

    rooms = sorted({row["room_id"] for row in new_rows if row.get("room_id")})
    weekly = await db.room_schedules.find({"room_id": {"$in": rooms}, "is_active": True}).to_list(None) if rooms else []
    overridden = {plan["doctor_id"] for plan in plans} | {doctor_id}
    monthly_other = [shift for plan in others for shift in plan["shifts"] if shift["room_id"] in rooms]
    for row in new_rows:
        room_id = row.get("room_id")
        day = parse_date(row["date"])
        if room_id and (any(
            r["room_id"] == room_id and r["doctor_id"] not in overridden and r["day_of_week"] == day.weekday()
            and row["start_time"] < r["end_time"] and r["start_time"] < row["end_time"] for r in weekly
        ) or any(
            r["room_id"] == room_id and r["date"] == row["date"]
            and row["start_time"] < r["end_time"] and r["start_time"] < row["end_time"] for r in monthly_other
        )):
            raise HTTPException(409, f"{day:%d.%m.%Y}: кабинет уже занят в это время.")

    resources = [{"doctor_id": doctor_id}] + ([{"room_id": {"$in": rooms}}] if rooms else [])
    visits = await db.appointments.find({
        "appointment_date": {"$gte": start.isoformat(), "$lt": end.isoformat()},
        "status": {"$nin": list(INACTIVE_VISITS)}, "$or": resources,
    }, {"doctor_id": 1, "room_id": 1, "appointment_date": 1, "appointment_time": 1, "end_time": 1}).to_list(None)
    for visit in visits:
        rows = [row for row in new_rows if row["date"] == visit["appointment_date"]]
        if visit.get("doctor_id") != doctor_id:
            rows = [row for row in rows if row.get("room_id") == visit.get("room_id")]
            if not rows:
                continue
        va, vb = visit_interval(visit)
        bounds = [(visit_interval({"appointment_time": row["start_time"], "end_time": row["end_time"]}),
                   row.get("room_id")) for row in rows]
        if visit.get("doctor_id") == doctor_id:
            incompatible = not any(a <= va < vb <= b and (
                not visit.get("room_id") or room_id == visit["room_id"]
            ) for (a, b), room_id in bounds)
        else:
            incompatible = any(a < vb and va < b for (a, b), _ in bounds)
        if incompatible:
            when = parse_date(visit["appointment_date"]).strftime("%d.%m.%Y")
            raise HTTPException(409, f"{when} в {visit['appointment_time']} уже есть запись. Она не изменена.")

    new_plans = others + ([{"doctor_id": doctor_id, "shifts": shifts}] if shifts is not None else [])
    new_revision = request.revision + 1
    snapshot = {"_id": request.month, "revision": new_revision, "plans": new_plans}
    if doc:
        result = await collection.replace_one({"_id": request.month, "revision": request.revision}, snapshot)
        if result.matched_count == 0:
            raise HTTPException(409, "График уже изменили. Загрузите его заново.")
    else:
        try:
            await collection.insert_one(snapshot)
        except DuplicateKeyError:
            raise HTTPException(409, "График уже изменили. Загрузите его заново.") from None
    return {"month": request.month, "revision": new_revision, "shifts": shifts}
