"""Warehouse v1: separate physical ledger from the medical/financial ledger."""
from fastapi import APIRouter, Body, Depends
from models.auth import UserRole, UserInDB
from routers.auth import get_current_active_user
from database import db
from permission_policy import has_permission
from services.warehouse_ledger import WarehouseLedger, project, stock_rows, redact, fail, today, REASONS, dec
from services.consultation_archive import ACTIVE_CONSULTATION_PLAN
from decimal import Decimal
from services.module_control import require_new_warehouse, warehouse_write

warehouse_router=APIRouter(tags=["Warehouse"])

def access(user, *permissions):
    if not all(has_permission(user,k) for k in permissions):
        fail("Недостаточно прав",403)

def manager(user):
    return user.role in (UserRole.ADMIN,UserRole.SUPER_ADMIN,UserRole.ADMINISTRATOR)

def actor(user):
    return dict(id=user.id,name=user.full_name)

async def location_scope(user,events):
    if manager(user):
        return None
    if user.role!=UserRole.DOCTOR or not user.doctor_id:
        return set()
    schedules=await db.room_schedules.find({"doctor_id":user.doctor_id,"is_active":{"$ne":False}}).to_list(None)
    rooms={r["room_id"] for r in schedules}
    # An actual current appointment is an additional valid room assignment.
    visits=await db.appointments.find({"doctor_id":user.doctor_id,"appointment_date":today(),
            "status":{"$in":["arrived","in_progress","completed"]}}).to_list(None)
    rooms.update(r.get("room_id") for r in visits if r.get("room_id"))
    return {loc["id"] for loc in project(events)[2].values() if loc.get("room_id") in rooms}

def show(value,user):
    return redact(value, costs=manager(user) and has_permission(user,"finance_view"),
                  patients=has_permission(user,"patients_view"))

@warehouse_router.get("/warehouse/state")
async def state(user:UserInDB=Depends(get_current_active_user)):
    access(user,"warehouse_view")
    mode=await require_new_warehouse(db,user)
    ledger=WarehouseLedger(db)
    events, materials=await ledger.events(),await ledger.materials()
    _,_,locations,suppliers,units=project(events)
    scope=await location_scope(user,events)
    selected=[x for x in locations.values() if scope is None or x["id"] in scope]
    history=[e for e in events if e.get("changes") is not None and e.get("kind") not in {"supplier","unit","location"}
             and (scope is None or e.get("location_id") in scope or e.get("target_location_id") in scope)]
    # Doctors see only movements of assigned locations, and never another location's transfer delta.
    if scope is not None:
        history=[dict(e,clinical=e.get("clinical") if (e.get("clinical") or {}).get("doctor_id")==user.doctor_id else None, changes=[c for c in e["changes"] if c["location_id"] in scope]) for e in history]
    rooms=await db.rooms.find({"is_active":{"$ne":False}},{"_id":0,"id":1,"name":1}).to_list(None) if manager(user) else []
    return show(dict(mode=mode,locations=selected,suppliers=list(suppliers.values()) if manager(user) else [],units=units,
        materials=[dict(id=m["id"],name=m["name"],unit=m.get("unit"),category=m.get("material_type"),is_active=m.get("is_active",True))
                   for m in materials],rows=stock_rows(events,materials,scope),history=list(reversed(history)),
        legacy=[dict(id=m["id"],name=m["name"],unit=m.get("unit"),balance=m.get("balance",0))
                for m in materials if m.get("balance",0) and not any(c["material_id"]==m["id"] for e in events if e["kind"]=="opening" for c in e.get("counts",[]))] if manager(user) else [],
        rooms=rooms,reasons=REASONS,can_manage=manager(user),can_cost=manager(user) and has_permission(user,"finance_view")),user)

ALLOWED={"operation_id","kind","location_id","target_location_id","supplier_id","date","lines","reason","employee","comment","original_id","name","room_id","contact"}
LINE_FIELDS={"material_id","quantity","purchase_unit","pack_size","purchase_price","batch","expiry","expected_quantity","lot_id"}

