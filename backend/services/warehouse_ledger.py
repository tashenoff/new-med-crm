"""Append-only inventory journal. A numbered immutable Mongo document is one atomic command.
No replica set is required: concurrent writers race on the unique _id, reload and retry.
All quantities/costs are decimal strings; stock and reports are projections of journal entries.
"""
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import json
from uuid import uuid4
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

ZERO = Decimal(0)
DEFAULT_UNITS = ["шт.", "мл", "г", "мг", "кг", "л", "упаковка", "флакон", "коробка", "ампула", "саше", "таблетка"]
REASONS = ["Использовано на пациента", "Испорчено", "Истёк срок годности", "Повреждено", "Внутренние нужды", "Потеря", "Другое"]
LOCATIONS = [{"id": "main", "name": "Основной склад", "room_id": None}]
COST_KEYS = {"unit_cost", "value", "cost", "purchase_price", "total_cost"}

def fail(message, status=422):
    raise HTTPException(status, message)

def dec(value, *, zero=False):
    try:
        d = Decimal(str(value))
        if not d.is_finite() or d < 0 or (not zero and d == 0) or d > 10**12 or d.as_tuple().exponent < -9:
            raise ValueError()
        return d
    except (InvalidOperation, ValueError, TypeError):
        fail("Введите допустимое количество или цену (до 9 знаков после запятой)")

def s(d):
    return format(d, "f")

def today():
    return (datetime.now(timezone.utc) + timedelta(hours=5)).date().isoformat()

def valid_day(value, optional=False):
    if optional and not value:
        return None
    try:
        d = date.fromisoformat(value)
        if d.isoformat() != value:
            raise ValueError()
        return value
    except (TypeError, ValueError):
        fail("Некорректная дата")

def clean_text(value, name, optional=False):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 300:
        if optional and not value:
            return ""
        fail("Укажите " + name)
    return value.strip()

def project(events):
    lots, balances, locations, suppliers, units = {}, defaultdict(lambda: ZERO), {x["id"]: dict(x) for x in LOCATIONS}, {}, list(DEFAULT_UNITS)
    for event in events:
        cfg = event.get("config")
        if cfg:
            kind, item = cfg["kind"], cfg["item"]
            if kind == "location":
                locations[item["id"]] = item
            elif kind == "supplier":
                suppliers[item["id"]] = item
            elif kind == "unit" and item not in units:
                units.append(item)
        for lot in event.get("lots", []):
            lots[lot["id"]] = lot
        for change in event.get("changes", []):
            balances[(change["location_id"], change["lot_id"])] += Decimal(change["quantity"])
    return lots, balances, locations, suppliers, units

def history_with_balances(events):
    quantities=defaultdict(lambda: ZERO)
    lot_quantities=defaultdict(lambda: ZERO)
    result=[]
    for event in events:
        changes=event.get("changes",[])
        for c in changes:
            q=Decimal(c["quantity"])
            quantities[(c["location_id"],c["material_id"])]+=q
            lot_quantities[(c["location_id"],c["lot_id"])]+=q
        result.append(dict(event,changes=[dict(c,balance_after=s(quantities[(c["location_id"],c["material_id"])]),
                          lot_balance_after=s(lot_quantities[(c["location_id"],c["lot_id"])])) for c in changes]))
    return result

def active_consumptions(events):
    reversed_ids={e.get("original_id") for e in events if e.get("kind")=="reverse"}
    return [e["clinical"] for e in events if e.get("kind")=="consumption" and e.get("clinical") and e["_id"] not in reversed_ids]

def consumption_overlap(events,context):
    for existing in active_consumptions(events):
        if existing.get("key")==context["key"]:
            return True
        if existing.get("appointment_id")==context.get("appointment_id") and existing.get("service_id")==context.get("service_id"):
            if existing.get("source")=="appointment" or context.get("source")=="appointment":
                return True
    return False

