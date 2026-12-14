"""Run against an isolated in-memory Mongo stand-in:
python -m pytest --noconftest tests/test_monthly_doctor_schedule.py
Test dependency: mongomock-motor==0.0.36 (plus pytest-asyncio).
"""
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from routers import doctors, rooms
from models.auth import UserRole
from services.appointment_scheduling import resolve_booking_time, validate_booking
from services.monthly_schedule import (
    MonthlyScheduleWrite, effective_doctor_schedule, effective_room_schedule,
    ensure_weekly_room_not_conflicting, get_monthly_plan, save_monthly_plan,
)
from services.room_service import RoomService

pytestmark = pytest.mark.asyncio
MONTH = "2028-02"
TUE = "2028-02-29"


def shift(day=TUE, room="b", start="10:00", end="15:00"):
    return {"date": day, "room_id": room, "start_time": start, "end_time": end}


def request(*entries, revision=0, month=MONTH):
    return MonthlyScheduleWrite(month=month, revision=revision, shifts=list(entries))


async def fixture():
    db = AsyncMongoMockClient()["monthly_schedule_test_memory"]
    stamp = datetime(2026, 12, 14)
    await db.doctors.insert_many([{"id": i, "full_name": i, "is_active": True} for i in ("d1", "d2")])
    await db.rooms.insert_many([{"id": i, "name": i, "is_active": True, "number": None,
        "description": None, "created_at": stamp, "updated_at": stamp} for i in ("a", "b")])
    weekly = {"id": "weekly", "doctor_id": "d1", "day_of_week": 1, "start_time": "09:00",
              "end_time": "12:00", "room_id": "a", "is_active": True}
    await db.doctor_schedules.insert_one(dict(weekly))
    await db.room_schedules.insert_one(dict(weekly))
    return db


def booking(day=TUE, start="10:00", end="10:30", doctor="d1", room="b", status="confirmed", **more):
    return {"appointment_date": day, "appointment_time": start, "end_time": end,
            "doctor_id": doctor, "room_id": room, "status": status, **more}


async def test_leap_day_and_boundaries():
    db = await fixture()
    created = await save_monthly_plan(db, "d1", request(shift()))
    assert created["revision"] == 1
    assert await get_monthly_plan(db, "d1", MONTH) == created
    assert (await effective_doctor_schedule(db, "d1", TUE))[0]["room_id"] == "b"
    assert await effective_doctor_schedule(db, "d1", "2028-02-22") == []
    assert (await effective_doctor_schedule(db, "d1", "2028-03-07"))[0]["room_id"] == "a"
    assert await db.doctor_schedules.count_documents({}) == 1


@pytest.mark.parametrize("entries,code", [
    ([shift("2028-03-01")], 400), ([shift(), shift()], 400),
    ([shift(start="15:00", end="15:00")], 400), ([shift(room="unknown")], 404),
    ([shift("2027-02-29")], 400),
])
async def test_invalid_batch_does_not_write(entries, code):
    db = await fixture()
    with pytest.raises(HTTPException) as ex:
        await save_monthly_plan(db, "d1", request(*entries))
    assert ex.value.status_code == code
    assert await db.doctor_monthly_schedules.count_documents({}) == 0


async def test_room_overlap_checks_weekly_monthly_and_adjacent():
    db = await fixture()
    with pytest.raises(HTTPException) as same_weekly:
        await save_monthly_plan(db, "d2", request(shift(room="a")))
    assert same_weekly.value.status_code == 409
    await save_monthly_plan(db, "d1", request(shift()))
    with pytest.raises(HTTPException) as same_monthly:
        await save_monthly_plan(db, "d2", request(shift(start="14:59", end="17:00"), revision=1))
    assert same_monthly.value.status_code == 409
    result = await save_monthly_plan(db, "d2", request(shift(start="15:00", end="17:00"), revision=1))
    assert result["revision"] == 2
    assert (await get_monthly_plan(db, "d1", MONTH))["shifts"] == [shift()]


async def test_existing_visits_keep_date_time_room_and_conflict_blocks_entire_batch():
    db = await fixture()
    before = booking(day="2028-02-22", room="a", start="09:30", end="10:00", id="booked")
    await db.appointments.insert_one(dict(before))
    with pytest.raises(HTTPException) as ex:
        await save_monthly_plan(db, "d1", request(shift()))
    assert ex.value.status_code == 409 and "22.02.2028" in ex.value.detail
    assert await db.appointments.find_one({"id": "booked"}, {"_id": 0}) == before
    assert await db.doctor_monthly_schedules.count_documents({}) == 0
    await db.appointments.update_one({"id": "booked"}, {"$set": {"status": "cancelled"}})
    assert (await save_monthly_plan(db, "d1", request(shift())))["revision"] == 1


async def test_existing_other_doctor_visit_reserves_room_even_without_template():
    db = await fixture()
    await db.appointments.insert_one(booking(doctor="d2", id="booked"))
    with pytest.raises(HTTPException) as ex:
        await save_monthly_plan(db, "d1", request(shift()))
    assert ex.value.status_code == 409
    assert await db.doctor_monthly_schedules.count_documents({}) == 0


