"""Warehouse MVP tests. Isolated Mongo mock only; never connect to a clinic."""
import asyncio
from decimal import Decimal
from datetime import date,timedelta
from uuid import uuid4
import pytest
from fastapi import HTTPException
from mongomock_motor import AsyncMongoMockClient
from services.warehouse_ledger import WarehouseLedger, stock_rows, project, today
from services.material_service import MaterialService
from models.material import MaterialCreate,MaterialUpdate

@pytest.fixture
def db():
    return AsyncMongoMockClient().warehouse_test

ACTOR={"id":"tester","name":"Test"}
def cmd(kind,**kw):
    return dict(kind=kind,operation_id=str(uuid4()),**kw)

async def prepare(db):
    await db.clinic_modules.insert_one({"_id":"warehouse_v2","mode":"active","revision":0,"active_writes":0})
    await db.materials.insert_many([{"id":"m","name":"Anesthetic","unit":"ml","is_active":True,"warehouses":[{"warehouse_name":"main","min_stock":30}],"balance":0},
                                  {"id":"g","name":"Gloves","unit":"pcs","is_active":True}])
    ledger=WarehouseLedger(db)
    supplier=await ledger.record(cmd("supplier",name="Vendor"),ACTOR)
    room=await ledger.record(cmd("location",name="Room A",room_id="room-a"),ACTOR)
    return ledger,supplier["config"]["item"]["id"],room["config"]["item"]["id"]

def receipt(supplier,quantity,price,pack=1,expiry=None,mid="m",location="main"):
    return cmd("receipt",location_id=location,supplier_id=supplier,date=today(),
               lines=[dict(material_id=mid,quantity=str(quantity),pack_size=str(pack),purchase_price=str(price),purchase_unit="box",expiry=expiry)])
def movement(kind,location,quantity,mid="m",**kw):
    return cmd(kind,location_id=location,lines=[dict(material_id=mid,quantity=str(quantity))],**kw)

@pytest.mark.asyncio
async def test_receipts_fifo_price_and_transfer(db):
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,5000,100),ACTOR)
    await l.record(receipt(v,10,6000,100),ACTOR)
    e=await l.record(movement("writeoff","main",1200,reason="Внутренние нужды"),ACTOR)
    assert [Decimal(x["quantity"]) for x in e["changes"]]==[-1000,-200]
    assert sum(Decimal(x["cost"]) for x in e["changes"])==-62000
    await l.record(movement("transfer","main",300,target_location_id=room),ACTOR)
    rows=stock_rows(await l.events(),await l.materials())
    m=[r for r in rows if r["material_id"]=="m"]
    assert sum(Decimal(r["quantity"]) for r in m)==800
    assert sum(Decimal(r["value"]) for r in m)==48000
    assert next(r for r in m if r["location_id"]==room)["quantity"]=="300"

@pytest.mark.asyncio
async def test_fefo_and_expired_clinical_and_reverse(db):
    l,v,room=await prepare(db)
    expires=lambda offset:(date.fromisoformat(today())+timedelta(days=offset)).isoformat()
    for exp,price in [(expires(20),50),(expires(5),70),(expires(-1),30)]:
        await l.record(receipt(v,10,price,expiry=exp,location=room),ACTOR)
    e=await l.record(movement("consumption",room,12,clinical={"key":"p:e","doctor_id":"doc","patient_id":"p"}),ACTOR,{room})
    assert [Decimal(r["unit_cost"]) for r in e["changes"]]==[70,50]
    with pytest.raises(HTTPException) as exc:
        await l.record(movement("consumption",room,9,clinical={"key":"p:e2"}),ACTOR,{room})
    assert exc.value.status_code==409
    rev=await l.record(cmd("reverse",location_id=room,original_id=e["_id"],comment="Error"),ACTOR)
    assert sum(Decimal(r["quantity"]) for r in rev["changes"])==12
    with pytest.raises(HTTPException):
        await l.record(cmd("reverse",location_id=room,original_id=e["_id"],comment="Error"),ACTOR)
    await l.record(movement("consumption",room,12,clinical={"key":"p:e","doctor_id":"doc"}),ACTOR,{room})

