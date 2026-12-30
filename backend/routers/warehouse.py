"""Warehouse v1: separate physical ledger from the medical/financial ledger."""
from fastapi import APIRouter, Body, Depends, Query
from models.auth import UserRole, UserInDB
from routers.auth import get_current_active_user
from database import db
from permission_policy import has_permission
from services.warehouse_ledger import WarehouseLedger, project, stock_rows, redact, fail, today, REASONS, dec, history_with_balances, active_consumptions
from services.consultation_archive import ACTIVE_CONSULTATION_PLAN
from decimal import Decimal
from datetime import date
from services.module_control import require_new_warehouse, warehouse_write, can_prepare_warehouse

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
    history=[e for e in history_with_balances(events) if e.get("changes") is not None and e.get("kind") not in {"supplier","unit","location"}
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
        rooms=rooms,reasons=REASONS,can_manage=manager(user),can_patient_details=has_permission(user,"patients_view"),can_cost=manager(user) and has_permission(user,"finance_view")),user)

@warehouse_router.get("/warehouse/reference")
async def reference(user: UserInDB = Depends(get_current_active_user)):
    access(user, "warehouse_view")
    mode = await require_new_warehouse(db, user)
    ledger = WarehouseLedger(db)
    events = await ledger.events()
    _, _, locations, suppliers, units = project(events)
    scope = await location_scope(user, events)
    rooms = await db.rooms.find({"is_active":{"$ne":False}},{"_id":0,"id":1,"name":1}).to_list(None) if manager(user) else []
    return show({"mode":mode, "locations":[x for x in locations.values() if scope is None or x["id"] in scope],
                 "suppliers":list(suppliers.values()) if manager(user) else [], "units":units, "rooms":rooms, "reasons":REASONS}, user)


@warehouse_router.get("/warehouse/positions")
async def positions(location_id: str | None = None, material_id: str | None = None,
                    offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                    user: UserInDB = Depends(get_current_active_user)):
    access(user, "warehouse_view")
    mode = await require_new_warehouse(db, user)
    ledger = WarehouseLedger(db)
    events, materials = await ledger.events(), await ledger.materials()
    scope = await location_scope(user, events)
    rows = [r for r in stock_rows(events, materials, scope)
            if (location_id is None or r["location_id"] == location_id)
            and (material_id is None or r["material_id"] == material_id)]
    return show({"mode": mode, "total": len(rows), "offset": offset,
                 "rows": rows[offset:offset+limit]}, user)


@warehouse_router.get("/warehouse/journal")
async def journal(kind: str | None = None, location_id: str | None = None,
                  material_id: str | None = None, supplier_id: str | None = None,
                  date_from: date | None = None, date_to: date | None = None,
                  before_id: int | None = Query(None, ge=1), limit: int = Query(25, ge=1, le=100),
                  user: UserInDB = Depends(get_current_active_user)):
    access(user, "warehouse_view")
    await require_new_warehouse(db, user)
    if date_from and date_to and date_from > date_to:
        fail("Invalid date range")
    ledger = WarehouseLedger(db)
    events = await ledger.events()
    scope = await location_scope(user, events)
    rows = []
    for e in reversed(history_with_balances(events)):
        if e.get("kind") in {"supplier", "unit", "location"} or (kind and e["kind"] != kind):
            continue
        if (date_from and e["date"] < date_from.isoformat()) or (date_to and e["date"] > date_to.isoformat()):
            continue
        if supplier_id and e.get("supplier_id") != supplier_id:
            continue
        if material_id and not any(c.get("material_id") == material_id for c in [*e.get("changes",[]),*e.get("counts",[])]):
            continue
        locations = {e.get("location_id"), e.get("target_location_id")}
        if ((before_id is not None and e["_id"] >= before_id) or
            (location_id and location_id not in locations) or (scope is not None and not locations & scope)):
            continue
        if scope is not None:
            e = dict(e, clinical=e.get("clinical") if (e.get("clinical") or {}).get("doctor_id")==user.doctor_id else None,
                     changes=[c for c in e["changes"] if c["location_id"] in scope])
        rows.append(e)
        if len(rows) > limit:
            break
    return show({"events": rows[:limit], "next_before_id": rows[limit-1]["_id"] if len(rows) > limit else None}, user)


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
    if can_prepare_warehouse(user) and kind in {"location","supplier","unit","opening"}:
        allowed.add("preparation")
    async with warehouse_write(db,allowed):
        ledger=WarehouseLedger(db)
        scope=await location_scope(user,await ledger.events())
        return show(await ledger.record(dict(command),actor(user),scope),user)


