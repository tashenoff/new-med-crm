"""Atomic date-range overrides, layered over the existing monthly and weekly schedules."""
from copy import deepcopy
from datetime import timedelta
from bson import BSON
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from pymongo.errors import DuplicateKeyError
from services.monthly_schedule import parse_date, _id_query, TIME_FORMAT, INACTIVE_VISITS, visit_interval, find_doctor_plan, monthly_room_info

PERIOD_ID = "period-overrides-v1"
MAX_DAYS = 1830

class PeriodShift(BaseModel):
    room_id: str = Field(min_length=1, max_length=128)
    start_time: str
    end_time: str

    @field_validator("start_time", "end_time")
    @classmethod
    def valid_time(cls, value):
        if not TIME_FORMAT.fullmatch(value):
            raise ValueError("Time must be HH:MM")
        return value

class PeriodDay(BaseModel):
    date: str
    shifts: list[PeriodShift] = Field(max_length=12)

class SchedulePeriodWrite(BaseModel):
    date_from: str
    date_to: str
    revision: int = Field(ge=0)
    days: list[PeriodDay] = Field(max_length=MAX_DAYS)


def range_days(date_from, date_to):
    start, end = parse_date(date_from), parse_date(date_to)
    count = (end - start).days + 1
    if not 1 <= count <= MAX_DAYS:
        raise HTTPException(400, "Выберите корректный период не более пяти лет.")
    return [(start + timedelta(days=i)).isoformat() for i in range(count)]


async def period_snapshot(db):
    doc = await db.doctor_monthly_schedules.find_one({"_id": PERIOD_ID})
    return doc if doc and doc.get("_id") == PERIOD_ID else {"_id": PERIOD_ID, "revision": 0, "plans": []}


def merge_monthly_documents(documents, period, months):
    """Project the same date-specific layer into existing calendar/booking consumers."""
    docs = {doc["_id"]: deepcopy(doc) for doc in documents if doc["_id"] in months}
    for plan in period.get("plans", []):
        by_month = {}
        for day in plan["days"]:
            if day["date"][:7] in months:
                by_month.setdefault(day["date"][:7], []).append(day)
        for month, overrides in by_month.items():
            doc = docs.setdefault(month, {"_id": month, "revision": 0, "plans": []})
            base = next((p for p in doc["plans"] if p["doctor_id"] == plan["doctor_id"]), None)
            covered = {day["date"] for day in overrides}
            new_shifts = [dict(date=day["date"], **shift) for day in overrides for shift in day["shifts"]]
            if base is None:
                doc["plans"].append({"doctor_id": plan["doctor_id"], "covered_dates": sorted(covered), "shifts": new_shifts})
            else:
                base["shifts"] = [s for s in base["shifts"] if s["date"] not in covered] + new_shifts
                if "covered_dates" in base:
                    base["covered_dates"] = sorted(set(base["covered_dates"]) | covered)
    return [docs[m] for m in sorted(docs)]


async def effective_month_documents(db, date_from, date_to, *, snapshot=None):
    months = {day[:7] for day in range_days(date_from, date_to)}
    docs = await db.doctor_monthly_schedules.find({"_id": {"$gte": date_from[:7], "$lte": date_to[:7]}}).to_list(None)
    return merge_monthly_documents(docs, snapshot if snapshot is not None else await period_snapshot(db), months)


async def load_schedule_month(db, day):
    monthly = await db.doctor_monthly_schedules.find_one({"_id": day[:7]})
    docs = merge_monthly_documents([monthly] if monthly else [], await period_snapshot(db), {day[:7]})
    return docs[0] if docs else {}


async def get_period_schedule(db, doctor_id, date_from, date_to):
    days = range_days(date_from, date_to)
    doctor = await db.doctors.find_one(_id_query(doctor_id), {"id": 1})
    if not doctor:
        raise HTTPException(404, "Врач не найден.")
    doctor_id = doctor.get("id") or doctor_id
    snapshot = await period_snapshot(db)
    docs = {doc["_id"]: doc for doc in await effective_month_documents(db, date_from, date_to, snapshot=snapshot)}
    weekly = await db.doctor_schedules.find({"doctor_id": doctor_id,"is_active": True}).to_list(None)
    room_rows = await db.room_schedules.find({"doctor_id": doctor_id,"is_active": True}).to_list(None)
    rooms_by_time = {(row["day_of_week"],row["start_time"],row["end_time"]):row["room_id"] for row in room_rows}
    result = []
    for day in days:
        plan = find_doctor_plan(docs.get(day[:7], {}), doctor_id, day)
        rows = [r for r in plan["shifts"] if r["date"] == day] if plan is not None else [
            {**r, "room_id": r.get("room_id") or rooms_by_time.get((r["day_of_week"],r["start_time"],r["end_time"]))}
            for r in weekly if r["day_of_week"] == parse_date(day).weekday()]
        result.append({"date": day, "shifts": [
            {field: row.get(field) for field in ("room_id","start_time","end_time")}
            for row in sorted(rows, key=lambda r:r["start_time"])]})
    return {"date_from":date_from,"date_to":date_to,"revision":snapshot["revision"],"days":result}


