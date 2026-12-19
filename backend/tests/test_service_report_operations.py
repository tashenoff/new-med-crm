"""Report API tests using the disposable MongoDB supplied by the fixture runner."""
import os
from datetime import datetime, timezone
from uuid import uuid4
from bson import ObjectId

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient

from api_permissions import install_api_permissions
from database import get_database
from models.auth import UserInDB
from routers import services_router
from routers.auth import get_current_active_user

pytestmark = pytest.mark.asyncio
OPS = "/api/reports/services-report/operations"
MINIMAL = ["patients_view"]
BASE = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
MONGO = "mongodb://127.0.0.1:55382/?directConnection=true&serverSelectionTimeoutMS=2000"


def account(identity, role, rights, active=True):
    return UserInDB(id=identity, full_name="Fixture " + identity, role=role, permissions=rights,
                    hashed_password="fixture-only", is_active=active)


ACCOUNTS = {
    "boss": account("boss", "super_admin", ["finance_view", "statistics_view", "patients_view"]),
    "owner": account("owner", "super_admin", []),
    "one": account("one", "admin", ["finance_view", "statistics_view", "patients_view"]),
    "two": account("two", "admin", ["finance_view", "statistics_view", "patients_view"]),
    "reception": account("reception", "administrator", MINIMAL),
    "limited": account("limited", "admin", ["statistics_view", "patients_view"]),
    "marketing": account("marketing", "marketer", ["statistics_view", "finance_view", "patients_view"]),
    "inactive": account("inactive", "administrator", MINIMAL, active=False),
    "patient": account("patient", "patient", MINIMAL),
}


def movement(kind, actor, amount, at=BASE, method=None, **extra):
    return {"kind": kind, "recorded_by": actor, "amount_kzt": amount, "occurred_at": at,
            "payment_method_id": method, **extra}


def seed_sync():
    client = MongoClient(MONGO)
    actual = client.admin.command("getCmdLineOpts")["parsed"]
    assert actual["net"]["bindIp"] == "127.0.0.1"
    assert "MedCRM-Operations-20261214" in actual["storage"]["dbPath"]
    db = client["medcrm_operations_fixture_" + uuid4().hex]
    db.users.insert_many([
        {"id": user.id, "full_name": user.full_name, "role": user.role.value, "is_active": user.is_active}
        for user in ACCOUNTS.values()
    ] + [
        {"_id": ObjectId("675000000000000000000001"), "role": "administrator", "login": "legacy-user"},
        {"id": "blocked-member", "role": "administrator", "is_active": True, "full_name": "Blocked member"},
    ])
    db.staff.insert_many([
        {"_id": "blocked-member", "role": "administrator", "is_active": False},
    ])
    db.payment_types.insert_many([
        {"id": "cash-id", "name": "Наличные", "is_active": True},
        {"id": "terminal-id", "name": "Новый терминал", "is_active": False},
        {"id": "qr-id", "name": "QR", "is_active": True},
        {"id": "foreign", "name": "Foreign method", "is_active": True, "clinic_id": "foreign"},
    ])
    # Same plan, same service, different cashiers and methods. Creator is deliberately different too.
    db.treatment_plans.insert_many([
        {"id": "mixed", "created_by": "two", "assigned_doctor_id": "one", "patient_id": "never-return",
         "services": [{"service_row_id": "r", "service_id": "catalog-consult", "service_name": "Консультация"}],
         "accounting_events": [
             movement("service_receipt", "one", 1250, method="cash-id", service_row_id="r"),
             movement("session_receipt", "two", 3100, method="qr-id", service_row_id="r"),
             movement("plan_advance", "one", 700, method="cash-id"),
             movement("service_advance_allocation", "one", 700, service_row_id="r"),
             movement("patient_deposit_received", "appointment:ap", 400, appointment_id="ap"),
             movement("patient_deposit_received", "appointment:ap", 600, appointment_id="ap"),
             movement("service_deposit_allocation", "two", 1000, service_row_id="r"),
             movement("service_completion", "two", 0, service_row_id="r"),
             movement("patient_deposit_received", "appointment:old", 550, appointment_id="old"),
         ]},
        {"id": "boundary", "accounting_events": [
            movement("component_receipt", "one", 50, at=datetime(2026, 11, 30, 18, 59, tzinfo=timezone.utc)),
            movement("component_receipt", "one", 500, at=datetime(2026, 11, 30, 19, 0, tzinfo=timezone.utc)),
            movement("component_receipt", "two", 999, at=datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)),
        ]},
    ])
    db.appointments.insert_one({"id": "ap", "deposit_report_events": [
        movement("appointment_deposit", "one", 1000, method="terminal-id", payment_method_name="Терминал"),
        movement("deposit_correction", "two", -100, method="terminal-id", payment_method_name="Терминал"),
    ]})
    db.payment_logs.insert_many([
        {"paid_by_id": "one", "type": "deposit_topup", "paid_at": BASE, "amount": 400, "payment_method": "cash"},
        {"paid_by_id": "one", "type": "deposit_topup", "paid_at": BASE, "amount": 99000,
         "payment_method": "cash", "clinic_id": "foreign"},
        {"paid_by_id": "two", "type": "deposit_topup", "paid_at": BASE, "amount": 800},
    ])
    return db


def report_app(db):
    app = FastAPI()
    app.include_router(services_router.services_api_router, prefix="/api")
    install_api_permissions(app)
    app.dependency_overrides[get_database] = lambda: db

    from fastapi import Header, HTTPException
    def actor(authorization: str = Header(default="")):
        key = authorization.removeprefix("Bearer ")
        if key not in ACCOUNTS:
            raise HTTPException(401)
        return ACCOUNTS[key]
    app.dependency_overrides[get_current_active_user] = actor
    return app


