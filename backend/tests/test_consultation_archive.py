"""Opt-in tests against an isolated test-only MongoDB; all records are fictional."""
import os
from datetime import datetime, timezone
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI, Header, HTTPException
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient

from api_permissions import install_api_permissions
from database import get_database
from models.auth import UserInDB
from routers import consultations, treatment_plans, services_router
from routers.auth import get_current_active_user
from crm.routes import integration, leads
from services.accounting_ledger_service import AccountingLedgerService
from services.consultation_service import ConsultationService
from services.treatment_plan_service import TreatmentPlanService
from routers.appointments import apply_deposit_to_treatment_plans

pytestmark = pytest.mark.asyncio
MONGO = "mongodb://127.0.0.1:55383/?directConnection=true&serverSelectionTimeoutMS=1800"
DATE = datetime(2026, 12, 14, 5, tzinfo=timezone.utc)


def actors():
    rights = ["patients_view", "patients_edit", "statistics_view", "finance_view", "crm_view"]
    return {
        "manager": UserInDB(id="manager", role="administrator", full_name="Тест-менеджер",
                            permissions=rights, hashed_password="fixture"),
        "hms": UserInDB(id="hms", role="admin", full_name="Тест-администратор",
                        permissions=rights, hashed_password="fixture"),
        "reader": UserInDB(id="reader", role="administrator", full_name="Тест-читатель",
                           permissions=["patients_view"], hashed_password="fixture"),
        "no": UserInDB(id="no", role="patient", full_name="Тест-пациент", permissions=[], hashed_password="fixture"),
    }


def fixture_db():
    mongo = MongoClient(MONGO)
    config = mongo.admin.command("getCmdLineOpts")["parsed"]
    assert config["net"]["bindIp"] == "127.0.0.1"
    assert "MedCRM-ConsultationArchive-20261214" in config["storage"]["dbPath"]
    db = mongo["archive_fixture_" + uuid4().hex]
    db.patients.insert_one({"id": "patient", "full_name": "Учебный пациент", "phone": ""})
    db.doctors.insert_one({"id": "doctor", "full_name": "Учебный врач", "is_active": True})
    db.crm_clients.insert_one({"id": "client", "hms_patient_id": "patient", "phone": ""})
    db.consultation_sheets.insert_many([
        {"id": "quote", "patient_id": "patient", "doctor_id": "doctor", "doctor_name": "Учебный врач",
         "created_at": DATE, "consultation_date": DATE, "created_by": "manager", "created_by_name": "Менеджер",
         "treatment_services": [{"service_id": "proposal", "service_name": "Предварительная консультация",
                                 "price_per_unit": 10000, "total_price": 10000}]},
        {"id": "notes-only", "patient_id": "patient", "doctor_id": "doctor", "doctor_name": "Учебный врач",
         "created_at": DATE, "consultation_date": DATE, "created_by": "manager", "created_by_name": "Менеджер",
         "treatment_services": [], "notes": "История без счёта"},
    ])
    db.treatment_plans.insert_many([
        {"id": "quote-plan", "consultation_sheet_id": "quote", "patient_id": "patient", "title": "Предварительный расчёт",
         "created_at": DATE, "created_by": "manager", "created_by_name": "Менеджер", "total_cost": 10000,
         "status": "approved", "execution_status": "pending", "payment_status": "unpaid", "paid_amount": 0,
         "services": [{"service_id": "proposal", "service_row_id": "row", "service_name": "Предварительная консультация",
                       "price_per_unit": 10000, "total_price": 10000, "payment_status": "unpaid",
                       "quantity_total": 1, "occurrence_ids": ["occ"]}]},
        {"id": "real-plan", "patient_id": "patient", "title": "Действующий счёт", "created_at": DATE,
         "created_by": "manager", "created_by_name": "Менеджер", "total_cost": 5000, "paid_amount": 1000,
         "status": "approved", "execution_status": "pending", "payment_status": "partially_paid",
         "services": [{"service_id": "real", "service_name": "Другая услуга", "total_price": 5000,
                       "price_per_unit": 5000, "paid_amount": 1000, "payment_status": "partially_paid"}]},
    ])
    return db