def validate_command(command):
    if set(command)-ALLOWED:
        fail("Недопустимые поля операции")
    for field in ALLOWED-{"lines","original_id"}:
        if field in command and command[field] is not None and not isinstance(command[field],str):
            fail("Некорректное поле "+field)
    if "original_id" in command and (not isinstance(command["original_id"],int) or isinstance(command["original_id"],bool)):
        fail("Некорректная исходная операция")
    if "lines" in command:
        if not isinstance(command["lines"],list) or any(not isinstance(line,dict) or set(line)-LINE_FIELDS for line in command["lines"]):
            fail("Некорректные строки операции")
        for line in command["lines"]:
            for field in {"material_id","purchase_unit","batch","expiry","lot_id"}:
                if field in line and line[field] is not None and not isinstance(line[field],str):
                    fail("Некорректное поле материала "+field)

@warehouse_router.post("/warehouse/commands")
async def record(command:dict=Body(...), user:UserInDB=Depends(get_current_active_user)):
    access(user,"warehouse_view","warehouse_edit")
    validate_command(command)
    kind=command.get("kind")
    if kind=="consumption":
        fail("Подтвердите расход из HMS")
    if not manager(user) and kind!="writeoff":
        fail("Операция доступна сотруднику склада",403)
    if kind=="reverse":
        access(user,"warehouse_delete")
    if kind in {"unit","location","supplier"} and kind!="supplier":
        access(user,"system_settings")
    if kind=="location" and command.get("room_id"):
        if not await db.rooms.find_one({"id":command["room_id"],"is_active":{"$ne":False}}):
            fail("Кабинет не найден")
    allowed={"active"}
    if user.role==UserRole.SUPER_ADMIN and kind in {"location","supplier","unit","opening"}:
        allowed.add("preparation")
    async with warehouse_write(db,allowed):
        ledger=WarehouseLedger(db)
        scope=await location_scope(user,await ledger.events())
        return show(await ledger.record(dict(command),actor(user),scope),user)


COMPLETION_KINDS={"service_completion","component_completion","session_completion"}

async def clinical_options(plan_id,user):
    access(user,"warehouse_view","warehouse_edit","patients_view","patients_edit")
    await require_new_warehouse(db,user,clinical=True)
    if not(manager(user) or user.role==UserRole.DOCTOR):
        fail("Нет доступа к расходу на пациента",403)
    plan=await db.treatment_plans.find_one({"id":plan_id,**ACTIVE_CONSULTATION_PLAN})
    if not plan:
        fail("План не найден или в архиве",404)
    ledger=WarehouseLedger(db)
    events=await ledger.events()
    _,_,locations,_,_=project(events)
    room_map={v["room_id"]:v for v in locations.values() if v.get("room_id")}
    reversed_ids={e.get("original_id") for e in events if e["kind"]=="reverse"}
    recorded={e.get("clinical",{}).get("key") for e in events if e["kind"]=="consumption" and e["_id"] not in reversed_ids}
    rows=stock_rows(events,await ledger.materials())
    patient=await db.patients.find_one({"id":plan["patient_id"]},{"full_name":1,"first_name":1,"last_name":1}) or {}
    patient_name=patient.get("full_name") or " ".join(filter(None,[patient.get("last_name"),patient.get("first_name")])) or plan["patient_id"]
    options=[]
    for event in plan.get("accounting_events",[]):
        if event.get("kind") not in COMPLETION_KINDS or not event.get("event_id") or not event.get("doctor_id"):
            continue
        if user.role==UserRole.DOCTOR and event["doctor_id"]!=user.doctor_id:
            continue
        key=plan_id+":"+event["event_id"]
        if key in recorded:
            continue
        catalog=await db.service_prices.find_one({"id":event.get("service_id")})
        if not catalog or catalog.get("service_type")=="complex" or not catalog.get("materials"):
            continue
        norms=[]
        for item in catalog["materials"]:
            mid=item.get("material_id")
            if not mid or any(n["material_id"]==mid for n in norms):
                fail("Некорректный норматив расхода в прайсе",409)
            qty=dec(item.get("quantity"),zero=True)
            norms.append(dict(material_id=mid,name=item.get("material_name"),unit=item.get("unit"),quantity=str(qty)))
        candidates=await db.appointments.find({"patient_id":plan["patient_id"],"doctor_id":event["doctor_id"],
                     "appointment_date":{"$lte":today()},"status":{"$in":["arrived","in_progress","completed"]}},
                     {"_id":0,"id":1,"appointment_date":1,"appointment_time":1,"room_id":1,"service_id":1}).to_list(None)
        visits=[]
        for visit in candidates:
            room=room_map.get(visit.get("room_id"))
            if not room or (visit.get("service_id") and visit["service_id"]!=event["service_id"]):
                continue
            visits.append(dict(id=visit["id"],date=visit["appointment_date"],time=visit.get("appointment_time"),
                         location_id=room["id"],location_name=room["name"],
                         linked=visit["id"] in plan.get("appointment_ids",[]),
                         available={r["material_id"]:r["available"] for r in rows if r["location_id"]==room["id"]}))
        visits.sort(key=lambda v:(v["linked"],v["date"],v.get("time") or ""),reverse=True)
        doctor_doc=await db.doctors.find_one({"id":event["doctor_id"]},{"full_name":1,"name":1}) or {}
        doctor_name=doctor_doc.get("full_name") or doctor_doc.get("name") or event["doctor_id"]
        options.append(dict(event_id=event["event_id"],key=key,service_id=event["service_id"],doctor_name=doctor_name,patient_name=patient_name,
               service_name=catalog["service_name"],doctor_id=event["doctor_id"],patient_id=plan["patient_id"],
               occurred_at=event.get("occurred_at"),occurrence_id=event.get("occurrence_id"),component_id=event.get("component_id"),service_row_id=event.get("service_row_id"),
               norms=norms,visits=visits))
    return options

