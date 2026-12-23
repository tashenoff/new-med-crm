from types import SimpleNamespace
from test_appointment_modal_status import harness, MemoryCollection
from test_multi_window_booking import payload
from models.auth import UserRole


def setup(h):
    h.db.rooms.rows.append(dict(id="free-room", is_active=True))
    h.db.doctors.rows.append(dict(id="off-doctor", is_active=True))
    h.db.room_schedules = MemoryCollection()
    from routers import appointments
    h.client.app.dependency_overrides[appointments.get_current_active_user] = lambda: SimpleNamespace(
        role=UserRole.ADMINISTRATOR, is_active=True, permissions=["calendar_view", "calendar_edit"])
    return payload("off-doctor", "free-room", reserve_booking=True)


def test_reserve_is_explicit_and_persisted_without_schedule(harness):
    h = harness
    proposal = setup(h)
    denied = h.client.post("/api/appointments", json={**proposal, "reserve_booking": False})
    assert denied.status_code == 400, denied.text
    preview = h.client.post("/api/appointments/resolve-time", json=proposal)
    assert preview.status_code == 200, preview.text
    response = h.client.post("/api/appointments", json=proposal)
    assert response.status_code == 200, response.text
    visit = response.json()
    assert visit["reserve_booking"] is True
    assert h.db.appointments.rows[-1]["reserve_booking"] is True
    assert visit["appointment_time"] == "10:00"
    assert not h.db.room_schedules.rows
    assert not h.db.doctor_monthly_schedules.rows
    update = h.client.put("/api/appointments/" + visit["id"], json={"notes": "changed"})
    assert update.status_code == 200, update.text
    assert update.json()["reserve_booking"] is True
    assert h.client.post("/api/appointments", json=proposal).status_code == 400


def test_reject_scheduled_doctor_and_room(harness):
    h = harness
    proposal = setup(h)
    assert h.client.post("/api/appointments", json={**proposal, "doctor_id": "doctor-fixture"}).status_code == 400
    h.db.room_schedules.rows.append(dict(room_id="free-room", doctor_id="doctor-fixture",
        day_of_week=1, start_time="09:00", end_time="12:00", is_active=True))
    assert h.client.post("/api/appointments", json=proposal).status_code == 409
    assert h.client.post("/api/appointments", json={**proposal,"room_id": None}).status_code == 400


def test_reserve_requires_calendar_admin_permission(harness):
    h = harness
    proposal = setup(h)
    from routers import appointments
    for role, permissions in [(UserRole.DOCTOR, ["calendar_view","calendar_edit"]), (UserRole.ADMINISTRATOR, ["calendar_view"])]:
        h.client.app.dependency_overrides[appointments.get_current_active_user] = lambda: SimpleNamespace(
            role=role, is_active=True, permissions=permissions)
        assert h.client.post("/api/appointments/resolve-time", json=proposal).status_code == 403
        assert h.client.post("/api/appointments", json=proposal).status_code == 403


def test_reserve_uses_date_override_day_off(harness):
    h = harness
    proposal = setup(h)
    h.db.doctor_monthly_schedules.rows.append({"_id": "period-overrides-v1", "revision": 1,
        "plans": [{"doctor_id": "doctor-fixture", "days": [{"date": "2026-10-20", "shifts": []}]}]})
    response = h.client.post("/api/appointments", json={**proposal, "doctor_id": "doctor-fixture", "appointment_time": "11:00", "end_time": "11:30"})
    assert response.status_code == 200, response.text