def stock_rows(events, materials, allowed_locations=None, *, include_cost=True):
    lots, balances, locations, _, _ = project(events)
    rows = []
    for loc in locations.values():
        if allowed_locations is not None and loc["id"] not in allowed_locations:
            continue
        for m in materials:
            parts = [(lots[lot_id], q) for (location_id, lot_id), q in balances.items()
                     if location_id == loc["id"] and q > 0 and lots[lot_id]["material_id"] == m["id"]]
            minimum = next((Decimal(str(x["min_stock"])) for x in m.get("warehouses", [])
                            if x["warehouse_name"] == loc["id"] or x["warehouse_name"] == loc["name"]), ZERO)
            total = sum((q for _, q in parts), ZERO)
            available = sum((q for lot, q in parts if not lot.get("expiry") or lot["expiry"] >= today()), ZERO)
            if not m.get("is_active", True) and not total:
                continue
            row = dict(material_id=m["id"], name=m["name"], category=m.get("material_type"),
                       unit=m.get("unit"), location_id=loc["id"], location_name=loc["name"],
                       quantity=s(total), available=s(available), minimum=s(minimum), shortage=s(max(ZERO,minimum-available)),
                       status="none" if available == 0 else "low" if available < minimum else "ok",
                       lots=[dict(lot, quantity=s(q),
                                  expired=bool(lot.get("expiry") and lot["expiry"] < today()),
                                  expiring=bool(lot.get("expiry") and today() <= lot["expiry"] <= (date.fromisoformat(today())+timedelta(days=30)).isoformat()))
                             for lot,q in parts])
            if include_cost:
                row["value"] = s(sum((q * Decimal(lot["unit_cost"]) for lot,q in parts),ZERO))
                for entry, (lot, q) in zip(row["lots"], parts):
                    entry["value"] = s(q * Decimal(lot["unit_cost"]))
            else:
                for entry in row["lots"]:
                    entry.pop("unit_cost", None)
            rows.append(row)
    return rows

