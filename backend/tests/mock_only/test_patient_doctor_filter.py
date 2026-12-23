"""Synthetic HTTP tests for patient doctor filtering; run with --noconftest."""
import asyncio
from functools import wraps
from pathlib import Path
from datetime import datetime
import importlib
from types import ModuleType, SimpleNamespace
import socket
import sys

from bson import ObjectId
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest

from mongomock_motor import AsyncMongoMockClient


def run_async(test):
    @wraps(test)
    def run(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))
    return run


@pytest.fixture
def doctors_app(monkeypatch):
    # Replace database before loading the endpoint; no real connection can be created.
    import motor.motor_asyncio
    import pymongo
    db = AsyncMongoMockClient()["patient_filter_fixture"]
    def forbidden(*args, **kwargs):
        raise AssertionError("Database/network access forbidden")
    monkeypatch.setattr(pymongo, "MongoClient", forbidden)
    monkeypatch.setattr(motor.motor_asyncio, "AsyncIOMotorClient", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    root = Path(__file__).parents[2]
    monkeypatch.syspath_prepend(str(root))
    for name in ("routers", "models", "services"):
        package = ModuleType(name)
        package.__path__ = [str(root / name)]
        monkeypatch.setitem(sys.modules, name, package)
    database = ModuleType("database")
    database.db = db
    database.get_database = lambda: db
    monkeypatch.setitem(sys.modules, "database", database)
    special_doctor = ObjectId("675000000000000000000010")
    legacy_patient = ObjectId("675000000000000000000011")
    old = datetime(2026, 1, 1)
    new = datetime(2026, 2, 2)
    def patient(identity, created=new, name=None):
        return dict(id=identity, full_name=name or identity, phone="+70000000000", created_at=created)
    patients = [patient(f"p{n}", old if n == 1 else new) for n in range(1, 10)]
    patients += [dict(_id=legacy_patient, full_name="Legacy", phone="+70000000000", created_at=old)]
    # More than the original list limit: match must occur before the limit.
    patients += [patient(f"other-{n}", name=f"Unrelated {n}") for n in range(1001)]

    async def seed():
        await db.patients.insert_many(patients)
        await db.doctors.insert_many([
            {"id": "d1", "_id": special_doctor, "specialties": ["Therapy", "Dental (adult)"]},
            {"id": "d2", "_id": ObjectId(), "specialty": "Surgery"},
        ])
        await db.appointments.insert_many([
            {"patient_id": "p1", "doctor_id": "d1", "status": "completed"},
            {"patient_id": "p2", "doctor_id": "d2", "status": "confirmed"},
            {"patient_id": "p3", "doctor_id": "d1", "status": "cancelled"},
            {"patient_id": "p4", "doctor_id": "d1", "status": "no_show"},
            {"patient_id": str(legacy_patient), "doctor_id": str(special_doctor), "status": "confirmed"},
            {"patient_id": "p7", "doctor_id": "d1", "status": "confirmed"},
        ])
        await db.consultation_sheets.insert_many([
            {"patient_id": "p5", "doctor_id": "d1"},
            {"patient_id": "p6", "doctor_id": "d1", "archived_at": new},
        ])
        await db.treatment_plans.insert_many([
            {"patient_id": "p7", "assigned_doctor_id": "d1", "services": [{"total_price": 100}]},
            {"patient_id": "p8", "assigned_doctor_id": "d1", "consultation_archived_at": new},
        ])
    asyncio.run(seed())
    monkeypatch.delitem(sys.modules, "routers.patients", raising=False)
    router = importlib.import_module("routers.patients")
    app = FastAPI()
    app.include_router(router.patients_router, prefix="/api")
    app.dependency_overrides[router.get_current_active_user] = lambda: SimpleNamespace(role="admin")
    return app, str(legacy_patient)


@run_async
async def test_filter_clinical_links_and_legacy_id_before_limit(doctors_app):
    app, legacy = doctors_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        result = await client.get("/api/patients", params={"doctor_id": "d1"})
        assert result.status_code == 200, result.text
        assert {row["id"] for row in result.json()} == {"p1", "p5", "p7", legacy}


@run_async
async def test_specialty_both_fields_and_same_physician_intersection(doctors_app):
    app, legacy = doctors_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for filters, expected in [
            ({"specialty": "  therapy  "}, {"p1", "p5", "p7", legacy}),
            ({"specialty": "Dental (adult)"}, {"p1", "p5", "p7", legacy}),
            ({"specialty": "Surgery"}, {"p2"}),
            ({"doctor_id": "d2", "specialty": "Therapy"}, set()),
            ({"doctor_id": "d1", "specialty": "Dental (adult)"}, {"p1", "p5", "p7", legacy}),
            ({"doctor_id": "missing"}, set()),
            ({"specialty": ".*"}, set()),
        ]:
            result = await client.get("/api/patients", params=filters)
            assert result.status_code == 200, result.text
            assert {row["id"] for row in result.json()} == expected, filters


@run_async
async def test_composes_existing_search_date_and_plan_filters(doctors_app):
    app, legacy = doctors_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for filters, expected in [
            ({"doctor_id": "d1", "search": "P5"}, {"p5"}),
            ({"specialty": "Therapy", "date_from": "2026-02-01"}, {"p5", "p7"}),
            ({"doctor_id": "d1", "plan_status": "open"}, {"p7"}),
            ({"doctor_id": "d1", "is_returning": "returning"}, {"p1"}),
        ]:
            result = await client.get("/api/patients", params=filters)
            assert result.status_code == 200, result.text
            assert {row["id"] for row in result.json()} == expected, filters


@run_async
async def test_does_not_bypass_existing_role_guard(doctors_app):
    app, _ = doctors_app
    router = importlib.import_module("routers.patients")
    app.dependency_overrides[router.get_current_active_user] = lambda: SimpleNamespace(role="patient")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        result = await client.get("/api/patients", params={"doctor_id": "d1"})
        assert result.status_code == 403