@warehouse_router.get("/warehouse/clinical/{plan_id}")
async def proposal(plan_id:str,user:UserInDB=Depends(get_current_active_user)):
    return await clinical_options(plan_id,user)

@warehouse_router.post("/warehouse/clinical/{plan_id}/consume")
async def consume(plan_id:str,command:dict=Body(...),user:UserInDB=Depends(get_current_active_user)):
    if set(command)-{"operation_id","event_id","appointment_id","lines","comment"}:
        fail("Недопустимые поля расхода")
    ledger=WarehouseLedger(db)
    access(user,"warehouse_view","warehouse_edit","patients_view","patients_edit")
    async with warehouse_write(db,{"active"}):
        # Retry of the same confirmed clinical command is idempotent even after the proposal disappears.
        prior=next((e for e in await ledger.events() if e.get("operation_id")==command.get("operation_id")),None)
        raw_lines=command.get("lines")
        if not isinstance(raw_lines,list) or not raw_lines or any(not isinstance(l,dict) or set(l)!={"material_id","quantity"} or not isinstance(l["material_id"],str) for l in raw_lines):
            fail("Укажите фактический расход каждого материала")
        if prior and prior["kind"]=="consumption":
            c=prior["clinical"]
            if prior["actor_id"]!=user.id or c["plan_id"]!=plan_id or c["event_id"]!=command.get("event_id") or c["appointment_id"]!=command.get("appointment_id"):
                fail("Повторный идентификатор расхода",409)
            return show(await ledger.record(dict(kind="consumption",operation_id=command["operation_id"],location_id=prior["location_id"],
                  lines=raw_lines,comment=command.get("comment"),clinical=c),actor(user),{prior["location_id"]}),user)
        option=next((o for o in await clinical_options(plan_id,user) if o["event_id"]==command.get("event_id")),None)
        if not option:
            fail("Расход уже подтверждён или процедура недоступна",409)
        visit=next((v for v in option["visits"] if v["id"]==command.get("appointment_id")),None)
        if not visit:
            fail("Выберите фактический приём с настроенным складом кабинета",409)
        if len(raw_lines)!=len(option["norms"]) or {l["material_id"] for l in raw_lines}!={n["material_id"] for n in option["norms"]}:
            fail("Список материалов изменился. Обновите норматив.")
        context={k:option[k] for k in ("key","event_id","patient_id","patient_name","doctor_id","service_id","service_name","doctor_name","occurrence_id","component_id","service_row_id")}
        context.update(plan_id=plan_id,appointment_id=visit["id"])
        return show(await ledger.record(dict(kind="consumption",operation_id=command.get("operation_id"),
            location_id=visit["location_id"],lines=raw_lines,comment=command.get("comment"),clinical=context),
            actor(user),{visit["location_id"]}),user)