@pytest.fixture(scope="module")
def test_db_name():
    if os.getenv("MEDCRM_OPERATIONS_REAL_MONGO_TEST") != "1":
        pytest.skip("Disposable local MongoDB fixture is opt-in")
    db = seed_sync()
    name = db.name
    db.client.close()
    return name


@pytest_asyncio.fixture
async def http(test_db_name):
    client = AsyncIOMotorClient(MONGO)
    async with AsyncClient(transport=ASGITransport(app=report_app(client[test_db_name])),
                           base_url="http://fixture") as http:
        yield http
    client.close()


async def report(http, who, **filters):
    return await http.get(OPS, params={"year": 2026, "month": 12, **filters},
                          headers={"Authorization": "Bearer " + who})


async def test_clinic_scope_exact_receipts_no_double_count(http):
    r = await report(http, "boss")
    assert r.status_code == 200, r.text
    assert r.headers["Cache-Control"] == "private, no-store"
    data = r.json()
    assert (data["scope"], data["count"], data["total"]) == ("all", 9, 8200)
    assert {person["id"] for person in data["employees"]} == {
        "boss", "owner", "one", "two", "reception", "limited", "675000000000000000000001",
    }
    assert {item["service_name"] for item in data["items"] if item["kind"] == "service_receipt"} == {"Консультация"}
    assert "never-return" not in r.text and "Foreign method" not in r.text
    assert sum(item["kind"] == "appointment_deposit" for item in data["items"]) == 1
    old = next(item for item in data["items"] if item["kind"] == "historical_deposit")
    assert old["employee"] == "Не указан" and old["payment_method"] == "Не указан"


async def test_mine_is_author_not_plan_creator_and_isolated_by_id(http):
    for who, expected in [("one", (5, 3850)), ("two", (3, 3800)), ("reception", (0, 0)), ("limited", (0, 0))]:
        result = await report(http, who)
        assert result.status_code == 200, result.text
        data = result.json()
        assert (data["count"], data["total"]) == expected
        assert data["scope"] == "mine" and data["employees"] == []
        assert all("employee" not in item for item in data["items"])


async def test_method_filters_historical_label_legacy_alias_and_unknown(http):
    for method, expected in [("id:cash-id", (3, 2350)), ("id:terminal-id", (2, 900)), ("unknown", (3, 1850))]:
        result = await report(http, "boss", payment_method=method)
        assert result.status_code == 200, result.text
        assert (result.json()["count"], result.json()["total"]) == expected
        if method == "id:terminal-id":
            assert {item["payment_method"] for item in result.json()["items"]} == {"Терминал"}
    own = await report(http, "one", payment_method="id:qr-id")
    assert own.status_code == 200 and own.json()["count"] == 0


async def test_manager_filters_employee_and_paging_preserves_total(http):
    result = await report(http, "owner", employee_id="two", page=2, page_size=1)
    assert result.status_code == 200, result.text
    assert (result.json()["count"], result.json()["total"], len(result.json()["items"])) == (3, 3800, 1)
    assert result.json()["items"][0]["employee"] == "Fixture two"


@pytest.mark.parametrize("who,status", [("one", 403), ("limited", 403), ("marketing", 403),
                                        ("inactive", 403), ("patient", 403), ("no-login", 401)])
async def test_employee_filter_never_extends_access(http, who, status):
    assert (await report(http, who, employee_id="two")).status_code == status


async def test_empty_month_and_day_still_have_manager_employee_options(http):
    empty = await report(http, "boss", year=2025, month=1)
    assert empty.status_code == 200 and empty.json()["count"] == 0
    options = {row["id"]: row["name"] for row in empty.json()["employees"]}
    assert options["one"] == "Fixture one"
    assert options["reception"] == "Fixture reception"
    assert options["675000000000000000000001"] == "legacy-user"
    assert not {"inactive", "patient", "marketing", "blocked-member"} & options.keys()
    daily = await http.get(OPS, params={"day":"2025-01-15", "employee_id":"reception"},
                           headers={"Authorization":"Bearer boss"})
    assert daily.status_code == 200 and daily.json()["count"] == 0
    assert daily.json()["daily"]["clinic_received_minor"] == 0
    assert daily.json()["employees"] == empty.json()["employees"]


@pytest.mark.parametrize("path", ["", "/filters", "/Fixture%20Service/details"])
async def test_summary_and_detail_are_not_available_to_clinic_staff(http, path):
    for who in ("reception", "limited", "marketing"):
        result = await http.get("/api/reports/services-report" + path,
                                headers={"Authorization": "Bearer " + who})
        assert result.status_code == 403, result.text

@pytest.mark.parametrize(
    "who,filters,expected",
    [
        ("boss", {}, {"price:catalog-consult": 435000, "unassigned:deposit": 100000, "unassigned:advance": 190000}),
        ("one", {}, {"price:catalog-consult": 125000, "unassigned:deposit": 100000, "unassigned:advance": 110000}),
        ("boss", {"employee_id": "two", "payment_method": "id:qr-id"}, {"price:catalog-consult": 310000}),
        ("reception", {}, {}),
    ],
)
async def test_daily_price_positions_match_filtered_receipts_not_page(http, who, filters, expected):
    response = await http.get(OPS, params={"day": "2026-12-14", "page_size": 1, **filters},
                              headers={"Authorization": "Bearer " + who})
    assert response.status_code == 200, response.text
    data = response.json()
    daily = data["daily"]
    positions = daily["price_positions"]
    assert {group["id"]: group["received_minor"] for group in positions} == expected
    assert sum(expected.values()) == daily["received_minor"]
    assert sum(group["count"] for group in positions) == daily["count"]
    assert len(data["items"]) == min(daily["count"], 1)
    assert all("_price_id" not in item for item in data["items"])
