"""Isolated endpoint tests (pytest --noconftest). No clinical database is used."""
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from crm.routes import leads
from models.auth import UserRole
from routers import appointments
from services.accounting_ledger_service import canonical_request, patient_deposit_balance

pytestmark = pytest.mark.asyncio

async def fixture(monkeypatch):
    db = AsyncMongoMockClient()["deposit_test_memory"]
    await db.patients.insert_one({"id": "patient", "full_name":"Fixture Patient"})
    await db.doctors.insert_one({"id":"doctor", "full_name":"Fixture Doctor", "is_active":True})
    await db.doctor_schedules.insert_one({"doctor_id":"doctor", "day_of_week":0, "start_time":"08:00", "end_time":"18:00", "is_active":True})
    await db.payment_types.insert_many([
        {"id":"cash", "name":"Наличные", "is_active":True},
        {"id":"card", "name":"Терминал", "is_active":True},
        {"id":"inactive", "name":"Закрытый способ", "is_active":False},
    ])
    monkeypatch.setitem(sys.modules, "services.notification_sender", SimpleNamespace(
        NotificationSender=lambda _: SimpleNamespace(send_appointment_created_notification=AsyncMock())
    ))
    app=FastAPI()
    app.include_router(appointments.appointments_router, prefix="/api")
    app.dependency_overrides[appointments.get_database]=lambda: db
    app.dependency_overrides[appointments.get_current_active_user]=lambda: SimpleNamespace(
        id="registrar", role=UserRole.ADMIN, is_active=True, full_name="Fixture Registrar")
    return db, app

def booking(**overrides):
    return {"patient_id":"patient","doctor_id":"doctor","appointment_date":"2026-12-21","appointment_time":"10:00",
            "end_time":"10:30","deposit":1500,"deposit_type":"fixed","price":5000, **overrides}

async def test_calendar_persists_method_and_server_owned_name(monkeypatch):
    db,app=await fixture(monkeypatch)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response=await http.post("/api/appointments",json=booking(payment_type_id="card",payment_type_name="Injected"))
        assert response.status_code==200, response.text
        body=response.json()
        assert (body["payment_type_id"],body["payment_type_name"],body["deposit"])==("card","Терминал",1500)
        await db.payment_types.update_one({"id":"card"},{"$set":{"name":"New name","is_active":False}})
        response=await http.put("/api/appointments/"+body["id"],json={"notes":"updated","payment_type_id":"card"})
        assert response.status_code==200,response.text
        assert response.json()["payment_type_name"]=="Терминал"
        response=await http.put("/api/appointments/"+body["id"],json={"deposit":0})
        assert response.status_code==200,response.text
        assert response.json()["payment_type_id"] is response.json()["payment_type_name"] is None

@pytest.mark.parametrize("method", ["unknown","inactive","  "])
async def test_bad_deposit_method_never_creates_booking(monkeypatch,method):
    db,app=await fixture(monkeypatch)
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        response=await http.post("/api/appointments",json=booking(payment_type_id=method))
        assert response.status_code==422,response.text
    assert await db.appointments.count_documents({})==0

async def test_legacy_deposit_without_choice_is_not_reclassified(monkeypatch):
    db,app=await fixture(monkeypatch)
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        result=await http.post("/api/appointments",json=booking())
        assert result.status_code==200,result.text
        data=result.json()
        assert data["payment_type_id"] is data["payment_type_name"] is None
        response=await http.put("/api/appointments/"+data["id"],json={"notes":"No amount change"})
        assert response.status_code==200
        assert response.json()["payment_type_id"] is None

async def test_method_of_reserved_deposit_is_not_rewritten(monkeypatch):
    db,app=await fixture(monkeypatch)
    async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as http:
        result=await http.post("/api/appointments",json=booking(payment_type_id="card"))
        assert result.status_code==200,result.text
        ident=result.json()["id"]
        await db.appointments.update_one({"id":ident},{"$set":{"treatment_plan_deposit_claims":[{"plan_id":"plan","amount_kzt":500}]}})
        response=await http.put("/api/appointments/"+ident,json={"payment_type_id":"cash"})
        assert response.status_code==409,response.text
    assert (await db.appointments.find_one({"id":ident}))["payment_type_name"]=="Терминал"