async def save_period_schedule(db, doctor_id, body):
    days = range_days(body.date_from, body.date_to)
    doctor = await db.doctors.find_one(_id_query(doctor_id), {"id":1})
    if not doctor:
        raise HTTPException(404, "Врач не найден.")
    doctor_id = doctor.get("id") or doctor_id
    collection = db.doctor_monthly_schedules
    raw = await collection.find_one({"_id":PERIOD_ID})
    snapshot = raw or {"_id":PERIOD_ID,"revision":0,"plans":[]}
    if body.revision != snapshot["revision"]:
        raise HTTPException(409, "График уже изменился. Загрузите его заново.")
    if sorted(day.date for day in body.days) != days:
        raise HTTPException(400, "Передайте каждый день выбранного периода ровно один раз.")
    rooms_by_id, new_days = {}, []
    for day in sorted(body.days,key=lambda r:r.date):
        shifts = []
        previous_end = ""
        for shift in sorted(day.shifts,key=lambda r:r.start_time):
            if shift.start_time >= shift.end_time or shift.start_time < previous_end:
                raise HTTPException(400, f"{day.date}: смены врача пересекаются или неверно задано время.")
            previous_end = shift.end_time
            if shift.room_id not in rooms_by_id:
                room = await db.rooms.find_one(_id_query(shift.room_id), {"id":1})
                if not room:
                    raise HTTPException(404, f"{day.date}: кабинет не найден или отключён.")
                rooms_by_id[shift.room_id] = room.get("id") or shift.room_id
            shifts.append({**shift.model_dump(),"room_id":rooms_by_id[shift.room_id]})
        new_days.append({"date":day.date,"shifts":shifts})
    docs = await effective_month_documents(db,body.date_from,body.date_to,snapshot=snapshot)
    by_day = {day["date"]: day["shifts"] for day in new_days}
    room_ids = {s["room_id"] for day in new_days for s in day["shifts"]}
    weekly = await db.room_schedules.find({"room_id":{"$in":list(room_ids)},"is_active":True}).to_list(None) if room_ids else []
    doc_by_month = {doc["_id"]:doc for doc in docs}
    # Check other physicians' effective (not raw weekly) room assignments on each edited date.
    dated = {}
    for room_id in room_ids:
        rows,_ = monthly_room_info(room_id,docs,body.date_from,body.date_to)
        for row in rows:
            if row["doctor_id"] != doctor_id:
                dated.setdefault((room_id,row["date"]),[]).append(row)
    for day, shifts in by_day.items():
        doc = doc_by_month.get(day[:7],{})
        weekday = parse_date(day).weekday()
        for shift in shifts:
            room = shift["room_id"]
            candidates = dated.get((room,day),[]) + [
                row for row in weekly if row["room_id"]==room and row["doctor_id"]!=doctor_id
                and row["day_of_week"]==weekday and find_doctor_plan(doc,row["doctor_id"],day) is None]
            if any(shift["start_time"] < row["end_time"] and row["start_time"] < shift["end_time"] for row in candidates):
                raise HTTPException(409, f"{day}: кабинет занят другим врачом.")
    resources=[{"doctor_id":doctor_id}]
    if room_ids:
        resources.append({"room_id":{"$in":list(room_ids)}})
    visits=await db.appointments.find({"appointment_date":{"$gte":body.date_from,"$lte":body.date_to},
        "status":{"$nin":list(INACTIVE_VISITS)},"$or":resources}).to_list(None)
    for visit in visits:
        va,vb=visit_interval(visit)
        shifts=by_day[visit["appointment_date"]]
        intervals=[(visit_interval({"appointment_time":s["start_time"],"end_time":s["end_time"]}),s["room_id"]) for s in shifts]
        if visit["doctor_id"]==doctor_id:
            # An explicit reserve visit is allowed precisely because the doctor has no schedule.
            # Keeping the day off preserves that existing visit; adding a shift must contain it.
            conflict=not (visit.get("reserve_booking") and not shifts) and not any(
                a<=va<vb<=z and (not visit.get("room_id") or room==visit["room_id"]) for (a,z),room in intervals)
        else:
            conflict=any(room==visit.get("room_id") and a<vb and va<z for (a,z),room in intervals)
        if conflict:
            raise HTTPException(409,f"{visit['appointment_date']} в {visit['appointment_time']} уже есть запись. График не изменён.")
    # Store the whole requested interval in one CAS write. Outside dates and other doctors remain byte-for-byte unchanged.
    plans=deepcopy(snapshot["plans"])
    previous=next((plan for plan in plans if plan["doctor_id"]==doctor_id),None)
    if previous is None:
        previous={"doctor_id":doctor_id,"days":[]}
        plans.append(previous)
    previous["days"]=sorted([day for day in previous["days"] if not body.date_from<=day["date"]<=body.date_to]+new_days,key=lambda d:d["date"])
    next_doc={"_id":PERIOD_ID,"revision":snapshot["revision"]+1,"plans":plans}
    if len(BSON.encode(next_doc))>12*1024*1024:
        raise HTTPException(409,"Достигнут лимит сохранённых графиков. Обратитесь к администратору.")
    if raw:
        result=await collection.replace_one({"_id":PERIOD_ID,"revision":body.revision},next_doc)
        if not result.matched_count:
            raise HTTPException(409,"График изменён другим сотрудником. Повторите после обновления.")
    else:
        try:
            await collection.insert_one(next_doc)
        except DuplicateKeyError:
            raise HTTPException(409,"График изменён другим сотрудником. Повторите после обновления.") from None
    return {"date_from":body.date_from,"date_to":body.date_to,"revision":next_doc["revision"],"days":new_days}