def fixture_app(db):
    app = FastAPI()
    app.include_router(consultations.router)
    app.include_router(treatment_plans.treatment_plans_router, prefix="/api")
    app.include_router(services_router.services_api_router, prefix="/api")
    app.include_router(integration.integration_router, prefix="/api/crm")
    install_api_permissions(app)
    service = ConsultationService()
    service.db, service.collection = db, db.consultation_sheets
    consultations.consultation_service = service
    treatment_plans.db = db
    services_router.db = db
    auth = actors()
    def account(authorization: str = Header(default="")):
        role = authorization.removeprefix("Bearer ")
        if role not in auth:
            raise HTTPException(401)
        return auth[role]
    app.dependency_overrides[consultations.get_current_user] = account
    app.dependency_overrides[get_current_active_user] = account
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[integration.get_database] = lambda: db
    app.dependency_overrides[treatment_plans.get_treatment_plan_service] = lambda: TreatmentPlanService(db)
    return app


@pytest_asyncio.fixture
async def fx():
    if os.getenv("MEDCRM_ARCHIVE_REAL_MONGO_TEST") != "1":
        pytest.skip("Disposable local MongoDB fixture is opt-in")
    prepared = fixture_db()
    name = prepared.name
    prepared.client.close()
    client = AsyncIOMotorClient(MONGO)
    db = client[name]
    async with AsyncClient(transport=ASGITransport(app=fixture_app(db)), base_url="http://fixture",
                           headers={"Authorization": "Bearer manager"}) as http:
        yield http, db
    client.close()


async def test_archive_keeps_sheet_and_removes_only_its_debt_from_hms_and_crm(fx):
    http, db = fx
    plans_url = "/api/patients/patient/treatment-plans"
    crm_url = "/api/crm/integration/client-revenue/client"
    initial = await http.get(crm_url)
    assert initial.status_code == 200, initial.text
    assert initial.json()["pending_amount"] == 14000
    quote = await db.consultation_sheets.find_one({"id": "quote"})
    old = await db.treatment_plans.find_one({"id": "quote-plan"})
    real = await db.treatment_plans.find_one({"id": "real-plan"})
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 200
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 200
    result = await http.get(crm_url)
    assert result.status_code == 200, result.text
    assert result.json()["pending_amount"] == 4000 and result.json()["paid_amount"] == 1000
    hms = await http.get(plans_url, headers={"Authorization": "Bearer hms"})
    assert hms.status_code == 200, hms.text
    assert [plan["id"] for plan in hms.json()] == ["real-plan"]
    sheets = (await http.get("/api/patients/patient/consultation-sheets")).json()
    details = next(sheet for sheet in sheets if sheet["id"] == "quote")
    assert details["archived_at"] and details["treatment_services"][0]["total_price"] == 10000
    assert (await db.consultation_sheets.find_one({"id": "quote"})) == quote
    assert (await db.treatment_plans.find_one({"id": "real-plan"})) == real
    saved = await db.treatment_plans.find_one({"id": "quote-plan"})
    assert saved["consultation_archived_by"] == "manager"
    assert all(saved[key] == old[key] for key in ("services", "total_cost", "paid_amount", "payment_status"))


@pytest.mark.parametrize("evidence", [
    {"paid_amount": 5}, {"deposit_balance": 2}, {"accounting_events": [{"kind": "service_receipt"}]},
    {"appointment_ids": ["visit"]}, {"payment_status": "partially_paid"}, {"execution_status": "in_progress"},
    {"services": [{"service_id": "s", "components": [{"paid": True}]}]},
])
async def test_any_financial_or_performance_evidence_protects_the_plan(fx, evidence):
    http, db = fx
    await db.treatment_plans.update_one({"id": "quote-plan"}, {"$set": evidence})
    response = await http.post("/api/consultation-sheets/quote/archive")
    assert response.status_code == 409, response.text
    assert "consultation_archived_at" not in (await db.treatment_plans.find_one({"id": "quote-plan"}))


async def test_pending_reservation_blocks_archive_without_changing_money(fx):
    http, db = fx
    await db.appointments.insert_one({"id": "appt", "patient_id": "patient", "deposit": 2000,
        "treatment_plan_deposit_claims": [{"plan_id": "quote-plan", "amount_kzt": 2000}]})
    response = await http.post("/api/consultation-sheets/quote/archive")
    assert response.status_code == 409, response.text
    assert (await db.appointments.find_one({"id": "appt"}))["deposit"] == 2000