@pytest.mark.asyncio
async def test_inventory_history_and_atomic_multi_line(db):
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,10),ACTOR)
    with pytest.raises(HTTPException):
        await l.record(cmd("writeoff",location_id="main",reason="Потеря",
          lines=[{"material_id":"m","quantity":"1"},{"material_id":"g","quantity":"1"}]),ACTOR)
    assert len(await l.events())==3
    with pytest.raises(HTTPException):
        await l.record(cmd("inventory",location_id="main",lines=[{"material_id":"m","quantity":"8","expected_quantity":"9"}]),ACTOR)
    inv=await l.record(cmd("inventory",location_id="main",lines=[{"material_id":"m","quantity":"8","expected_quantity":"10"}]),ACTOR)
    assert inv["counts"][0]["difference"]=="-2"
    assert inv["changes"][0]["quantity"]=="-2"
    await l.record(cmd("inventory",location_id="main",lines=[{"material_id":"m","quantity":"10","expected_quantity":"8","purchase_price":"30"}]),ACTOR)
    r=next(r for r in stock_rows(await l.events(),await l.materials()) if r["location_id"]=="main" and r["material_id"]=="m")
    assert Decimal(r["quantity"])==10 and Decimal(r["value"])==140

@pytest.mark.asyncio
async def test_idempotency_no_negative_or_duplicate_consumption(db):
    l,v,room=await prepare(db)
    await l.record(receipt(v,5,10),ACTOR)
    command=movement("writeoff","main",3,reason="Потеря")
    a=await l.record(dict(command),ACTOR)
    b=await l.record(dict(command),ACTOR)
    assert a["_id"]==b["_id"]
    with pytest.raises(HTTPException):
        await l.record(dict(command,comment="changed"),ACTOR)
    with pytest.raises(HTTPException):
        await l.record(movement("writeoff","main",3,reason="Потеря"),ACTOR)
    for quantity in ["NaN","Infinity","-1"]:
        with pytest.raises(HTTPException):
            await l.record(movement("writeoff","main",quantity,reason="Потеря"),ACTOR)
    with pytest.raises(HTTPException):
        await l.record(movement("writeoff","main",1,reason="Потеря"),ACTOR,{room})
    e=await l.record(movement("consumption","main",1,clinical={"key":"plan:occ"}),ACTOR)
    with pytest.raises(HTTPException):
        await l.record(movement("consumption","main",1,clinical={"key":"plan:occ"}),ACTOR)
    assert sum(Decimal(c["quantity"]) for c in e["changes"])==-1

@pytest.mark.asyncio
async def test_parallel_withdrawal_cannot_overdraw(db):
    l,v,room=await prepare(db)
    await l.record(receipt(v,5,10),ACTOR)
    results=await asyncio.gather(*[l.record(movement("writeoff","main",4,reason="Потеря"),ACTOR) for _ in range(2)],return_exceptions=True)
    assert sum(isinstance(r,dict) for r in results)==1
    assert sum(isinstance(r,HTTPException) for r in results)==1

@pytest.mark.asyncio
async def test_catalog_and_legacy_stock_not_rewritten(db):
    l,v,room=await prepare(db)
    await db.materials.update_one({"id":"m"},{"$set":{"balance":95}})
    rows=stock_rows(await l.events(),await l.materials())
    assert next(r for r in rows if r["material_id"]=="m" and r["location_id"]=="main")["quantity"]=="0"
    assert (await db.materials.find_one({"id":"m"}))["balance"]==95
    with pytest.raises(HTTPException):
        await MaterialService(db).update_material("m",MaterialUpdate(balance=30))
    with pytest.raises(HTTPException):
        await MaterialService(db).update_material("m",MaterialUpdate(unit="l"))
    await l.record(cmd("opening",location_id="main",comment="Count verified",lines=[dict(material_id="m",quantity="5",purchase_price="20")]),ACTOR)
    with pytest.raises(HTTPException):
        await l.record(cmd("opening",location_id="main",comment="Duplicate",lines=[dict(material_id="m",quantity="5",purchase_price="20")]),ACTOR)
    assert (await db.materials.find_one({"id":"m"}))["balance"]==95

