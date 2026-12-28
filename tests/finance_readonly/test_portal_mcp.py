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


@pytest.mark.asyncio
async def test_scoped_laboratory_price_and_directory_mutations_on_real_routes(synthetic, monkeypatch):
    from uuid import uuid4
    import database
    from routers import laboratories, services_router, directories, rooms
    from server import app
    db, _ = synthetic
    await seed(db)
    monkeypatch.setattr(database, "db", db)
    for module in (laboratories, services_router, directories, rooms):
        monkeypatch.setattr(module, "db", db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        readonly=await create(client, ["laboratories"])
        limited=await create(client, ["laboratory_create","laboratory_edit","laboratories"])
        full=await create(client, ["laboratories","laboratory_create","laboratory_edit","laboratory_delete",
            "price_list","price_create","price_edit","price_delete","directory_create","directory_edit","directory_delete",
            "room_create","room_edit","room_delete"])
        async def call(token, tool, arguments):
            return await client.post(PORTAL_CALL_PATH, headers=token_header(token),
                                     json={"name":tool,"arguments":arguments})
        def args(resource, **kwargs):
            return {"resource":resource,"operation_id":str(uuid4()),**kwargs}
        async def success(tool, arguments, token=None):
            result=await call(token or full["token"],tool,arguments)
            assert result.status_code==200,(tool,result.text)
            return result.json()["result"]
        bad=await call(readonly["token"],"create_laboratory",args("laboratory",data={"name":"Synthetic"}))
        assert bad.status_code==403
        command=args("laboratory",data={"name":"Synthetic Lab A"})
        lab=await success("create_laboratory",command,limited["token"])
        assert lab["status"]=="created"
        duplicate=await success("create_laboratory",command,limited["token"])
        assert duplicate["duplicate"] and duplicate["id"]==lab["id"]
        assert await db.laboratories.count_documents({})==1
        lab2=await success("create_laboratory",args("laboratory",data={"name":"Synthetic Lab B"}))
        sample=await success("create_laboratory",args("laboratory_service",laboratory_id=lab["id"],
                   data={"service_name":"Synthetic test","price":1200,"category":"Blood"}))
        price=await db.service_prices.find_one({"id":sample["id"]})
        assert price["laboratory_id"]==lab["id"] and price["laboratory_name"]=="Synthetic Lab A" and price["category"]=="Blood"
        # Same analysis name/category in a different lab is not a duplicate;
        # the same name/category within the same lab is.
        other=await success("create_laboratory",args("laboratory_service",laboratory_id=lab2["id"],
                   data={"service_name":"Synthetic test","price":1900,"category":"Blood"}))
        repeated=await call(full["token"],"create_laboratory",args("laboratory_service",laboratory_id=lab2["id"],
                   data={"service_name":"Synthetic test","price":1900,"category":"Blood"}))
        assert repeated.status_code==400
        wrong_lab=await call(full["token"],"update_laboratory",args("laboratory_service",id=sample["id"],laboratory_id=lab2["id"],data={"price":9999}))
        assert wrong_lab.status_code==404
        await success("update_laboratory",args("laboratory_service",id=sample["id"],laboratory_id=lab["id"],data={"price":1500,"category":"Different category"}))
        price=await db.service_prices.find_one({"id":sample["id"]})
        assert price["price"]==1500 and price["laboratory_id"]==lab["id"] and price["category"]=="Different category"
        forbidden=await call(limited["token"],"delete_laboratory",args("laboratory_service",id=sample["id"],laboratory_id=lab["id"],confirmed=True))
        assert forbidden.status_code==403
        listed=await success("read_laboratories",{"resource":"laboratory_services","path":{"laboratory_id":lab["id"]}})
        assert [item["id"] for item in listed]==[sample["id"]]
        empty=await success("read_laboratories",{"resource":"laboratory_services","path":{"laboratory_id":lab2["id"]}})
        assert [item["id"] for item in empty]==[other["id"]]
        # General price group can create/modify directory price entries, with lab identity verified by server.
        generic=await success("create_price",args("price",data={"service_name":"Synthetic service","price":1000}))
        from services.laboratory_service import LaboratoryService
        from services.service_price_service import ServicePriceService
        assert (await LaboratoryService(db).get_laboratory_statistics())["total_services"]==2
        assert (await ServicePriceService(db).get_lab_price_statistics())["total_count"]==2
        await success("update_price",args("price",id=generic["id"],data={"price":2000,"laboratory_id":lab2["id"]}))
        assert (await LaboratoryService(db).get_laboratory_statistics())["total_services"]==3
        assert (await ServicePriceService(db).get_lab_price_statistics())["total_count"]==3
        assert (await db.service_prices.find_one({"id":generic["id"]}))["laboratory_name"]=="Synthetic Lab B"
        injected=await call(full["token"],"update_price",args("price",id=generic["id"],data={"is_active":False}))
        assert injected.status_code==422
        package=await success("create_price",args("price",data={"service_name":"Synthetic complex","price":2200,"service_type":"complex","components":[{"service_id":generic["id"],"quantity":1}]}))
        blocked=await call(full["token"],"delete_price",args("price",id=generic["id"],confirmed=True))
        assert blocked.status_code==409
        await success("delete_price",args("price",id=package["id"],confirmed=True))
        await success("delete_price",args("price",id=generic["id"],confirmed=True))
        assert (await db.service_prices.find_one({"id":generic["id"]}))["is_active"] is False
        unconfirmed=await call(full["token"],"delete_laboratory",args("laboratory_service",id=sample["id"],laboratory_id=lab["id"],confirmed=False))
        assert unconfirmed.status_code==422
        await success("delete_laboratory",args("laboratory_service",id=sample["id"],laboratory_id=lab["id"],confirmed=True))
        await success("delete_laboratory",args("laboratory",id=lab["id"],confirmed=True))
        assert (await db.laboratories.find_one({"id":lab["id"]}))["is_active"] is False
        assert (await db.service_prices.find_one({"id":sample["id"]}))["is_active"] is False
        for resource,col in [("category","service_categories"),("specialty","specialties"),("payment_type","payment_types")]:
            created=await success("create_directory",args(resource,data={"name":"Synthetic "+resource}))
            await success("update_directory",args(resource,id=created["id"],data={"description":"updated"}))
            await success("delete_directory",args(resource,id=created["id"],confirmed=True))
            assert (await db[col].find_one({"id":created["id"]}))["is_active"] is False
        room=await success("create_room",args("room",data={"name":"Synthetic room"}))
        await success("update_room",args("room",id=room["id"],data={"description":"updated"}))
        await success("delete_room",args("room",id=room["id"],confirmed=True))
        assert (await db.rooms.find_one({"id":room["id"]}))["is_active"] is False


@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("mcp.server.streamable_http_manager") is None, reason="modern MCP SDK")
async def test_catalog_mutation_tools_through_mcp_wire(synthetic, monkeypatch):
    from uuid import uuid4
    import database
    from routers import laboratories
    from server import app
    from tools.finance_mcp.http_server import create_http_app, MCP_PATH
    db,_=synthetic
    await seed(db)
    monkeypatch.setattr(database,"db",db)
    monkeypatch.setattr(laboratories,"db",db)
    backend=httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=backend,base_url=API_ORIGIN) as client:
        key=await create(client,["laboratories","laboratory_create","laboratory_delete"])
    sidecar=create_http_app(BINDING,api_transport=backend)
    async with sidecar.router.lifespan_context(sidecar),httpx.AsyncClient(transport=httpx.ASGITransport(app=sidecar),
        base_url=API_ORIGIN,headers={**token_header(key["token"]),"Accept":"application/json, text/event-stream",
        "MCP-Protocol-Version":"2025-06-18"}) as client:
        async def rpc(method, params):
            result=await client.post(MCP_PATH,json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
            assert result.status_code==200,result.text
            return result.json()["result"]
        tools={item["name"]:item for item in (await rpc("tools/list",{}))["tools"]}
        assert set(tools)=={"read_laboratories","create_laboratory","delete_laboratory"}
        assert tools["read_laboratories"]["annotations"]["readOnlyHint"]
        assert not tools["create_laboratory"]["annotations"]["readOnlyHint"]
        assert tools["delete_laboratory"]["annotations"]["destructiveHint"]
        body={"resource":"laboratory","operation_id":str(uuid4()),"data":{"name":"Synthetic wire lab"}}
        answer=await rpc("tools/call",{"name":"create_laboratory","arguments":body})
        assert not answer.get("isError"),answer
        record=json.loads(answer["content"][0]["text"])
        assert record["status"]=="created"
        # Revoke write access before the next request; deletion must not occur.
        await db.mcp_connections.update_one({"_id":key["connection"]["id"]},{"$set":{"sections":["laboratories"]}})
        denied=await rpc("tools/call",{"name":"delete_laboratory","arguments":{
            "resource":"laboratory","id":record["id"],"operation_id":str(uuid4()),"confirmed":True}})
        assert denied["isError"]
        assert (await db.laboratories.find_one({"id":record["id"]}))["is_active"] is True


@pytest.mark.asyncio
async def test_imported_lab_price_uses_identity_and_category_without_overwriting_general_price(synthetic):
    from io import BytesIO
    from openpyxl import Workbook
    from services.price_import_service import PriceImportService
    from services.service_price_service import ServicePriceService
    from models.services import ServicePriceCreate
    db,_=synthetic
    normal=await ServicePriceService(db).create_service_price(ServicePriceCreate(
        service_name="Synthetic B12",category="General",price=100))
    wb=Workbook()
    wb.active.append(["Название","Цена"])
    wb.active.append(["Synthetic B12",5100])
    stream=BytesIO()
    wb.save(stream)
    content=stream.getvalue()
    importer=PriceImportService(db)
    lab={"id":"synthetic-lab","name":"Synthetic Laboratory"}
    first=await importer.import_file(content,"synthetic.xlsx",laboratory=lab)
    assert first["services"]["created"]==1
    imported=await db.service_prices.find_one({"laboratory_id":lab["id"]})
    assert imported["laboratory_name"]==lab["name"] and imported["category"]==lab["name"]
    assert imported["price"]==5100
    assert (await db.service_prices.find_one({"id":normal.id}))["price"]==100
    repeat=await importer.import_file(content,"synthetic.xlsx",laboratory=lab)
    assert repeat["services"]["skipped"]==1 and await db.service_prices.count_documents({})==2


@pytest.mark.asyncio
async def test_doctor_rate_actions_use_real_doctor_routes(synthetic, monkeypatch):
    from uuid import uuid4
    import database
    from routers import doctors
    from server import app
    db, _ = synthetic
    await seed(db)
    monkeypatch.setattr(database, "db", db)
    monkeypatch.setattr(doctors, "db", db)
    await db.doctors.insert_one(dict(id="rate-doctor", full_name="Synthetic Doctor", is_active=True,
        payment_type="percentage", payment_value=20, currency="KZT", consultation_compensation_mode=None,
        services=["existing-service"], payment_mode="general"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        read = await create(client, ["doctor_rates"])
        write = await create(client, ["doctor_rates", "doctor_rates_edit"])
        async def call(token, name, args):
            return await client.post(PORTAL_CALL_PATH, headers=token_header(token),
                json={"name":name, "arguments":args})
        def args(data, **kwargs):
            return dict(resource="doctor_rate", id="rate-doctor", operation_id=str(uuid4()),
                        confirmed=True,data=data, **kwargs)
        answer=await call(read["token"],"read_doctor_rates",{"resource":"doctor","path":{"doctor_id":"rate-doctor"}})
        assert answer.status_code==200, answer.text
        assert answer.json()["result"]["payment_value"]==20
        command=args(dict(payment_type="fixed",payment_value=500,consultation_compensation_mode="none"))
        assert (await call(read["token"],"update_doctor_rate",command)).status_code==403
        denied={**command,"confirmed":False}
        assert (await call(write["token"],"update_doctor_rate",denied)).status_code==422
        for invalid in (dict(payment_type="percentage",payment_value=101),
                        dict(payment_type="hybrid",payment_value=500),
                        dict(payment_type="monthly"),
                        dict(full_name="forbidden"), dict(services=[])):
            assert (await call(write["token"],"update_doctor_rate",args(invalid))).status_code==422
        result=await call(write["token"],"update_doctor_rate",command)
        assert result.status_code==200,result.text
        assert (await call(write["token"],"update_doctor_rate",command)).json()["result"]["duplicate"]
        for data in (dict(payment_type="percentage",payment_value=30),
                     dict(payment_type="hybrid",payment_value=500,hybrid_percentage_value=15),
                     dict(payment_type="monthly",payment_value=150000)):
            result=await call(write["token"],"update_doctor_rate",args(data))
            assert result.status_code==200,result.text
        row=await db.doctors.find_one({"id":"rate-doctor"})
        assert row["payment_type"]=="monthly" and row["payment_value"]==150000
        assert row["full_name"]=="Synthetic Doctor" and row["services"]==["existing-service"]
        result=await call(write["token"],"update_doctor_rate",args(dict(consultation_compensation_mode="separate",
                       consultation_payment_type="fixed",consultation_payment_value=1000)))
        assert result.status_code==200,result.text
        await db.staff.update_one({"_id":"owner"},{"$pull":{"custom_permissions":"payroll_view"}})
        assert (await call(write["token"],"update_doctor_rate",args(dict(payment_value=99)))).status_code==403


@pytest.mark.asyncio
async def test_clinic_cash_explicit_grant_does_not_elevate_other_tools(synthetic, monkeypatch):
    db, _ = synthetic
    await seed(db)
    import database
    from routers import services_router
    from server import app
    monkeypatch.setattr(database, "db", db)
    observed = []
    async def load_report(report_db, **params):
        assert report_db is db
        observed.append(params)
        return {"scope": params["scope"], "total": 200 if params["scope"] == "all" else 10}
    monkeypatch.setattr(services_router, "load_report", load_report)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        narrow = await create(client, ["finance"])
        wide = await create(client, ["finance", "finance_cash"])
        async def call(key, tool):
            return await client.post(PORTAL_CALL_PATH, headers=token_header(key["token"]),
                json={"name": tool, "arguments": {"resource": "operations", "query": {"day": "2026-12-14"}}})
        assert (await call(narrow, "read_finance_cash")).status_code == 403
        for key, tool, expected in ((narrow,"read_finance","mine"), (wide,"read_finance","mine"),
                                    (wide,"read_finance_cash","all")):
            response = await call(key, tool)
            assert response.status_code == 200, response.text
            assert response.json()["result"]["scope"] == expected
        assert [row["scope"] for row in observed] == ["mine","mine","all"]
        assert (await client.get("/api/reports/services-report/operations?day=2026-12-14",
                                headers=token_header(wide["token"]))).status_code == 401
        await client.patch("/api/modules/mcp/"+wide["connection"]["id"], headers=staff_header(),
            json={"name":"cash revoked","sections":["finance"],"confirmed":True})
        assert (await call(wide, "read_finance_cash")).status_code == 403
        assert (await call(wide, "read_finance")).json()["result"]["scope"] == "mine"


@pytest.mark.asyncio
async def test_creation_statistics_uses_clinic_creation_day_and_unknown_bucket(synthetic, monkeypatch):
    from datetime import datetime, timezone
    import database
    from server import app
    db, _ = synthetic
    await seed(db)
    monkeypatch.setattr(database, "db", db)
    def at(day, hour):
        return datetime(2026,12,day,hour,tzinfo=timezone.utc)
    await db.appointments.insert_many([
        {"created_at":at(13,19),"appointment_date":"2027-01-01","created_by":"other","created_by_role":"admin","creation_source":"staff"},
        {"created_at":at(14,9),"appointment_date":"2027-01-02","creation_source":"self_booking","created_by_role":"patient"},
        {"created_at":at(14,18),"appointment_date":"2026-12-20"},
        {"created_at":at(14,19),"appointment_date":"2026-12-14","created_by":"outside","creation_source":"staff"},
    ])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        key = await create(client, ["calendar"])
        response = await client.post(PORTAL_CALL_PATH,headers=token_header(key["token"]),
            json={"name":"read_calendar","arguments":{"resource":"creation_statistics",
                "query":{"date_from":"2026-12-14","date_to":"2026-12-14"}}})
        assert response.status_code == 200,response.text
        result = response.json()["result"]
        assert result["total"] == 3 and result["unknown_count"] == 1
        assert {row["creation_source"]:row["count"] for row in result["items"]} == {"staff":1,"self_booking":1,"unknown":1}
        assert next(row for row in result["items"] if row["creation_source"]=="staff")["created_by"] == "other"
        assert "outside" not in response.text


@pytest.mark.asyncio
async def test_service_and_plan_statistics_same_net_and_patient_debt(synthetic, monkeypatch):
    from datetime import datetime
    import database
    from routers import services_router, treatment_plans
    from server import app
    db, _ = synthetic
    await seed(db)
    monkeypatch.setattr(database, "db", db)
    monkeypatch.setattr(services_router, "db", db)
    monkeypatch.setattr(treatment_plans, "db", db)
    await db.patients.insert_one({"id":"p","full_name":"Synthetic patient","phone":"70000000000"})
    await db.treatment_plans.insert_one({"id":"plan","patient_id":"p","created_at":datetime(2026,12,14),
        "total_cost":150000,"paid_amount":20000,"services":[{"service_name":"A","total_price":100000,
        "discount_amount":50000,"paid_amount":20000},{"service_name":"B","total_price":50000,"paid_amount":0}]})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as client:
        key=await create(client,["finance","statistics"])
        async def read(tool,args):
            response=await client.post(PORTAL_CALL_PATH,headers=token_header(key["token"]),
                json={"name":tool,"arguments":args})
            assert response.status_code==200,response.text
            return response.json()["result"]
        report=await read("read_finance",{"resource":"summary","query":{"year":2026,"month":12}})
        overview=await read("read_statistics",{"resource":"treatment_plans","query":{"date_from":"2026-12-01","date_to":"2026-12-31"}})
        patients=await read("read_statistics",{"resource":"patient_treatment"})
        t,o,p=report["totals"],overview["overview"],patients["patient_statistics"][0]
        assert t["total_expected"]==o["total_cost"]==p["total_cost"]==100000
        assert t["total_paid"]==o["total_paid"]==p["total_paid"]==20000
        assert t["total_outstanding"]==o["outstanding_amount"]==p["outstanding_amount"]==80000


@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("mcp.server.streamable_http_manager") is None, reason="modern MCP SDK")
async def test_cash_and_bookings_through_real_mcp_wire(synthetic, monkeypatch):
    from datetime import datetime, timezone
    import database
    from server import app
    from tools.finance_mcp.http_server import create_http_app, MCP_PATH
    db, _ = synthetic
    await seed(db)
    monkeypatch.setattr(database, "db", db)
    at = datetime(2026,12,14,10,tzinfo=timezone.utc)
    await db.payment_logs.insert_many([
        {"type":"deposit_topup","clinic_id":"synthetic","paid_at":at,"paid_by_id":"owner","amount":100,"payment_method":"cash"},
        {"type":"deposit_topup","clinic_id":"synthetic","paid_at":at,"paid_by_id":"other","amount":250,"payment_method":"kaspi"},
    ])
    await db.appointments.insert_one({"created_at":at,"created_by":"other","created_by_role":"admin","creation_source":"staff"})
    backend=httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=backend,base_url=API_ORIGIN) as client:
        key=await create(client,["calendar","finance","finance_cash"])
    sidecar=create_http_app(BINDING,api_transport=backend)
    async with sidecar.router.lifespan_context(sidecar),httpx.AsyncClient(transport=httpx.ASGITransport(app=sidecar),
        base_url=API_ORIGIN,headers={**token_header(key["token"]),"Accept":"application/json, text/event-stream",
        "MCP-Protocol-Version":"2025-06-18"}) as client:
        async def rpc(method,params):
            response=await client.post(MCP_PATH,json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
            assert response.status_code==200,response.text
            return response.json()["result"]
        tools={item["name"]:item for item in (await rpc("tools/list",{}))["tools"]}
        assert set(tools)=={"read_calendar","read_finance","read_finance_cash"}
        assert tools["read_finance_cash"]["annotations"]["readOnlyHint"]
        async def call(name,arguments):
            reply=await rpc("tools/call",{"name":name,"arguments":arguments})
            assert not reply.get("isError"),reply
            return json.loads(reply["content"][0]["text"])
        args={"resource":"operations","query":{"day":"2026-12-14"}}
        own=await call("read_finance",args)
        all_cash=await call("read_finance_cash",args)
        assert own["scope"]=="mine" and own["total"]==100
        assert all_cash["scope"]=="all" and all_cash["total"]==350 and all_cash["count"]==2
        assert all_cash["daily"]["received_minor"]==35000
        kpi=await call("read_calendar",{"resource":"creation_statistics","query":{"date_from":"2026-12-14","date_to":"2026-12-14"}})
        assert kpi["total"]==1 and kpi["items"][0]["created_by"]=="other"


@pytest.mark.asyncio
async def test_conversion_routes_keep_creator_from_authenticated_actor(synthetic, monkeypatch):
    from crm.models.lead import Lead
    from crm.models.client import Client
    from crm.services.integration_service import IntegrationService
    from crm.services import integration_service as integration_module
    from services import notification_sender
    from unittest.mock import AsyncMock
    db,_=synthetic
    await seed(db)
    async def resolve(db, booking):
        return {**booking, "appointment_date":"2026-12-14","appointment_time":"10:00","end_time":"10:30"}
    monkeypatch.setattr(integration_module,"resolve_booking_time",resolve)
    monkeypatch.setattr(notification_sender,"notify_created_appointment",AsyncMock())
    service=IntegrationService(db)
    service.lead_service.get_lead_by_id=AsyncMock(return_value=Lead(id="lead",first_name="Synthetic",phone="+77000000003",source="phone"))
    service.lead_service.convert_to_client=AsyncMock()
    service.client_service.create_client=AsyncMock(return_value=SimpleNamespace(id="client"))
    service.client_service.link_to_hms_patient=AsyncMock()
    actor=SimpleNamespace(id="registrar",role="administrator")
    body={"doctor_id":"doctor","appointment_date":"2026-12-14","appointment_time":"10:00","created_by":"forged"}
    first=await service.convert_lead_to_patient("lead",True,True,body.copy(),creator=actor)
    service.client_service.get_client_by_id=AsyncMock(return_value=Client(id="client-two",first_name="Synthetic",last_name="Client",phone="+77000000004"))
    second=await service.convert_client_to_hms_patient("client-two",True,body.copy(),creator=actor)
    for result in (first,second):
        saved=await db.appointments.find_one({"id":result["appointment_id"]})
        assert saved["created_by"]=="registrar" and saved["creation_source"]=="staff"