def build_event(events, materials, command, actor, scope=None):
    lots, balances, locations, suppliers, units = project(events)
    materials = {m["id"]: m for m in materials}
    kind = command["kind"]
    location = command.get("location_id")
    target = command.get("target_location_id")
    result = dict(kind=kind, actor_id=actor["id"], actor_name=actor["name"],
                  recorded_at=datetime.now(timezone.utc).isoformat(), date=today(),
                  comment=clean_text(command.get("comment"), "комментарий", True), changes=[], lots=[])
    if kind in {"location","supplier","unit"}:
        name = clean_text(command.get("name"), "название")
        if kind == "unit":
            if any(name.casefold() == item.casefold() for item in units):
                fail("Такая единица уже существует",409)
            item = name
        else:
            store = locations if kind == "location" else suppliers
            if any(item["name"].casefold() == name.casefold() for item in store.values()):
                fail("Такое название уже существует",409)
            item = dict(id=str(uuid4()), name=name)
            if kind == "location":
                room = command.get("room_id")
                if room and any(x.get("room_id")==room for x in locations.values()):
                    fail("Для кабинета уже создан склад",409)
                item["room_id"] = room
            else:
                item["contact"] = clean_text(command.get("contact"), "контакт", True)
        result["config"] = dict(kind=kind,item=item)
        return result
    if location not in locations or (scope is not None and location not in scope):
        fail("Склад недоступен",403)
    result["location_id"] = location
    if kind == "transfer":
        if target not in locations or target == location or (scope is not None and target not in scope):
            fail("Выберите другой доступный склад")
        result["target_location_id"] = target

    def material(mid, active=True):
        m = materials.get(mid)
        if not m or (active and not m.get("is_active",True)) or not m.get("unit"):
            fail("Материал не найден, архивирован или не имеет единицы учёта")
        return m

    def change(lot, loc, qty):
        balances[(loc,lot["id"])] += qty
        result["changes"].append(dict(lot_id=lot["id"], material_id=lot["material_id"], material_name=lot["material_name"],
                                    unit=lot["unit"], location_id=loc, quantity=s(qty), unit_cost=lot["unit_cost"],
                                    cost=s(qty*Decimal(lot["unit_cost"]))))

    def receive(m, line, qty, cost, purchase_unit=None, pack=None):
        lot=dict(id=str(uuid4()), material_id=m["id"], material_name=m["name"], unit=m["unit"],
                 received_date=result["date"], batch=clean_text(line.get("batch"), "номер партии", True),
                 expiry=valid_day(line.get("expiry"), True), supplier_id=result.get("supplier_id"),
                 unit_cost=s(cost), initial_quantity=s(qty), purchase_unit=purchase_unit,
                 pack_size=s(pack) if pack is not None else None,
                 purchase_price=str(line.get("purchase_price", "")))
        result["lots"].append(lot)
        change(lot,location,qty)

    def deduct(m, qty, *, use=False, lot_id=None, move=False):
        candidates = [(lot,balances[(location,lid)]) for lid,lot in lots.items()
                      if lot["material_id"]==m["id"] and balances[(location,lid)]>0
                      and (not lot_id or lid==lot_id)
                      and (not use or not lot.get("expiry") or lot["expiry"]>=today())]
        # FEFO when a shelf life exists, otherwise FIFO by arrival sequence.
        candidates.sort(key=lambda pair:(pair[0].get("expiry") or "9999-12-31",pair[0]["received_date"]))
        available = sum((q for _,q in candidates), ZERO)
        if available < qty:
            fail(f'Недостаточно материала «{m["name"]}». Доступно: {s(available)} {m["unit"]}',409)
        for lot, before in candidates:
            take=min(qty,before)
            if take<=0:
                break
            change(lot,location,-take)
            if move:
                change(lot,target,take)
            qty-=take

    if kind == "reverse":
        original = next((e for e in events if e["_id"]==command.get("original_id")),None)
        if not original or original["kind"] not in {"writeoff","consumption"} or original.get("location_id")!=location:
            fail("Нельзя отменить эту операцию")
        if any(e.get("original_id")==original["_id"] for e in events):
            fail("Операция уже отменена",409)
        if not result["comment"]:
            fail("Укажите причину отмены")
        result["original_id"]=original["_id"]
        result["clinical"]=original.get("clinical")
        for row in original["changes"]:
            change(lots[row["lot_id"]], location, -Decimal(row["quantity"]))
        return result

    lines=command.get("lines") or []
    if (not lines and kind!="consumption") or len(lines)>200:
        fail("Добавьте от 1 до 200 материалов")
    if kind=="receipt":
        result["date"]=valid_day(command.get("date") or today())
        if result["date"]>today():
            fail("Дата поступления не может быть в будущем")
        supplier=command.get("supplier_id")
        if supplier not in suppliers:
            fail("Выберите поставщика")
        result["supplier_id"]=supplier
    if kind=="writeoff":
        reason=command.get("reason")
        if reason not in REASONS or reason==REASONS[0]:
            fail("Для расхода на пациента используйте подтверждение в HMS. Выберите причину списания.")
        result["reason"]=reason
        result["employee"]=clean_text(command.get("employee"),"сотрудника",True)
    if kind=="consumption":
        context=command.get("clinical")
        if not context:
            fail("Нет подтверждённой услуги")
        if consumption_overlap(events,context):
            fail("Расход этой услуги уже учтён в плане или приёме",409)
        result["clinical"]=context
        result["reason"]=REASONS[0]
    if kind not in {"receipt","opening","writeoff","transfer","inventory","consumption"}:
        fail("Неизвестная операция")
    if kind=="opening" and not result["comment"]:
        fail("Укажите основание начального остатка")
    seen=set()
    for line in lines:
        if kind=="consumption" and dec(line.get("quantity"),zero=True)==0:
            if line.get("material_id") in seen:
                fail("Материал повторяется")
            seen.add(line.get("material_id"))
            continue
        m=material(line.get("material_id"), active=kind in {"receipt","opening","consumption"})
        mid=m["id"]
        if mid in seen and kind not in {"receipt","opening"}:
            fail("Материал повторяется")
        seen.add(mid)
        verified_opening=any(e["kind"]=="opening" and any(c["material_id"]==mid for c in e.get("counts",[])) for e in events)
        if kind!="opening" and m.get("balance",0) and not verified_opening:
            fail(f'Сначала сверить и ввести начальный остаток «{m["name"]}». Не переносите старые цифры автоматически.',409)
        if kind in {"receipt","opening"}:
            qty=dec(line.get("quantity"),zero=kind=="opening")
            pack=dec(line.get("pack_size",1))
            price=dec(line.get("purchase_price") if qty else 0,zero=True)
            if kind=="opening" and (any(e.get("location_id")==location and (any(c["material_id"]==mid for c in e.get("changes",[])) or (e["kind"]=="opening" and any(c["material_id"]==mid for c in e.get("counts",[])))) for e in events) or sum((q for (loc,lid),q in balances.items() if loc==location and lots[lid]["material_id"]==mid),ZERO)>0):
                fail("Начальный остаток уже введён, используйте инвентаризацию",409)
            purchase_unit=clean_text(line.get("purchase_unit") or m["unit"],"единицу закупки")
            if purchase_unit==m["unit"] and pack!=1:
                fail("При совпадении единицы закупки и учёта количество в упаковке должно быть 1")
            if qty*pack>10**12:
                fail("Количество превышает допустимый предел")
            if kind=="opening":
                result.setdefault("counts",[]).append(dict(material_id=mid,expected="0",actual=s(qty*pack),difference=s(qty*pack)))
            if qty:
                with localcontext() as ctx:
                    ctx.prec=38
                    receive(m,line,qty*pack,price/pack,purchase_unit,pack)
        elif kind=="inventory":
            actual=dec(line.get("quantity"),zero=True)
            before=sum((q for (loc,lid),q in balances.items() if loc==location and lots[lid]["material_id"]==mid),ZERO)
            if dec(line.get("expected_quantity"),zero=True)!=before:
                fail(f'Остаток «{m["name"]}» изменился. Обновите форму и пересчитайте.',409)
            delta=actual-before
            result.setdefault("counts",[]).append(dict(material_id=mid,expected=s(before),actual=s(actual),difference=s(delta)))
            if delta>0:
                receive(m,line,delta,dec(line.get("purchase_price"),zero=True),m["unit"],Decimal(1))
            elif delta<0:
                deduct(m,-delta)
        else:
            qty=dec(line.get("quantity"),zero=kind=="consumption")
            if qty:
                if line.get("lot_id") and kind!="writeoff":
                    fail("Ручной выбор партии доступен только при списании")
                deduct(m,qty,use=kind=="consumption",lot_id=line.get("lot_id"),move=kind=="transfer")
    return result