async def test_archived_plan_cannot_be_paid_and_unrelated_changes_do_not_lose_history(fx):
    http, db = fx
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 200
    response = await http.post("/api/treatment-plans/quote-plan/service-rows/row/receipts",
       json={"operation_id": str(uuid4()), "amount_kzt": 10, "payment_method": "cash", "payment_source": "cash"})
    assert response.status_code == 409, response.text
    with pytest.raises(HTTPException) as e:
        await AccountingLedgerService(db).record_plan_advance("quote-plan", {
            "operation_id": str(uuid4()), "amount_kzt": 10, "payment_method": "cash",
            "payment_purpose": "plan_advance"}, "manager")
    assert e.value.status_code == 409
    assert (await http.put("/api/consultation-sheets/quote", json={"notes": "replace"})).status_code == 409
    assert (await db.treatment_plans.find_one({"id": "quote-plan"})).get("accounting_events") is None


async def test_existing_deposit_is_not_taken_by_an_archived_estimate(fx, monkeypatch):
    http, db = fx
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 200
    await db.treatment_plans.update_one({"id": "real-plan"}, {"$set": {"status": "cancelled"}})
    await db.appointments.insert_one({"id": "appt", "patient_id": "patient", "deposit": 2000, "deposit_type": "fixed",
        "treatment_plan_deposit_claims": [{"plan_id": "quote-plan", "amount_kzt": 2000}]})
    await apply_deposit_to_treatment_plans("patient", 2000, "appt", db)
    receipt = await db.appointments.find_one({"id": "appt"})
    assert receipt["deposit"] == 2000 and receipt["treatment_plan_deposit_claims"] == []
    assert (await db.treatment_plans.find_one({"id": "quote-plan"})).get("accounting_events") is None


async def test_archive_permissions_notes_only_and_exact_link(fx):
    http, db = fx
    for person in ("reader", "no"):
        assert (await http.post("/api/consultation-sheets/quote/archive",
            headers={"Authorization": "Bearer " + person})).status_code == 403
    assert (await http.post("/api/consultation-sheets/notes-only/archive")).status_code == 200
    assert (await http.get("/api/consultation-sheets/notes-only")).json()["archived_at"]
    await db.treatment_plans.update_one({"id": "real-plan"}, {"$set": {"consultation_sheet_id": "quote"}})
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 409


async def test_old_report_excludes_archived_and_keeps_other_amounts(fx):
    http, db = fx
    summary_url = "/api/reports/services-report?year=2026&month=12"
    manager = {"Authorization": "Bearer hms"}
    initial = await http.get(summary_url, headers=manager)
    assert initial.status_code == 200, initial.text
    assert initial.json()["totals"]["total_expected"] == 15000
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 200
    assert (await http.get(summary_url, headers=manager)).json()["totals"]["total_expected"] == 5000
    detail = await http.get("/api/reports/services-report/Предварительная консультация/details?year=2026&month=12", headers=manager)
    assert detail.status_code == 200 and not detail.json()["patients"]


async def test_a_manager_created_estimate_can_be_declined_without_marking_anything_paid(fx):
    http, db = fx
    response = await http.post("/api/patients/patient/consultation-sheets", json={
        "patient_id": "patient", "doctor_id": "doctor", "diagnosis": "Учебный расчёт",
        "treatment_services": [{"service_id": "new", "service_name": "Новая смета", "quantity": 1,
                                "price_per_unit": 3000, "total_price": 3000}]})
    assert response.status_code == 200, response.text
    sheet = response.json()["id"]
    plan = await db.treatment_plans.find_one({"consultation_sheet_id": sheet})
    assert plan["created_by"] == "manager" and plan["total_cost"] == 3000
    assert (await http.post(f"/api/consultation-sheets/{sheet}/archive")).status_code == 200
    saved = await db.treatment_plans.find_one({"id": plan["id"]})
    assert saved["payment_status"] == "unpaid" and saved["accounting_events"] == []
    assert (await http.get("/api/crm/integration/client-revenue/client")).json()["pending_amount"] == 14000


@pytest.mark.parametrize("collection, fields", [
    ("payments", {"plan_id": "quote-plan", "amount": 1000}),
    ("appointments", {"patient_id": "patient", "treatment_plan_id": "quote-plan"}),
])
async def test_legacy_authoritative_links_also_prevent_archive(fx, collection, fields):
    http, db = fx
    await db[collection].insert_one(dict(fields))
    assert (await http.post("/api/consultation-sheets/quote/archive")).status_code == 409
