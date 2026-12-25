"""Synthetic portal credentials, normal REST authorization and WhatsApp replies."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys

import httpx
import pytest
from fastapi import FastAPI, Depends
from fastapi.routing import APIRoute
from mongomock_motor import AsyncMongoMockClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:1/portal_test")
os.environ.setdefault("DB_NAME", "portal_test")
os.environ.setdefault("WAZZUP24_API_KEY", "synthetic-not-real")

from mcp_portal import api
from routers import auth
from models.auth import UserRole
from api_permissions import install_api_permissions, requirements
from reporting.portal_catalog import SECTIONS, PORTAL_ACCESS_PATH, PORTAL_CALL_PATH
from reporting.live_access import API_ORIGIN
from test_live_adapters import BINDING


@pytest.fixture
def synthetic(monkeypatch):
    monkeypatch.setenv("APP_CLINIC_ID", "synthetic")
    database = AsyncMongoMockClient().portal_test
    monkeypatch.setattr(api, "db", database)
    import database as dbmod
    monkeypatch.setattr(dbmod, "db", database)
    app = FastAPI()
    app.include_router(api.router)

    @app.get("/api/patients")
    async def patients(search: str = "", current_user=Depends(auth.get_current_active_user)):
        # The normal API must receive a clipped non-super-admin identity.
        return {"role": current_user.role.value, "permissions": current_user.permissions, "search": search,
                "patients": ["SYNTHETIC ONLY"]}

    @app.get("/api/crm/leads/")
    async def leads(current_user=Depends(auth.get_current_active_user)):
        return {"name": "SYNTHETIC LEAD", "patient_id": "PRIVATE HMS", "revenue": 100}

    @app.get("/api/warehouse/state")
    async def warehouse(current_user=Depends(auth.get_current_active_user)):
        return {"role": current_user.role.value, "stock": 5}

    install_api_permissions(app)
    app.dependency_overrides[auth.get_database] = lambda: database
    return database, app


async def seed(db):
    permissions = sorted({permission for section in SECTIONS for permission in section.permissions})
    await db.users.insert_one({"id": "owner", "full_name": "Synthetic Owner", "role": "super_admin",
        "is_active": True, "hashed_password": "synthetic", "clinic_id": "synthetic"})
    await db.staff.insert_one({"_id": "owner", "role": "super_admin", "is_active": True,
        "permission_mode": "explicit", "custom_permissions": permissions, "clinic_id": "synthetic"})
    await db.users.insert_one({"id": "other", "full_name": "Synthetic Staff", "role": "admin",
        "is_active": True, "hashed_password": "synthetic", "clinic_id": "synthetic"})
    await db.staff.insert_one({"_id": "other", "role": "admin", "is_active": True,
        "permission_mode": "explicit", "custom_permissions": ["system_settings"], "clinic_id": "synthetic"})
    await db.wazzup_messages.insert_one({"message_id": "inbound", "direction": "incoming", "phone": "+77000000001",
        "channel_id": "synthetic-channel", "text": "SYNTHETIC INBOUND"})
    await db.clinic_modules.insert_one({"_id": "warehouse_v2", "mode": "paused", "revision": 1, "active_writes": 0})


def staff_header(subject="owner"):
    return {"Authorization": "Bearer " + auth.create_access_token({"sub": subject, "sub_type": "user_id"})}


async def create(client, sections):
    response = await client.post("/api/modules/mcp", headers=staff_header(),
        json={"name": "Synthetic agent", "sections": sections, "confirmed": True})
    assert response.status_code == 200, response.text
    return response.json()


def token_header(token):
    return {"Authorization": "Bearer " + token}


@pytest.mark.asyncio
async def test_portal_management_and_scoped_rest(synthetic):
    db, app = synthetic
    await seed(db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        assert (await client.get("/api/modules/mcp")).status_code in (401, 403)
        assert (await client.get("/api/modules/mcp", headers=staff_header("other"))).status_code == 403
        assert (await client.post("/api/modules/mcp", headers=staff_header(),
            json={"name": "x", "sections": ["whatsapp_reply"], "confirmed": True})).status_code == 422
        result = await create(client, ["crm_leads", "warehouse"])
        token, identity = result["token"], result["connection"]["id"]
        assert result["url"].endswith("/api/reporting/mcp")
        record = await db.mcp_connections.find_one({"_id": identity})
        assert token not in str(record) and "token_hash" in record
        listing = await client.get("/api/modules/mcp", headers=staff_header())
        assert token not in listing.text and "token_hash" not in listing.text
        assert listing.headers["cache-control"] == "no-store"
        assert (await client.get("/api/patients", headers=token_header(token))).status_code == 401
        access = lambda: client.get(PORTAL_ACCESS_PATH, headers=token_header(token))
        async def call(tool, arguments):
            return await client.post(PORTAL_CALL_PATH, headers=token_header(token), json={"name": tool, "arguments": arguments})
        assert (await access()).json()["allowed_tools"] == ["read_crm_leads"]
        assert (await call("read_patients", {"resource": "patients"})).status_code == 403
        response = await call("read_crm_leads", {"resource": "leads"})
        assert response.status_code == 200, response.text
        assert response.json()["result"] == {"name": "SYNTHETIC LEAD"}  # standard nested HMS/finance redaction
        assert (await call("read_crm_leads", {"resource": "https://evil.test/"})).status_code == 422
        assert (await call("read_crm_leads", {"resource": "leads", "query": {"secret": "x"}})).status_code == 422
        await db.clinic_modules.update_one({"_id": "warehouse_v2"}, {"$set": {"mode": "active"}})
        assert "read_warehouse" in (await access()).json()["allowed_tools"]
        assert (await call("read_warehouse", {"resource": "stock"})).json()["result"]["stock"] == 5
        await db.clinic_modules.update_one({"_id": "warehouse_v2"}, {"$set": {"mode": "paused"}})
        assert (await call("read_warehouse", {"resource": "stock"})).status_code == 403
        # Editing sections does not change the token and takes effect on the next call.
        amended = await client.patch("/api/modules/mcp/"+identity, headers=staff_header(),
            json={"name":"Patient tool","sections":["patients"],"confirmed":True})
        assert amended.status_code == 200
        assert (await access()).json()["allowed_tools"] == ["read_patients"]
        catalog = await call("read_patients", {"resource": "catalog"})
        assert catalog.json()["result"]["resources"] == [{"resource":"patients","path":[],"query":[{"name":"search","required":False}]}]
        response = await call("read_patients", {"resource":"patients","query":{"search":"test"}})
        assert response.status_code == 200, response.text
        assert response.json()["result"]["role"] == "admin"
        assert response.json()["result"]["permissions"] == ["patients_view"]
        assert (await call("read_crm_leads", {"resource":"leads"})).status_code == 403
        await db.staff.update_one({"_id":"owner"},{"$set":{"custom_permissions":[]}})
        assert (await access()).status_code == 403
        assert (await client.delete("/api/modules/mcp/"+identity, headers=staff_header())).status_code == 200
        assert (await access()).status_code == 403


@pytest.mark.asyncio
async def test_whatsapp_replies_require_explicit_right_and_are_deduplicated(synthetic, monkeypatch):
    db, app = synthetic
    await seed(db)
    from services.wazzup_service import wazzup_service
    sent = []
    async def fake_send(request):
        sent.append(request.model_dump())
        return SimpleNamespace(id="synthetic-outbound")
    monkeypatch.setattr(wazzup_service, "send_message", fake_send)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        read_only = await create(client, ["whatsapp"])
        keys = await create(client, ["whatsapp", "whatsapp_reply"])
        async def call(token, arguments):
            return await client.post(PORTAL_CALL_PATH, headers=token_header(token), json={"name":"reply_whatsapp","arguments":arguments})
        command = {"message_id":"inbound","text":"Synthetic answer"}
        assert (await call(read_only["token"], command)).status_code == 403
        assert (await call(keys["token"], {**command,"phone":"+77000000002"})).status_code == 422
        assert (await call(keys["token"], {"message_id":"unknown","text":"x"})).status_code == 404
        assert not sent
        response = await call(keys["token"], command)
        assert response.status_code == 200, response.text
        assert sent == [{"phone":"+77000000001","text":"Synthetic answer","channel_id":"synthetic-channel"}]
        duplicate = await call(keys["token"], command)
        assert duplicate.json()["result"]["duplicate"] is True
        assert len(sent) == 1
        assert (await call(keys["token"], {**command,"text":"different"})).status_code == 409
        assert len(sent) == 1
        log = await db.mcp_reply_audit.find_one({})
        assert "Synthetic answer" not in str(log)


@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("mcp.server.streamable_http_manager") is None, reason="modern MCP SDK")
async def test_portal_token_through_real_mcp_wire(synthetic, monkeypatch):
    db, app = synthetic
    await seed(db)
    from tools.finance_mcp.http_server import create_http_app, MCP_PATH
    from services.wazzup_service import wazzup_service
    sent = []
    async def fake_send(request):
        sent.append(request.model_dump())
        return SimpleNamespace(id="synthetic-outbound")
    monkeypatch.setattr(wazzup_service, "send_message", fake_send)
    backend = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=backend, base_url=API_ORIGIN) as client:
        result = await create(client, ["crm_leads","whatsapp","whatsapp_reply"])
    sidecar = create_http_app(BINDING, api_transport=backend)
    async with sidecar.router.lifespan_context(sidecar), httpx.AsyncClient(transport=httpx.ASGITransport(app=sidecar),
        base_url=API_ORIGIN, headers={**token_header(result["token"]), "Accept":"application/json, text/event-stream",
            "MCP-Protocol-Version":"2025-06-18"}) as client:
        async def rpc(method, params):
            response = await client.post(MCP_PATH, json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
            assert response.status_code == 200, response.text
            return response.json()["result"]
        tools = {item["name"]:item for item in (await rpc("tools/list", {}))["tools"]}
        assert set(tools) == {"read_crm_leads","read_whatsapp","reply_whatsapp"}
        assert not tools["reply_whatsapp"]["annotations"]["readOnlyHint"]
        assert tools["read_crm_leads"]["annotations"]["readOnlyHint"]
        answer = await rpc("tools/call", {"name":"reply_whatsapp","arguments":{"message_id":"inbound","text":"Synthetic"}})
        assert not answer.get("isError",False), answer
        assert json.loads(answer["content"][0]["text"])["status"] == "sent"
        assert len(sent) == 1
        await db.mcp_connections.update_one({"_id":result["connection"]["id"]},{"$set":{"sections":["whatsapp"]}})
        assert [item["name"] for item in (await rpc("tools/list",{}))["tools"]] == ["read_whatsapp"]
        denied = await rpc("tools/call", {"name":"reply_whatsapp","arguments":{"message_id":"inbound","text":"Synthetic"}})
        assert denied["isError"] and len(sent) == 1


def test_all_catalog_resources_are_real_guarded_api_routes():
    from server import app
    paths = {route.path for route in app.routes if isinstance(route, APIRoute) and "GET" in route.methods}
    for section in SECTIONS:
        for path in section.resources.values():
            assert path in paths, path
            required = requirements(path, "GET")
            assert required is not None and all(any(permission in section.permissions for permission in clause.split("|"))
                                for clause in required), (section.key, path, required)


@pytest.mark.asyncio
async def test_real_application_reads_and_existing_wazzup_pipeline(synthetic, monkeypatch):
    db, _ = synthetic
    await seed(db)
    import database
    from crm import dependencies as crm_dependencies
    from routers import patients, warehouse
    from server import app
    from services.wazzup_service import wazzup_service
    monkeypatch.setattr(database, "db", db)
    monkeypatch.setattr(crm_dependencies, "database", db)
    monkeypatch.setattr(patients, "db", db)
    monkeypatch.setattr(warehouse, "db", db)
    await db.clinic_modules.update_one({"_id":"warehouse_v2"}, {"$set":{"mode":"active"}})
    provider_calls = []
    async def provider(method, endpoint, data=None, params=None):
        assert method == "POST" and endpoint == "message"
        provider_calls.append(data)
        return {"messageId":"synthetic-real-pipeline-outbound"}
    monkeypatch.setattr(wazzup_service, "_make_request", provider)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        key = await create(client, ["patients", "crm_leads", "warehouse", "whatsapp", "whatsapp_reply"])
        async def call(tool, arguments):
            return await client.post(PORTAL_CALL_PATH, headers=token_header(key["token"]), json={"name":tool,"arguments":arguments})
        for tool, resource in (("read_patients","patients"), ("read_crm_leads","leads"), ("read_warehouse","stock")):
            response = await call(tool, {"resource":resource})
            assert response.status_code == 200, (tool,response.text)
        reply = await call("reply_whatsapp", {"message_id":"inbound","text":"Synthetic pipeline response"})
        assert reply.status_code == 200, reply.text
        assert len(provider_calls) == 1 and provider_calls[0]["channelId"] == "synthetic-channel"
        saved = await db.wazzup_messages.find_one({"message_id":"synthetic-real-pipeline-outbound"})
        assert saved["direction"] == "outgoing" and saved["text"] == "Synthetic pipeline response"
        chat = await db.wazzup_chats.find_one({"phone":saved["phone"]})
        assert chat and chat["last_message"] == saved["text"]
