"""Synthetic bookings, never clinic data. Run with pytest --noconftest."""
from datetime import datetime
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient
from models.auth import UserRole
from routers import appointments
from services.patient_funding_service import patient_funding_summary
from services.service_report_operations import incoming_for_day

pytestmark = pytest.mark.asyncio

def user(role=UserRole.ADMINISTRATOR, permissions=None):
    return SimpleNamespace(id="cashier", role=role, is_active=True,
        permissions=permissions if permissions is not None else ["calendar_view","calendar_edit","patients_view"])

async def fixture(*, status="cancelled", deposit=1500, deposit_type="fixed", price=5000):
    db = AsyncMongoMockClient()["test_booking_refund"]
    now = datetime(2026, 12, 22, 11)
    amount = deposit if deposit_type == "fixed" else price * deposit / 100
    await db.appointments.insert_one(dict(id="booking", patient_id="patient", doctor_id="doctor",
        status=status, appointment_date="2026-12-22", appointment_time="11:00", end_time="11:30",
        deposit=deposit, deposit_type=deposit_type, price=price, payment_type_id="cash",
        payment_type_name="Cash", updated_at=now, created_at=now,
        deposit_report_events=[dict(kind="appointment_deposit",amount_kzt=amount,recorded_by="first",
                                   occurred_at=now,payment_method_id="cash",payment_method_name="Cash")]))
    await db.payment_types.insert_many([dict(id="cash", name="Cash", is_active=True),
        dict(id="card", name="Card", is_active=True), dict(id="inactive", name="Inactive", is_active=False)])
    app=FastAPI()
    app.include_router(appointments.appointments_router, prefix="/api")
    app.dependency_overrides[appointments.get_database]=lambda:db
    app.dependency_overrides[appointments.get_current_active_user]=user
    return db, app

URL="/api/appointments/booking/deposit-refund"

async def test_refund_is_immutable_and_replay_cannot_spend_it():
    db, app=await fixture(deposit_type="percent",deposit=20)
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        quote=await http.get(URL)
        assert quote.status_code==200,quote.text
        assert quote.json()["refundable_kzt"]==1000
        body={"amount_kzt":1000,"payment_type_id":"card"}
        response=await http.post(URL,json=body)
        assert response.status_code==200,response.text
        assert response.json()["refunded_kzt"]==1000
        assert (await http.post(URL,json=body)).status_code==200
        assert (await http.post(URL,json={**body,"payment_type_id":"cash"})).status_code==409
        assert (await http.put("/api/appointments/booking",json={"deposit":0})).status_code==409
        assert (await http.patch("/api/appointments/booking/status",json={"status":"confirmed"})).status_code==409
    stored=await db.appointments.find_one({"id":"booking"})
    assert stored["deposit"]==20 and stored["deposit_type"]=="percent" and stored["status"]=="cancelled"
    events=stored["deposit_report_events"]
    assert len(events)==2 and events[0]["amount_kzt"]==1000
    assert events[1]["amount_kzt"]==-1000 and events[1]["recorded_by"]=="cashier"
    assert events[1]["payment_method_name"]=="Card"
    funds=patient_funding_summary([stored],[])
    assert funds["deposit_received_kzt"]==1000 and funds["deposit_available_kzt"]==0 and funds["deposit_refunded_kzt"]==1000
    amount=await appointments.reserve_appointment_deposit(db,{"id":"booking"},"booking","another",appointments.money(1000,"request"))
    assert amount==0

@pytest.mark.parametrize("status",["confirmed","arrived","no_show","completed"])
async def test_refund_requires_saved_cancellation(status):
    db,app=await fixture(status=status)
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        assert (await http.post(URL,json={"amount_kzt":1500,"payment_type_id":"cash"})).status_code==409
    assert len((await db.appointments.find_one({"id":"booking"}))["deposit_report_events"])==1

@pytest.mark.parametrize("actor",[user(UserRole.DOCTOR),user(UserRole.PATIENT),user(permissions=["calendar_view","patients_view"])])
async def test_refund_permission(actor):
    db,app=await fixture()
    app.dependency_overrides[appointments.get_current_active_user]=lambda:actor
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        assert (await http.get(URL)).status_code==403
        assert (await http.post(URL,json={"amount_kzt":1500,"payment_type_id":"cash"})).status_code==403

async def test_assigned_receipt_only_unassigned_remainder_can_be_returned():
    db,app=await fixture()
    await db.treatment_plans.insert_one(dict(id="plan",patient_id="patient",services=[],deposit_amount=600, deposit_balance=600,
        appointment_deposit_assignments=[dict(appointment_id="booking",amount_kzt=600)]))
    await db.appointments.update_one({"id":"booking"},{"$set":{"treatment_plan_deposit_claims":[dict(plan_id="plan",amount_kzt=600)]}})
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        quote=await http.get(URL)
        assert quote.status_code==200,quote.text
        assert quote.json()["refundable_kzt"]==900
        assert (await http.post(URL,json={"amount_kzt":1500,"payment_type_id":"cash"})).status_code==409
        assert (await http.post(URL,json={"amount_kzt":900,"payment_type_id":"inactive"})).status_code==422
        result=await http.post(URL,json={"amount_kzt":900,"payment_type_id":"cash"})
        assert result.status_code==200,result.text
    assert (await db.treatment_plans.find_one({"id":"plan"}))["deposit_balance"]==600

async def test_unfinished_reservation_blocks_return():
    db,app=await fixture()
    await db.appointments.update_one({"id":"booking"},{"$set":{"treatment_plan_deposit_claims":[dict(plan_id="pending",amount_kzt=600)]}})
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        assert (await http.post(URL,json={"amount_kzt":900,"payment_type_id":"cash"})).status_code==409

async def test_refund_separate_from_today_receipts_and_prices():
    rows=[{"kind":"appointment_deposit","_cents":100000,"_method_token":"cash","service_name":None,"_price_id":None},
          {"kind":"appointment_deposit_refund","_cents":-40000,"_method_token":"card"}]
    totals=incoming_for_day(rows,{"cash":"Cash","card":"Card"},include_price=True)
    assert totals["received_minor"]==100000 and totals["refunded_minor"]==40000
    assert totals["price_positions"][0]["received_minor"]==100000
    assert totals["refund_methods"]==[{"id":"card","name":"Card","refunded_minor":40000,"count":1}]

async def test_refund_report_uses_actual_return_day_and_cashier():
    from datetime import timezone
    from zoneinfo import ZoneInfo
    from services.service_report_operations import load_report
    db,app=await fixture()
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        result=await http.post(URL,json={"amount_kzt":1500,"payment_type_id":"card"})
        assert result.status_code==200,result.text
    stored=await db.appointments.find_one({"id":"booking"})
    when=stored["deposit_report_events"][1]["occurred_at"].replace(tzinfo=timezone.utc)
    day=when.astimezone(ZoneInfo("Asia/Almaty")).date()
    report=await load_report(db,scope="mine",user_id="cashier",year=day.year,month=day.month,
        method_id="id:card",actor_id=None,page=1,page_size=50,day=day)
    assert report["daily"]["received_minor"]==0
    assert report["daily"]["refunded_minor"]==150000
    assert len(report["items"])==1
    assert report["items"][0]["kind"]=="appointment_deposit_refund"
    assert report["items"][0]["amount"]==-1500
    other=await load_report(db,scope="mine",user_id="first",year=day.year,month=day.month,
        method_id=None,actor_id=None,page=1,page_size=50,day=day)
    assert other["daily"]["refunded_minor"]==0
