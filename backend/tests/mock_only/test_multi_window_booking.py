"""Regression: one patient can occupy distinct doctors' rooms simultaneously.

Use the real appointment API with the existing network-forbidden fixture.
"""
from copy import deepcopy

from test_appointment_modal_status import harness


PATIENT = "patient-fixture"
DAY = "2026-10-20"


def add_resource(h, doctor_id, room_id):
    h.db.doctors.rows.append(dict(id=doctor_id, full_name=doctor_id, is_active=True))
    h.db.rooms.rows.append(dict(id=room_id, name=room_id))
    h.db.doctor_schedules.rows.append(dict(
        doctor_id=doctor_id, day_of_week=1, is_active=True,
        start_time="08:00", end_time="18:00"))


def payload(doctor_id, room_id, **changes):
    return {
        "patient_id": PATIENT, "doctor_id": doctor_id, "room_id": room_id,
        "appointment_date": DAY, "appointment_time": "10:00", "end_time": "10:30",
        "price": 0, "deposit": 0, "source_id": "source-fixture", **changes,
    }


def test_same_patient_can_book_three_distinct_resources_at_same_time(harness):
    h = harness
    add_resource(h, "doctor-second", "room-second")
    add_resource(h, "doctor-third", "room-third")
    original = deepcopy(h.db.appointments.rows[0])
    for doctor, room in [("doctor-second", "room-second"), ("doctor-third", "room-third")]:
        proposal = payload(doctor, room)
        preview = h.client.post("/api/appointments/resolve-time", json=proposal)
        assert preview.status_code == 200, preview.text
        assert preview.json()["appointment_time"] == "10:00"
        response = h.client.post("/api/appointments", json=proposal)
        assert response.status_code == 200, response.text
        visit = response.json()
        assert (visit["patient_id"], visit["doctor_id"], visit["room_id"],
                visit["appointment_time"], visit["end_time"]) == (
                    PATIENT, doctor, room, "10:00", "10:30")
        assert not visit.get("deposit")
    assert h.db.appointments.rows[0] == original
    assert len({row["id"] for row in h.db.appointments.rows}) == 3


def test_same_doctor_or_room_still_moves_new_booking_to_next_gap(harness):
    h = harness
    add_resource(h, "doctor-second", "room-second")
    original = deepcopy(h.db.appointments.rows[0])
    for doctor, room, expected in [
        ("doctor-fixture", "room-second", "10:30"),  # Same doctor.
        ("doctor-second", "room-fixture", "10:30"),  # Same room.
        ("doctor-fixture", "room-fixture", "11:00"),  # Both occupied until 11.
    ]:
        response = h.client.post("/api/appointments", json=payload(doctor, room))
        assert response.status_code == 200, response.text
        assert response.json()["appointment_time"] == expected
    assert h.db.appointments.rows[0] == original


def test_cancelled_one_of_parallel_bookings_does_not_release_others(harness):
    h = harness
    add_resource(h, "doctor-second", "room-second")
    response = h.client.post("/api/appointments", json=payload("doctor-second", "room-second"))
    assert response.status_code == 200, response.text
    parallel = deepcopy(h.db.appointments.rows[1])
    cancel = h.client.patch("/api/appointments/appointment-fixture/status",
                            json={"status": "cancelled"})
    assert cancel.status_code == 200, cancel.text
    assert h.db.appointments.rows[1] == parallel
    free = h.client.post("/api/appointments/resolve-time",
                         json=payload("doctor-fixture", "room-fixture"))
    busy = h.client.post("/api/appointments/resolve-time",
                         json=payload("doctor-second", "room-second"))
    assert free.status_code == busy.status_code == 200
    assert free.json()["appointment_time"] == "10:00"
    assert busy.json()["appointment_time"] == "10:30"


def test_edit_cannot_move_parallel_booking_over_existing_resource(harness):
    h = harness
    add_resource(h, "doctor-second", "room-second")
    response = h.client.post("/api/appointments", json=payload("doctor-second", "room-second"))
    assert response.status_code == 200, response.text
    before = deepcopy(h.db.appointments.rows)
    appointment_id = response.json()["id"]
    changed = h.client.put("/api/appointments/" + appointment_id,
                           json={"room_id": "room-fixture"})
    assert changed.status_code == 400, changed.text
    assert h.db.appointments.rows == before