@pytest.mark.asyncio
async def test_clinical_scope_idempotency_and_cost_redaction(db,monkeypatch):
    from routers import warehouse
    from models.auth import UserInDB
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,50,location=room),ACTOR)
    await db.service_prices.insert_one({"id":"svc","service_name":"Treatment","materials":[{"material_id":"m","material_name":"Anesthetic","unit":"ml","quantity":1.5}]})
    await db.doctors.insert_one({"id":"doc","full_name":"Dr Test"})
    await db.rooms.insert_one({"id":"room-a","name":"Room A"})
    await db.treatment_plans.insert_one({"id":"p","patient_id":"patient","appointment_ids":["a"],
        "accounting_events":[{"event_id":"e","kind":"service_completion","doctor_id":"doc","service_id":"svc","service_row_id":"row","occurrence_id":"occ"},
                             {"event_id":"other","kind":"service_receipt","doctor_id":"doc","service_id":"svc"}]})
    await db.appointments.insert_many([{"id":"a","patient_id":"patient","doctor_id":"doc","room_id":"room-a","appointment_date":today(),"status":"completed"},
                                      {"id":"bad","patient_id":"patient","doctor_id":"doc","room_id":"room-a","appointment_date":today(),"status":"cancelled"}])
    monkeypatch.setattr(warehouse,"db",db)
    user=UserInDB(role="doctor",doctor_id="doc",full_name="Dr Test",hashed_password="x",permissions=["warehouse_view","warehouse_edit","patients_view","patients_edit"])
    opts=await warehouse.proposal("p",user)
    assert len(opts)==1 and opts[0]["visits"][0]["id"]=="a" and len(opts[0]["visits"])==1
    body=dict(operation_id=str(uuid4()),event_id="e",appointment_id="a",lines=[{"material_id":"m","quantity":"2"}])
    a=await warehouse.consume("p",body,user); b=await warehouse.consume("p",body,user)
    assert a["_id"]==b["_id"] and "unit_cost" not in a["changes"][0]
    assert a["clinical"]["patient_id"]=="patient"
    assert not await warehouse.proposal("p",user)
    different=UserInDB(role="doctor",doctor_id="other",full_name="Other",hashed_password="x",permissions=user.permissions)
    assert not await warehouse.proposal("p",different)
    with pytest.raises(HTTPException):
        await warehouse.consume("p",dict(body,operation_id=str(uuid4())),different)
    state=await warehouse.state(different)
    assert not state["rows"] and not state["history"]


@pytest.mark.asyncio
async def test_cabinet_shortage_independent_of_main_and_opening_verification(db):
    l,v,room=await prepare(db)
    await db.materials.update_one({"id":"m"},{"$set":{"warehouses":[{"warehouse_name":"main","min_stock":0},{"warehouse_name":room,"min_stock":10}],"balance":95}})
    with pytest.raises(HTTPException) as exc:
        await l.record(receipt(v,100,50),ACTOR)
    assert exc.value.status_code==409
    await l.record(cmd("opening",location_id="main",comment="Verified initial count",
      lines=[{"material_id":"m","quantity":"100","purchase_price":"50"}]),ACTOR)
    await l.record(cmd("opening",location_id=room,comment="Verified empty cabinet",
      lines=[{"material_id":"m","quantity":"0"}]),ACTOR)
    rows=stock_rows(await l.events(),await l.materials())
    main=next(r for r in rows if r["material_id"]=="m" and r["location_id"]=="main")
    cabinet=next(r for r in rows if r["material_id"]=="m" and r["location_id"]==room)
    assert main["status"]=="ok" and main["quantity"]=="100"
    assert cabinet["status"]=="none" and Decimal(cabinet["minimum"])-Decimal(cabinet["available"])==10

