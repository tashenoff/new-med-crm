"""Full synthetic MCP wire to the real protected stock journal and lifecycle."""
import json
import importlib.util
from uuid import uuid4
import pytest
import httpx
from fastapi import FastAPI
from test_portal_mcp import synthetic, seed, create, token_header, staff_header, api, auth, BINDING
from reporting.portal_catalog import PORTAL_CALL_PATH, PORTAL_ACCESS_PATH
from reporting.live_access import API_ORIGIN
from api_permissions import install_api_permissions

def real_app(db, monkeypatch):
    from routers import warehouse, materials, inventory, modules
    for module in (warehouse, materials, modules, inventory):
        monkeypatch.setattr(module,"db",db)
    app=FastAPI()
    app.include_router(api.router)
    for router in (warehouse.warehouse_router, materials.materials_router, inventory.inventory_router, modules.modules_router):
        app.include_router(router,prefix="/api")
    install_api_permissions(app)
    app.dependency_overrides[auth.get_database]=lambda:db
    return app

SECTIONS=["marketplace","marketplace_transition","warehouse","warehouse_operations","warehouse_configuration",
          "warehouse_material_create","warehouse_material_edit","warehouse_material_delete",
          "warehouse_material_restore","warehouse_reversal"]

def confirmed(**kwargs):
    return {"operation_id":str(uuid4()),"confirmed":True,**kwargs}