COMPLETION_KINDS={"service_completion","component_completion","session_completion"}

def norm_rows(catalog):
    norms=[]
    for item in (catalog or {}).get("materials") or []:
        mid=item.get("material_id")
        if not mid or any(n["material_id"]==mid for n in norms):
            fail("Некорректный норматив расхода в прайсе",409)
        qty=dec(item.get("quantity"),zero=True)
        norms.append(dict(material_id=mid,name=item.get("material_name"),unit=item.get("unit"),quantity=str(qty)))
    return norms

def material_choices(materials):
    return [dict(material_id=m["id"],name=m["name"],unit=m["unit"]) for m in materials
            if m.get("is_active",True) and m.get("unit")]

async def actual_service_ids(visit):
    """A booking can name a regular service or a package; never infer it from a free-text reason."""
    sid=visit.get("service_id")
    if not sid:
        return None
    catalog=await db.service_prices.find_one({"id":sid})
    if catalog and catalog.get("service_type")=="complex":
        return {c["service_id"] for c in (catalog.get("components") or []) if c.get("service_id")}
    return {sid}

def visit_view(visit,room,rows,linked=False):
    return dict(id=visit["id"],date=visit["appointment_date"],time=visit.get("appointment_time"),
                location_id=room["id"],location_name=room["name"],linked=linked,
                available={r["material_id"]:r["available"] for r in rows if r["location_id"]==room["id"]})

async def identity_names(patient_id,doctor_id):
    patient=await db.patients.find_one({"id":patient_id},{"full_name":1,"first_name":1,"last_name":1}) or {}
    doctor=await db.doctors.find_one({"id":doctor_id},{"full_name":1,"name":1}) or {}
    return (patient.get("full_name") or " ".join(filter(None,[patient.get("last_name"),patient.get("first_name")])) or patient_id,
            doctor.get("full_name") or doctor.get("name") or doctor_id)

def valid_actual_lines(raw_lines,norms,materials):
    if not isinstance(raw_lines,list) or len(raw_lines)>200 or any(not isinstance(l,dict) or set(l)!={"material_id","quantity"} or not isinstance(l["material_id"],str) for l in raw_lines):
        fail("Укажите фактический расход материалов")
    ids=[l["material_id"] for l in raw_lines]
    if len(ids)!=len(set(ids)):
        fail("Материал повторяется")
    required={n["material_id"] for n in norms}
    available={m["material_id"] for m in materials}
    if not required.issubset(set(ids)):
        fail("Укажите фактическое количество для всех материалов норматива, включая ноль")
    for line in raw_lines:
        q=dec(line["quantity"],zero=True)
        if line["material_id"] not in available and not(line["material_id"] in required and q==0):
            fail("Материал недоступен или архивирован")
    return raw_lines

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
    prior=active_consumptions(events)
    recorded={e.get("key") for e in prior}
    materials=await ledger.materials()
    choices=material_choices(materials)
    rows=stock_rows(events,materials)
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
        if not catalog or catalog.get("service_type")=="complex":
            continue
        norms=norm_rows(catalog)
        candidates=await db.appointments.find({"patient_id":plan["patient_id"],"doctor_id":event["doctor_id"],
                     "appointment_date":{"$lte":today()},"status":{"$in":["arrived","in_progress","completed"]}},
                     {"_id":0,"id":1,"appointment_date":1,"appointment_time":1,"room_id":1,"service_id":1}).to_list(None)
        visits=[]
        already=[]
        for visit in candidates:
            room=room_map.get(visit.get("room_id"))
            allowed=await actual_service_ids(visit)
            if not room or (allowed is not None and event["service_id"] not in allowed):
                continue
            if any(e.get("appointment_id")==visit["id"] and e.get("service_id")==event["service_id"] and e.get("source")=="appointment" for e in prior):
                already.append(visit["id"])
                continue
            visits.append(visit_view(visit,room,rows,visit["id"] in (plan.get("appointment_ids") or [])))
        visits.sort(key=lambda v:(v["linked"],v["date"],v.get("time") or ""),reverse=True)
        patient_name,doctor_name=await identity_names(plan["patient_id"],event["doctor_id"])
        options.append(dict(source="plan",plan_id=plan_id,event_id=event["event_id"],key=key,service_id=event["service_id"],doctor_name=doctor_name,patient_name=patient_name,
               service_name=catalog["service_name"],doctor_id=event["doctor_id"],patient_id=plan["patient_id"],
               occurred_at=event.get("occurred_at"),completion_source=event.get("completion_source"),
               occurrence_id=event.get("occurrence_id"),component_id=event.get("component_id"),service_row_id=event.get("service_row_id"),
               norms=norms,visits=visits,materials=choices,already_recorded_visits=already))
    return options