@pytest.mark.asyncio
async def test_package_component_and_course_are_separate_and_payment_is_not_consumption(db,monkeypatch):
    from routers import warehouse
    from models.auth import UserInDB
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,50,location=room),ACTOR)
    await db.service_prices.insert_one({"id":"svc","service_name":"Service","materials":[{"material_id":"m","material_name":"Anesthetic","unit":"ml","quantity":1.5}]})
    await db.treatment_plans.insert_one({"id":"p","patient_id":"patient","appointment_ids":["a"],"accounting_events":[
        {"event_id":"payment","kind":"component_receipt","doctor_id":"doc","service_id":"svc","service_row_id":"package","component_id":"part"},
        {"event_id":"component","kind":"component_completion","doctor_id":"doc","service_id":"svc","service_row_id":"package","component_id":"part","occurrence_id":"part-1"},
        {"event_id":"session","kind":"session_completion","doctor_id":"doc","service_id":"svc","service_row_id":"course","occurrence_id":"session-1"}]})
    await db.appointments.insert_one({"id":"a","patient_id":"patient","doctor_id":"doc","room_id":"room-a","appointment_date":today(),"status":"completed"})
    monkeypatch.setattr(warehouse,"db",db)
    user=UserInDB(role="doctor",doctor_id="doc",full_name="Doctor",hashed_password="mock",permissions=["warehouse_view","warehouse_edit","patients_view","patients_edit"])
    options=await warehouse.proposal("p",user)
    assert {o["event_id"] for o in options}=={"component","session"}
    assert not any(e["kind"]=="consumption" for e in await l.events())
    for event in ("component","session"):
        body=dict(operation_id=str(uuid4()),event_id=event,appointment_id="a",lines=[{"material_id":"m","quantity":"2"}])
        actual=await warehouse.consume("p",body,user)
        assert actual["_id"]==(await warehouse.consume("p",body,user))["_id"]
    row=next(r for r in stock_rows(await l.events(),await l.materials()) if r["material_id"]=="m" and r["location_id"]==room)
    assert row["quantity"]=="6"
    assert len([e for e in await l.events() if e["kind"]=="consumption"])==2

@pytest.mark.asyncio
async def test_calendar_consumption_without_norm_and_plan_overlap(db,monkeypatch):
    from routers import warehouse
    from models.auth import UserInDB
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,50,location=room),ACTOR)
    await l.record(receipt(v,20,10,mid="g",location=room),ACTOR)
    await db.service_prices.insert_one({"id":"svc","service_name":"No norm", "materials":[]})
    await db.appointments.insert_one({"id":"a","patient_id":"p","doctor_id":"doc","room_id":"room-a","appointment_date":today(),"status":"completed","service_id":"svc"})
    await db.treatment_plans.insert_one({"id":"p1","patient_id":"p","appointment_ids":["a"],"accounting_events":[]})
    monkeypatch.setattr(warehouse,"db",db)
    doc=UserInDB(role="doctor",doctor_id="doc",full_name="Doctor",hashed_password="mock",permissions=["warehouse_view","warehouse_edit","patients_view","patients_edit","calendar_view"])
    quote=await warehouse.appointment_proposal("a",doc)
    assert not quote["options"] and quote["standalone"]["services"][0]["norms"]==[]
    body=dict(operation_id=str(uuid4()),service_id="svc",performed=True,lines=[{"material_id":"m","quantity":"2"},{"material_id":"g","quantity":"3"}])
    first=await warehouse.consume_appointment("a",body,doc)
    assert first["_id"]==(await warehouse.consume_appointment("a",body,doc))["_id"]
    assert first["clinical"]["source"]=="appointment"
    assert first["clinical"]["appointment_id"]=="a"
    assert not (await warehouse.appointment_proposal("a",doc))["standalone"]["services"]
    await db.treatment_plans.update_one({"id":"p1"},{"$set":{"accounting_events":[{"event_id":"e","kind":"service_completion","doctor_id":"doc","service_id":"svc","service_row_id":"r","occurrence_id":"occ"}]}})
    plan=await warehouse.proposal("p1",doc)
    assert len(plan)==1 and not plan[0]["visits"] and plan[0]["already_recorded_visits"]==["a"]
    with pytest.raises(HTTPException):
        await warehouse.consume("p1",dict(operation_id=str(uuid4()),event_id="e",appointment_id="a",performed=True,lines=[{"material_id":"m","quantity":"2"}]),doc)
    # No repeat movement after a plan later gains a completion event.
    assert len([e for e in await l.events() if e["kind"]=="consumption"])==1
    rows=stock_rows(await l.events(),await l.materials())
    assert next(r for r in rows if r["location_id"]==room and r["material_id"]=="m")["quantity"]=="8"