def redact(value, costs=False, patients=False):
    if isinstance(value,list):
        return [redact(v,costs,patients) for v in value]
    if isinstance(value,dict):
        hidden = set() if costs else COST_KEYS
        if not patients:
            hidden=hidden|{"patient_id","patient_name","appointment_id","appointment_date","appointment_time","plan_id","key","event_id","occurrence_id","service_row_id","component_id"}
        return {k:redact(v,costs,patients) for k,v in value.items() if k not in hidden}
    return value

class WarehouseLedger:
    def __init__(self,db):
        self.db=db
        self.collection=db.warehouse_journal_v1

    async def events(self):
        return await self.collection.find({}).sort("_id",1).to_list(None)

    async def materials(self):
        return await self.db.materials.find({}).to_list(None)

    async def record(self,command,actor,scope=None):
        token=command.pop("operation_id",None)
        if not isinstance(token,str) or not token or len(token)>100:
            fail("Нужен идентификатор операции")
        digest=sha256(json.dumps(command,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        for _ in range(12):
            events=await self.events()
            prior=next((e for e in events if e["operation_id"]==token),None)
            if prior:
                if scope is not None and prior.get("location_id") not in scope:
                    fail("Склад недоступен",403)
                if prior["request_hash"]!=digest or prior["actor_id"]!=actor["id"]:
                    fail("Повторный идентификатор с другим содержимым",409)
                return prior
            event=build_event(events,await self.materials(),command,actor,scope)
            event.update(_id=events[-1]["_id"]+1 if events else 1,operation_id=token,request_hash=digest)
            try:
                await self.collection.insert_one(event)
                return event
            except DuplicateKeyError:
                continue
        fail("Склад занят, повторите операцию",409)