async def test_stale_save_and_return_to_weekly():
    db = await fixture()
    await save_monthly_plan(db, "d1", request(shift()))
    with pytest.raises(HTTPException) as ex:
        await save_monthly_plan(db, "d1", request(shift(room="a")))
    assert ex.value.status_code == 409
    assert (await get_monthly_plan(db, "d1", MONTH))["shifts"] == [shift()]
    await save_monthly_plan(db, "d1", MonthlyScheduleWrite(month=MONTH, revision=1, shifts=None))
    assert (await get_monthly_plan(db, "d1", MONTH))["shifts"] is None
    assert (await effective_doctor_schedule(db, "d1", TUE))[0]["room_id"] == "a"


async def test_room_api_projection_and_booking_follow_same_calendar_date():
    db = await fixture()
    await save_monthly_plan(db, "d1", request(shift()))
    service = RoomService(db)
    by_room = {r.id: r for r in await service.get_rooms_with_schedule("2028-02-27", "2028-03-02")}
    assert not by_room["a"].calendar_shifts
    assert by_room["a"].calendar_overrides[0].doctor_ids == ["d1"]
    assert [row.date for row in by_room["b"].calendar_shifts] == [TUE]
    arows = [r.model_dump() for r in by_room["a"].schedule]
    assert await effective_room_schedule(db, "a", TUE, arows) == []
    assert (await effective_room_schedule(db, "a", "2028-03-07", arows))[0]["doctor_id"] == "d1"
    assert (await resolve_booking_time(db, booking(room=None)))["room_id"] == "b"
    for invalid in (booking(day="2028-02-22"), booking(room="a"),
                    booking(start="15:00", end="15:30"), booking(day="2028-02-22", complex_id="x")):
        with pytest.raises(HTTPException) as ex:
            await validate_booking(db, invalid)
        assert ex.value.status_code == 400
    await validate_booking(db, booking(day="2028-03-07", room="a"))


async def test_weekly_changes_conflict_only_when_the_weekly_rule_would_apply():
    db = await fixture()
    await save_monthly_plan(db, "d1", request(shift()))
    with pytest.raises(HTTPException) as ex:
        await ensure_weekly_room_not_conflicting(db, "b", "d2", 1, "11:00", "12:00")
    assert ex.value.status_code == 409
    await ensure_weekly_room_not_conflicting(db, "b", "d1", 1, "11:00", "12:00")
    await ensure_weekly_room_not_conflicting(db, "b", "d2", 1, "15:00", "17:00")


async def test_http_routes_read_save_roles_and_conflicts(monkeypatch):
    memory = await fixture()
    monkeypatch.setattr(doctors, "db", memory)
    monkeypatch.setattr(rooms, "db", memory)
    app = FastAPI()
    app.include_router(doctors.doctors_router, prefix="/api")
    app.include_router(rooms.rooms_router, prefix="/api")
    role = UserRole.DOCTOR
    app.dependency_overrides[doctors.get_current_active_user] = lambda: SimpleNamespace(role=role, is_active=True)
    path = "/api/doctors/d1/schedule-month"
    payload = {"month": MONTH, "revision": 0, "shifts": [shift()]}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.get(path, params={"month": MONTH})
        assert response.status_code == 200, response.text
        response = await http.put(path, json=payload)
        assert response.status_code == 403, response.text
        role = UserRole.ADMIN
        response = await http.put(path, json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["shifts"] == [shift()]
        response = await http.get("/api/rooms/b/schedule", params={"date": TUE})
        assert response.status_code == 200, response.text
        assert response.json()[0]["doctor_id"] == "d1"
        assert (await http.put(path, json=payload)).status_code == 409


async def test_actual_create_without_room_persists_monthly_room_and_next_gap(monkeypatch):
    from unittest.mock import AsyncMock
    from routers import appointments
    import sys

    db = await fixture()
    await db.patients.insert_many([{"id":"test-a","full_name":"Fixture A"}, {"id":"test-b","full_name":"Fixture B"}])
    await save_monthly_plan(db, "d1", request(shift()))
    send = AsyncMock()
    monkeypatch.setitem(sys.modules, "services.notification_sender", SimpleNamespace(
        NotificationSender=lambda _db: SimpleNamespace(send_appointment_created_notification=send),
    ))

    app = FastAPI()
    app.include_router(appointments.appointments_router, prefix="/api")
    app.dependency_overrides[appointments.get_database] = lambda: db
    app.dependency_overrides[appointments.get_current_active_user] = lambda: SimpleNamespace(
       role=UserRole.ADMIN, is_active=True, patient_id=None,
    )
    params = {"doctor_id":"d1", "appointment_date":TUE,
              "appointment_time":"10:00", "end_time":"10:30"}
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://fixture") as http:
        first = await http.post("/api/appointments",json={**params,"patient_id":"test-a"})
        second = await http.post("/api/appointments",json={**params,"patient_id":"test-b"})
        assert first.status_code == second.status_code == 200, (first.text, second.text)
        assert first.json()["room_id"] == second.json()["room_id"] == "b"
        assert second.json()["appointment_time"] == "10:30"
        saved = await db.appointments.find_one({"id":first.json()["id"]})
        assert saved["room_id"] == "b" and saved["appointment_time"] == "10:00"
        assert send.await_args.kwargs["appointment_time"] == "10:30"
        assert send.await_args.kwargs["cabinet"] == "b"
        outside = await http.post("/api/appointments",json={
            **params,"patient_id":"test-a","appointment_date":"2028-03-07",
            "appointment_time":"14:00","end_time":"14:30"})
        assert outside.status_code == 400
        weekly = await http.post("/api/appointments",json={
            **params,"patient_id":"test-b","appointment_date":"2028-03-07"})
        assert weekly.status_code == 200 and weekly.json()["room_id"] == "a"