async def test_lead_and_whatsapp_shared_booking_preserves_deposit_method(monkeypatch):
    db,_=await fixture(monkeypatch)
    await db.crm_leads.insert_one({"id":"lead","converted_to_client_id":"patient"})
    lead=SimpleNamespace(converted_to_client_id="patient",iin=None,phone="",full_name="Fixture lead",
                         dict=lambda: {})
    monkeypatch.setattr(leads.LeadService,"get_lead_by_id",AsyncMock(return_value=lead))
    monkeypatch.setattr(leads.LeadService,"update_lead_status",AsyncMock())
    result=await leads.schedule_appointment_from_lead("lead",booking(payment_type_id="card",payment_type_name="Injected"),
                                                       db, SimpleNamespace(id="fixture-crm-user"))
    saved=await db.appointments.find_one({"id":result["appointment_id"]})
    assert (saved["payment_type_id"],saved["payment_type_name"],saved["deposit"])==("card","Терминал",1500)
    assert saved["deposit_report_events"][0]["recorded_by"] == "fixture-crm-user"

async def test_method_canonicalization_is_optional_and_changes_hash_only_with_explicit_selection():
    from datetime import datetime, timezone
    from uuid import uuid4
    from fastapi import HTTPException
    operation=str(uuid4())
    body={"operation_id":operation,"appointment_id":"appointment","amount_kzt":1500}
    _, old, _=canonical_request("plan",None,"patient_deposit_received",body,None)
    _, new, _=canonical_request("plan",None,"patient_deposit_received",
        {**body,"payment_method_id":"card","payment_method_name":"Терминал"},None)
    assert old!=new
    now=datetime(2026,12,21,tzinfo=timezone.utc)
    saved={**body,"event_id":str(uuid4()),"plan_id":"plan","kind":"patient_deposit_received",
           "recorded_by":"registrar","compensation_amount_kzt":0,"occurred_at":now,"recorded_at":now,"currency":"KZT"}
    assert patient_deposit_balance([{**saved,"request_hash":old}],"plan")==1500
    snapshot={**saved,"request_hash":new,"payment_method_id":"card","payment_method_name":"Терминал"}
    assert patient_deposit_balance([snapshot],"plan")==1500
    with pytest.raises(HTTPException) as changed:
        patient_deposit_balance([{**snapshot,"payment_method_id":"cash"}],"plan")
    assert changed.value.status_code==409


async def test_report_attributes_deposit_and_only_the_amount_of_later_correction(monkeypatch):
    db, app = await fixture(monkeypatch)
    who = SimpleNamespace(id="first", role=UserRole.ADMIN, is_active=True, full_name="First cashier")
    app.dependency_overrides[appointments.get_current_active_user] = lambda: who
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        created = await http.post("/api/appointments", json=booking(
            deposit=20, deposit_type="percent", payment_type_id="card", deposit_recorded_by="not-operator"))
        assert created.status_code == 200, created.text
        url = "/api/appointments/" + created.json()["id"]
        who.id = "second"
        for changes in ({"notes": "No movement"}, {"deposit": 30}):
            edit = await http.put(url, json=changes)
            assert edit.status_code == 200, edit.text
            assert "deposit_report_events" not in edit.json()
    stored = await db.appointments.find_one({"id": created.json()["id"]})
    assert [(e["kind"], e["recorded_by"], e["amount_kzt"], e["payment_method_name"])
            for e in stored["deposit_report_events"]] == [
                ("appointment_deposit", "first", 1000, "Терминал"),
                ("deposit_correction", "second", 500, "Терминал"),
            ]
