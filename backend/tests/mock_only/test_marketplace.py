"""Isolated lifecycle tests; no production database or network services."""
import pytest
from uuid import uuid4
from mongomock_motor import AsyncMongoMockClient
from models.auth import UserInDB
from models.material import MaterialUpdate
from models.inventory import InventoryCreate
from fastapi import HTTPException
from services.module_control import module_mode,marketplace_status,transition,warehouse_write
from services.material_service import MaterialService
from services.inventory_service import InventoryService
from services.warehouse_ledger import WarehouseLedger

def user(role="super_admin",permissions=()):
    return UserInDB(id=role,role=role,login=role,full_name=role,hashed_password="mock",permissions=list(permissions))

def cmd(kind,**kw):
    return dict(operation_id=str(uuid4()),kind=kind,**kw)

@pytest.fixture
def db():
    return AsyncMongoMockClient().marketplace_test

@pytest.mark.asyncio
async def test_safe_lifecycle_and_legacy_compatibility(db,monkeypatch):
    from routers import warehouse,materials,inventory
    for router in (warehouse,materials,inventory):
        monkeypatch.setattr(router,"db",db)
    m=MaterialService(db); inv=InventoryService(db); root=user()
    await db.materials.insert_one(dict(id="m",name="Anesthetic",unit="ml",is_active=True,balance=100))
    assert await module_mode(db)=="legacy"
    assert (await materials.list_materials(None,"active",root,m))[0].balance==100
    # Legacy records are preserved, but new writes require the module.
    with pytest.raises(HTTPException):
        await materials.update_material("m",MaterialUpdate(balance=105),root,m)
    assert (await db.materials.find_one({"id":"m"}))["balance"]==100
    with pytest.raises(HTTPException):
        await warehouse.state(root)
    with pytest.raises(HTTPException):
        await warehouse.record(cmd("supplier",name="Test"),root)
    status=await marketplace_status(db)
    prepared=await transition(db,root,"prepare",status["revision"],True)
    assert prepared["mode"]=="preparation" and len(prepared["pending"])==1
    assert (await warehouse.state(root))["mode"]=="preparation"
    # Staff do not see staging journal; legacy records cannot be changed.
    admin=user("admin",["warehouse_view","warehouse_edit"])
    with pytest.raises(HTTPException):
        await warehouse.state(admin)
    assert (await materials.list_materials(None,"active",admin,m))[0].balance==100
    with pytest.raises(HTTPException):
        await materials.update_material("m",MaterialUpdate(balance=0),admin,m)
    with pytest.raises(HTTPException):
        await inventory.create_inventory(InventoryCreate(warehouse_name="main"),admin,inv)
    with pytest.raises(HTTPException):
        await warehouse.record(cmd("writeoff",location_id="main",reason="Потеря",lines=[{"material_id":"m","quantity":"1"}]),root)
    status=await marketplace_status(db)
    with pytest.raises(HTTPException):
        await transition(db,root,"activate",status["revision"],True,True)
    await warehouse.record(cmd("opening",location_id="main",comment="Verified",lines=[{"material_id":"m","quantity":"100","purchase_price":"50"}]),root)
    status=await marketplace_status(db)
    assert not status["pending"]
    with pytest.raises(HTTPException):
        await transition(db,root,"cancel_preparation",status["revision"],True)
    with pytest.raises(HTTPException):
        await transition(db,root,"activate",status["revision"],True,False)
    active=await transition(db,root,"activate",status["revision"],True,True)
    assert active["mode"]=="active"
    assert (await materials.list_materials(None,"active",root,m))[0].balance==100
    assert (await db.materials.find_one({"id":"m"}))["balance"]==100
    await warehouse.record(cmd("writeoff",location_id="main",reason="Потеря",lines=[{"material_id":"m","quantity":"2"}]),root)
    assert (await materials.list_materials(None,"active",root,m))[0].balance==98
    status=await marketplace_status(db)
    paused=await transition(db,root,"pause",status["revision"],True)
    assert paused["mode"]=="paused"
    with pytest.raises(HTTPException):
        await warehouse.state(root)
    with pytest.raises(HTTPException):
        await materials.list_materials(None,"active",root,m)
    with pytest.raises(HTTPException):
        await materials.update_material("m",MaterialUpdate(balance=0),root,m)
    with pytest.raises(HTTPException):
        await warehouse.record(cmd("writeoff",location_id="main",reason="Потеря",lines=[{"material_id":"m","quantity":"2"}]),root)
    resumed=await transition(db,root,"resume",paused["revision"],True)
    assert resumed["mode"]=="active"
    assert (await materials.list_materials(None,"active",root,m))[0].balance==98
    assert len(await WarehouseLedger(db).events())==2

@pytest.mark.asyncio
async def test_permission_and_atomic_transition(db):
    root=user()
    state=await marketplace_status(db)
    with pytest.raises(HTTPException) as denied:
        await transition(db,user("admin",["system_settings"]),"prepare",state["revision"],True)
    assert denied.value.status_code==403
    async with warehouse_write(db,{"legacy"}):
        current=await marketplace_status(db)
        assert current["busy"]
        with pytest.raises(HTTPException):
            await transition(db,root,"prepare",current["revision"],True)
    with pytest.raises(HTTPException):
        await transition(db,root,"prepare",state["revision"],True)
    current=await marketplace_status(db)
    prepared=await transition(db,root,"prepare",current["revision"],True)
    assert prepared["mode"]=="preparation"
    back=await transition(db,root,"cancel_preparation",prepared["revision"],True)
    assert back["mode"]=="legacy"

@pytest.mark.asyncio
async def test_module_route_boundary(db):
    from api_permissions import requirements
    assert requirements("/api/modules/status","GET")==()
    assert requirements("/api/modules/marketplace","GET")==("system_settings",)
    assert requirements("/api/modules/warehouse/transition","POST")==("system_settings",)

@pytest.mark.asyncio
async def test_empty_clinic_connects_directly_and_keeps_ledger_empty(db,monkeypatch):
    from routers import modules,warehouse,materials
    for router in (modules,warehouse,materials):
        monkeypatch.setattr(router,"db",db)
    root=user()
    assert (await marketplace_status(db))["can_connect_directly"]
    before=await marketplace_status(db)
    result=await modules.change(modules.TransitionRequest(action="connect_empty",revision=before["revision"],confirmed=True),root)
    assert result["mode"]=="active"
    assert (await warehouse.state(root))["rows"]==[]
    assert await db.warehouse_journal_v1.count_documents({})==0
    assert await db.materials.count_documents({})==0

@pytest.mark.parametrize("collection,document",[
    ("materials",{"id":"old","balance":0}),("inventories",{"number":1}),
    ("inventory_operations",{"id":"old"}),("warehouse_journal_v1",{"_id":1,"kind":"receipt"}),
    ("service_prices",{"id":"svc","materials":[{"material_id":"old"}]})
])
@pytest.mark.asyncio
async def test_direct_connect_denied_if_old_data_exists(db,collection,document):
    root=user()
    snapshot=await marketplace_status(db)
    assert snapshot["can_connect_directly"]
    await db[collection].insert_one(document)
    checked=await marketplace_status(db)
    assert not checked["can_connect_directly"]
    with pytest.raises(HTTPException) as exc:
        await transition(db,root,"connect_empty",snapshot["revision"],True)
    assert exc.value.status_code==409
    assert await module_mode(db)=="legacy"