@pytest.mark.asyncio
async def test_plan_consumption_extra_material_and_payment_confirmation(db,monkeypatch):
    from routers import warehouse
    from models.auth import UserInDB
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,50,location=room),ACTOR)
    await l.record(receipt(v,10,15,mid="g",location=room),ACTOR)
    await db.service_prices.insert_one({"id":"svc","service_name":"Treatment", "materials":[{"material_id":"m","quantity":1.5,"unit":"ml","material_name":"Anesthetic"}]})
    await db.appointments.insert_one({"id":"a","patient_id":"p","doctor_id":"doc","room_id":"room-a","appointment_date":today(),"status":"completed","service_id":"svc"})
    await db.treatment_plans.insert_one({"id":"p1","patient_id":"p","appointment_ids":["a"],"accounting_events":[{"event_id":"e","kind":"service_completion","completion_source":"full_payment","doctor_id":"doc","service_id":"svc","service_row_id":"r","occurrence_id":"occ"}]})
    monkeypatch.setattr(warehouse,"db",db)
    doc=UserInDB(role="doctor",doctor_id="doc",full_name="Doctor",hashed_password="mock",permissions=["warehouse_view","warehouse_edit","patients_view","patients_edit","calendar_view"])
    quote=await warehouse.appointment_proposal("a",doc)
    assert len(quote["options"])==1 and not quote["standalone"]["services"]
    assert quote["options"][0]["completion_source"]=="full_payment"
    assert not any(e["kind"]=="consumption" for e in await l.events())
    body=dict(operation_id=str(uuid4()),event_id="e",appointment_id="a",lines=[{"material_id":"m","quantity":"2"},{"material_id":"g","quantity":"1"}])
    with pytest.raises(HTTPException):
        await warehouse.consume("p1",body,doc)
    first=await warehouse.consume("p1",dict(body,performed=True),doc)
    assert len(first["changes"])==2
    assert not (await warehouse.appointment_proposal("a",doc))["standalone"]["services"]
    with pytest.raises(HTTPException):
        await warehouse.consume_appointment("a",dict(operation_id=str(uuid4()),service_id="svc",performed=True,lines=[{"material_id":"m","quantity":"2"}]),doc)
    assert len([e for e in await l.events() if e["kind"]=="consumption"])==1
    assert sum(Decimal(c["cost"]) for e in await l.events() if e["kind"]=="consumption" for c in e["changes"])==-115

@pytest.mark.asyncio
async def test_history_balance_after_complete_operation(db):
    from services.warehouse_ledger import history_with_balances
    l,v,room=await prepare(db)
    await l.record(receipt(v,100,500),ACTOR)
    await l.record(receipt(v,50,600),ACTOR)
    e=await l.record(movement("writeoff","main",120,reason="Потеря"),ACTOR)
    after=history_with_balances(await l.events())
    last=next(x for x in after if x["_id"]==e["_id"])
    assert [Decimal(c["balance_after"]) for c in last["changes"]]==[30,30]
    await l.record(movement("transfer","main",20,target_location_id=room),ACTOR)
    last=history_with_balances(await l.events())[-1]
    assert {(c["location_id"],Decimal(c["balance_after"])) for c in last["changes"]}=={("main",Decimal(10)),(room,Decimal(20))}
    # Derived values are never written back into old journal entries.
    assert all("balance_after" not in c for e in await l.events() for c in e.get("changes",[]))

@pytest.mark.asyncio
async def test_cross_entry_race_and_zero_consumption(db):
    l,v,room=await prepare(db)
    await l.record(receipt(v,10,50,location=room),ACTOR)
    common={"appointment_id":"a","service_id":"svc"}
    commands=[movement("consumption",room,2,clinical=dict(common,key="visit:a:svc",source="appointment")),
              movement("consumption",room,2,clinical=dict(common,key="p:e",source="plan",plan_id="p"))]
    outcomes=await asyncio.gather(*(l.record(c,ACTOR) for c in commands),return_exceptions=True)
    assert sum(isinstance(o,dict) for o in outcomes)==1
    assert sum(isinstance(o,HTTPException) for o in outcomes)==1
    assert len([e for e in await l.events() if e["kind"]=="consumption"])==1
    no_material=await l.record(cmd("consumption",location_id=room,lines=[],clinical={"key":"visit:b:svc","source":"appointment","appointment_id":"b","service_id":"svc"}),ACTOR)
    assert no_material["changes"]==[]
    row=next(r for r in stock_rows(await l.events(),await l.materials()) if r["material_id"]=="m" and r["location_id"]==room)
    assert row["quantity"]=="8"