@warehouse_router.get("/warehouse/clinical/{plan_id}")
async def proposal(plan_id:str,user:UserInDB=Depends(get_current_active_user)):
    return await clinical_options(plan_id,user)

@warehouse_router.post("/warehouse/clinical/{plan_id}/consume")
async def consume(plan_id:str,command:dict=Body(...),user:UserInDB=Depends(get_current_active_user)):
    if set(command)-{"operation_id","event_id","appointment_id","lines","comment","performed"}:
        fail("Недопустимые поля расхода")
    ledger=WarehouseLedger(db)
    access(user,"warehouse_view","warehouse_edit","patients_view","patients_edit")
    async with warehouse_write(db,{"active"}):
        prior=next((e for e in await ledger.events() if e.get("operation_id")==command.get("operation_id")),None)
        raw_lines=command.get("lines")
        if prior and prior["kind"]=="consumption":
            c=prior["clinical"]
            if prior["actor_id"]!=user.id or c.get("plan_id")!=plan_id or c.get("event_id")!=command.get("event_id") or c.get("appointment_id")!=command.get("appointment_id"):
                fail("Повторный идентификатор расхода",409)
            return show(await ledger.record(dict(kind="consumption",operation_id=command["operation_id"],location_id=prior["location_id"],
                  lines=raw_lines,comment=command.get("comment"),clinical=c),actor(user),{prior["location_id"]}),user)
        option=next((o for o in await clinical_options(plan_id,user) if o["event_id"]==command.get("event_id")),None)
        if not option:
            fail("Расход уже подтверждён или процедура недоступна",409)
        if option.get("completion_source")=="full_payment" and command.get("performed") is not True:
            fail("Оплата не подтверждает оказание. Подтвердите фактическую процедуру.",409)
        if command.get("performed") is False or (not raw_lines and command.get("performed") is not True):
            fail("Подтвердите фактическое оказание",409)
        visit=next((v for v in option["visits"] if v["id"]==command.get("appointment_id")),None)
        if not visit:
            fail("Выберите фактический приём с настроенным складом кабинета. Расход уже мог быть учтён из календаря.",409)
        valid_actual_lines(raw_lines,option["norms"],option["materials"])
        context={k:option[k] for k in ("key","event_id","patient_id","patient_name","doctor_id","doctor_name","service_id","service_name","occurrence_id","component_id","service_row_id")}
        context.update(source="plan",plan_id=plan_id,appointment_id=visit["id"],appointment_date=visit["date"],appointment_time=visit.get("time"))
        return show(await ledger.record(dict(kind="consumption",operation_id=command.get("operation_id"),
            location_id=visit["location_id"],lines=raw_lines,comment=command.get("comment"),clinical=context),
            actor(user),{visit["location_id"]}),user)

async def eligible_appointment(appointment_id,user):
    access(user,"warehouse_view","warehouse_edit","patients_view","patients_edit","calendar_view")
    await require_new_warehouse(db,user,clinical=True)
    if not(manager(user) or user.role==UserRole.DOCTOR):
        fail("Нет доступа к расходу на пациента",403)
    visit=await db.appointments.find_one({"id":appointment_id})
    if not visit or (user.role==UserRole.DOCTOR and visit.get("doctor_id")!=user.doctor_id):
        fail("Приём недоступен",404)
    if visit.get("status")!="completed" or not visit.get("patient_id") or not visit.get("doctor_id") or visit.get("appointment_date","9999-12-31")>today():
        fail("Сначала завершите фактический приём",409)
    return visit