@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("mcp.server.streamable_http_manager") is None, reason="modern MCP SDK")
async def test_warehouse_lifecycle_and_journal_through_mcp(synthetic,monkeypatch):
    db,_=synthetic
    await seed(db)
    app=real_app(db,monkeypatch)
    from tools.finance_mcp.http_server import create_http_app, MCP_PATH
    transport=httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport,base_url=API_ORIGIN) as client:
        read=await create(client,["marketplace","warehouse"])
        full=await create(client,SECTIONS)
        async def call_as(key,name,args):
            return await client.post(PORTAL_CALL_PATH,headers=token_header(key["token"]),json={"name":name,"arguments":args})
        assert (await call_as(read,"change_warehouse_module",confirmed(action="resume",revision=1))).status_code==403
        assert (await client.post("/api/modules/mcp",headers=staff_header(),json={"name":"bad","sections":["warehouse_operations"],"confirmed":True})).status_code==422
        assert (await call_as(full,"record_warehouse_operation",confirmed(command={"kind":"inventory","location_id":"main","lines":[]}))).status_code==403
    sidecar=create_http_app(BINDING,api_transport=transport)
    async with sidecar.router.lifespan_context(sidecar), httpx.AsyncClient(transport=httpx.ASGITransport(app=sidecar),
      base_url=API_ORIGIN,headers={**token_header(full["token"]),"Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2025-06-18"}) as client:
        async def rpc(method,params):
            r=await client.post(MCP_PATH,json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
            assert r.status_code==200,r.text
            return r.json()["result"]
        async def call(name,args, error=None):
            r=await rpc("tools/call",{"name":name,"arguments":args})
            if error:
                assert r.get("isError") and error in r["content"][0]["text"],r
                return
            assert not r.get("isError"),r
            return json.loads(r["content"][0]["text"])
        tools={x["name"]:x for x in (await rpc("tools/list",{}))["tools"]}
        assert set(tools)=={"read_marketplace","change_warehouse_module"}
        assert tools["read_marketplace"]["annotations"]["readOnlyHint"]
        assert not tools["change_warehouse_module"]["annotations"]["readOnlyHint"]
        status=await call("read_marketplace",{})
        assert status["mode"]=="paused"
        await call("change_warehouse_module",confirmed(action="resume",revision=0),"WAREHOUSE_CONFLICT_RECHECK")
        resume=confirmed(action="resume",revision=status["revision"])
        assert (await call("change_warehouse_module",resume))["mode"]=="active"
        assert (await call("change_warehouse_module",resume))["duplicate"]
        tools={x["name"]:x for x in (await rpc("tools/list",{}))["tools"]}
        assert "record_warehouse_operation" in tools and "create_warehouse_material" in tools
        assert tools["record_warehouse_operation"]["annotations"]["destructiveHint"]
        material=await call("create_warehouse_material",{"resource":"material","operation_id":str(uuid4()),"data":{"name":"Synthetic stock", "unit":"pcs"}})
        mid=material["id"]
        await call("update_warehouse_material",{"resource":"material","id":mid,"operation_id":str(uuid4()),"data":{"balance":999}},"INVALID_ARGUMENTS")
        await call("update_warehouse_material",{"resource":"material","id":mid,"operation_id":str(uuid4()),"data":{"barcode":"synthetic"}})
        empty=await call("create_warehouse_material",{"resource":"material","operation_id":str(uuid4()),"data":{"name":"Unused synthetic", "unit":"pcs"}})
        assert (await call("delete_warehouse_material",{"resource":"material","id":empty["id"],"operation_id":str(uuid4()),"confirmed":True}))["status"]=="deactivated"
        assert (await call("restore_warehouse_material",confirmed(id=empty["id"])))["status"]=="restored"
        await call("configure_warehouse",confirmed(command={"kind":"unit","name":"Synthetic unit"}))
        supplier=await call("configure_warehouse",confirmed(command={"kind":"supplier","name":"Synthetic supplier"}))
        sid=supplier["config"]["item"]["id"]
        location=await call("configure_warehouse",confirmed(command={"kind":"location","name":"Synthetic cabinet"}))
        lid=location["config"]["item"]["id"]
        ref=await call("read_warehouse",{"resource":"reference"})
        reason=ref["reasons"][1]
        receipt=confirmed(command={"kind":"receipt","supplier_id":sid,"location_id":"main","lines":[{"material_id":mid,"quantity":"10","purchase_price":"100"}]})
        assert (await call("record_warehouse_operation",receipt))["kind"]=="receipt"
        count=confirmed(command={"kind":"inventory","location_id":"main","lines":[{"material_id":mid,"quantity":"7","expected_quantity":"10"}]})
        event=await call("record_warehouse_operation",count)
        assert event["counts"][0]["difference"]=="-3"
        assert (await call("record_warehouse_operation",count))["duplicate"]
        await call("record_warehouse_operation",confirmed(command=count["command"]),"WAREHOUSE_CONFLICT_RECHECK")
        await call("record_warehouse_operation",confirmed(command={"kind":"transfer","location_id":"main","target_location_id":lid,"lines":[{"material_id":mid,"quantity":"2"}]}))
        writeoff=await call("record_warehouse_operation",confirmed(command={"kind":"writeoff","location_id":lid,"reason":reason,"lines":[{"material_id":mid,"quantity":"1"}]}))
        await call("reverse_warehouse_writeoff",confirmed(location_id=lid,original_id=writeoff["event_id"],comment="Synthetic correction"))
        rows=(await call("read_warehouse",{"resource":"positions","query":{"material_id":mid}}))["rows"]
        assert {r["location_id"]:r["quantity"] for r in rows}=={"main":"5",lid:"2"}
        journal=await call("read_warehouse",{"resource":"journal","query":{"kind":"inventory"}})
        assert len(journal["events"])==1 and journal["events"][0]["counts"][0]["actual"]=="7"
        assert "unit_cost" not in str(rows)
        assert await db.warehouse_journal_v1.count_documents({"kind":"inventory"})==1
        assert await db.warehouse_journal_v1.count_documents({"kind":"reverse"})==1
        await call("record_warehouse_operation",confirmed(command={"kind":"consumption","location_id":lid,"lines":[]}),"INVALID_ARGUMENTS")
        await call("record_warehouse_operation",{**receipt,"confirmed":False},"INVALID_ARGUMENTS")
        await call("delete_warehouse_material",{"resource":"material","id":mid,"operation_id":str(uuid4()),"confirmed":True},"CATALOG_OPERATION_REJECTED")
        status=await call("read_marketplace",{})
        await call("change_warehouse_module",confirmed(action="pause",revision=status["revision"]))
        names={x["name"] for x in (await rpc("tools/list",{}))["tools"]}
        assert names=={"read_marketplace","change_warehouse_module"}
        await call("record_warehouse_operation",receipt,"FORBIDDEN")
    assert await db.clinic_modules.count_documents({"mode":"paused"})==1

@pytest.mark.asyncio
async def test_preparation_reconciliation_and_revocation(synthetic,monkeypatch):
    db,_=synthetic
    await seed(db)
    await db.clinic_modules.update_one({"_id":"warehouse_v2"},{"$set":{"mode":"legacy","revision":1}})
    await db.materials.insert_one({"id":"legacy","name":"Synthetic legacy","unit":"pcs","balance":5,"is_active":True})
    app=real_app(db,monkeypatch)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=API_ORIGIN) as client:
        key=await create(client,SECTIONS)
        async def call(name,arguments,status=200):
            r=await client.post(PORTAL_CALL_PATH,headers=token_header(key["token"]),json={"name":name,"arguments":arguments})
            assert r.status_code==status,r.text
            return r.json().get("result")
        await call("change_warehouse_module",confirmed(action="connect_empty",revision=1),409)
        prep=await call("change_warehouse_module",confirmed(action="prepare",revision=1))
        assert prep["mode"]=="preparation"
        assert prep["pending_count"]==1
        old_key=await create(client,["warehouse"])
        assert (await client.get(PORTAL_ACCESS_PATH,headers=token_header(old_key["token"]))).status_code==403
        await call("read_warehouse",{"resource":"reference"})
        await call("change_warehouse_module",confirmed(action="activate",revision=prep["revision"],reconciled=True),409)
        await call("record_warehouse_operation",confirmed(command={"kind":"opening","location_id":"main","comment":"Counted physically","lines":[{"material_id":"legacy","quantity":"5","purchase_price":"1"}]}))
        current=await call("read_marketplace",{})
        assert current["pending_count"]==0
        await call("change_warehouse_module",confirmed(action="activate",revision=current["revision"],reconciled=False),409)
        activated=await call("change_warehouse_module",confirmed(action="activate",revision=current["revision"],reconciled=True))
        assert activated["mode"]=="active"
        await db.staff.update_one({"_id":"owner"},{"$pull":{"custom_permissions":"warehouse_edit"}})
        await call("record_warehouse_operation",confirmed(command={"kind":"inventory","location_id":"main","lines":[]}),403)
        assert await db.warehouse_journal_v1.count_documents({})==1