async def appointment_options(appointment_id,user):
    visit=await eligible_appointment(appointment_id,user)
    ledger=WarehouseLedger(db)
    events=await ledger.events()
    _,_,locations,_,_=project(events)
    room=next((l for l in locations.values() if l.get("room_id") and l["room_id"]==visit.get("room_id")),None)
    if not room:
        return dict(options=[],standalone=None,blocked="Для кабинета приёма не настроен склад")
    materials=await ledger.materials()
    choices=material_choices(materials)
    rows=stock_rows(events,materials)
    prior=active_consumptions(events)
    consumed_ids={e.get("service_id") for e in prior if e.get("appointment_id")==appointment_id}
    options=[]
    # Only explicitly linked plans, not every historical plan for the same patient.
    linked=await db.treatment_plans.find({"patient_id":visit["patient_id"],"appointment_ids":appointment_id,**ACTIVE_CONSULTATION_PLAN},{"id":1}).to_list(None)
    for plan in linked:
        for option in await clinical_options(plan["id"],user):
            visits=[v for v in option["visits"] if v["id"]==appointment_id]
            if visits:
                options.append(dict(option,visits=visits))
    planned_ids={o["service_id"] for o in options}
    allowed=await actual_service_ids(visit)
    catalog_query={"service_type":{"$ne":"complex"},"is_active":{"$ne":False}}
    if allowed is not None:
        catalog_query["id"]={"$in":list(allowed)}
    services=[]
    for c in await db.service_prices.find(catalog_query,{"_id":0,"id":1,"service_name":1,"materials":1}).sort("service_name",1).to_list(None):
        if c["id"] not in consumed_ids and c["id"] not in planned_ids:
            services.append(dict(service_id=c["id"],service_name=c["service_name"],norms=norm_rows(c)))
    patient_name,doctor_name=await identity_names(visit["patient_id"],visit["doctor_id"])
    standalone=dict(visit=visit_view(visit,room,rows),materials=choices,services=services,patient_name=patient_name,doctor_name=doctor_name,
                    appointment_id=appointment_id)
    return dict(options=options,standalone=standalone,blocked=None)

@warehouse_router.get("/warehouse/clinical/appointments/{appointment_id}")
async def appointment_proposal(appointment_id:str,user:UserInDB=Depends(get_current_active_user)):
    return await appointment_options(appointment_id,user)

@warehouse_router.post("/warehouse/clinical/appointments/{appointment_id}/consume")
async def consume_appointment(appointment_id:str,command:dict=Body(...),user:UserInDB=Depends(get_current_active_user)):
    if set(command)-{"operation_id","service_id","lines","comment","performed"} or not isinstance(command.get("service_id"),str):
        fail("Укажите фактически оказанную услугу")
    if command.get("performed") is not True:
        fail("Подтвердите фактическое оказание")
    access(user,"warehouse_view","warehouse_edit","patients_view","patients_edit","calendar_view")
    ledger=WarehouseLedger(db)
    async with warehouse_write(db,{"active"}):
        visit=await eligible_appointment(appointment_id,user)
        prior=next((e for e in await ledger.events() if e.get("operation_id")==command.get("operation_id")),None)
        raw_lines=command.get("lines")
        if prior and prior["kind"]=="consumption":
            c=prior["clinical"]
            if prior["actor_id"]!=user.id or c.get("source")!="appointment" or c.get("appointment_id")!=appointment_id or c.get("service_id")!=command["service_id"]:
                fail("Повторный идентификатор расхода",409)
            return show(await ledger.record(dict(kind="consumption",operation_id=command["operation_id"],location_id=prior["location_id"],
                   lines=raw_lines,comment=command.get("comment"),clinical=c),actor(user),{prior["location_id"]}),user)
        proposal=await appointment_options(appointment_id,user)
        standalone=proposal.get("standalone")
        service=next((c for c in (standalone or {}).get("services",[]) if c["service_id"]==command["service_id"]),None)
        if not service:
            fail("Услуга недоступна или расход уже учтён из плана лечения/календаря",409)
        valid_actual_lines(raw_lines,service["norms"],standalone["materials"])
        loc=standalone["visit"]["location_id"]
        context=dict(source="appointment",key="appointment:"+appointment_id+":"+service["service_id"],
             appointment_id=appointment_id,appointment_date=visit["appointment_date"],appointment_time=visit.get("appointment_time"),
             patient_id=visit["patient_id"],patient_name=standalone["patient_name"],doctor_id=visit["doctor_id"],
             doctor_name=standalone["doctor_name"],service_id=service["service_id"],service_name=service["service_name"])
        return show(await ledger.record(dict(kind="consumption",operation_id=command.get("operation_id"),location_id=loc,
                lines=raw_lines,comment=command.get("comment"),clinical=context),actor(user),{loc}),user)
