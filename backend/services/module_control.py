"""Persistent, fail-closed module lifecycle. Legacy is the default for existing clinics."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from fastapi import HTTPException
from models.auth import UserRole
from reporting.internal_principal import warehouse_preparation_allowed

def can_prepare_warehouse(user):
    return user.role == UserRole.SUPER_ADMIN or warehouse_preparation_allowed(user)

KEY="warehouse_v2"
MODES={"legacy","preparation","active","paused"}
DEFAULT=dict(_id=KEY,mode="legacy",revision=0,active_writes=0)

async def module_record(db):
    row=await db.clinic_modules.find_one({"_id":KEY})
    if not row:
        return dict(DEFAULT)
    if row.get("mode") not in MODES:
        raise HTTPException(503,"Не удалось определить состояние модуля склада")
    return row

async def ensure_record(db):
    try:
        await db.clinic_modules.update_one({"_id":KEY},{"$setOnInsert":DEFAULT},upsert=True)
    except DuplicateKeyError:
        pass

async def module_mode(db):
    return (await module_record(db))["mode"]

def new_warehouse_visible(mode,user):
    return mode=="active" or (mode=="preparation" and can_prepare_warehouse(user))

async def require_new_warehouse(db,user,clinical=False):
    mode=await module_mode(db)
    if clinical:
        if mode!="active":
            raise HTTPException(409,"Новый склад пока не подключён")
    elif not new_warehouse_visible(mode,user):
        raise HTTPException(409,"Новый склад не подключён или приостановлен")
    return mode

@asynccontextmanager
async def warehouse_write(db,allowed):
    """Atomically reserve a write against a mode. Transitions require zero writers.
    The revision changes on reservation/release so a stale preflight cannot activate.
    A crashed process may leave a reservation: fail closed until reviewed.
    """
    await ensure_record(db)
    row=await db.clinic_modules.find_one_and_update({"_id":KEY,"mode":{"$in":list(allowed)}},
        {"$inc":{"active_writes":1,"revision":1}},return_document=ReturnDocument.AFTER)
    if not row:
        raise HTTPException(409,"Режим склада изменился. Обновите страницу; операция не проведена.")
    try:
        yield row["mode"]
    finally:
        await db.clinic_modules.update_one({"_id":KEY,"active_writes":{"$gt":0}},{"$inc":{"active_writes":-1,"revision":1}})

async def legacy_is_empty(db):
    """A genuinely unused warehouse can connect immediately. Do not infer this from balance alone."""
    for name in ("materials","inventories","inventory_operations"):
        if await db[name].find_one({},{"_id":1}) is not None:
            return False
    if await db.service_prices.find_one({"materials.0":{"$exists":True}},{"_id":1}) is not None:
        return False
    if await db.warehouse_journal_v1.find_one({"kind":{"$nin":["location","supplier","unit"]}},{"_id":1}) is not None:
        return False
    return True

async def marketplace_status(db):
    row=await module_record(db)
    events=await db.warehouse_journal_v1.find({}).sort("_id",1).to_list(None)
    verified={c["material_id"] for e in events if e.get("kind")=="opening" for c in e.get("counts",[])}
    legacy=await db.materials.find({"balance":{"$gt":0}},{"_id":0,"id":1,"name":1,"balance":1,"unit":1}).to_list(None)
    return dict(mode=row["mode"],revision=row["revision"],busy=row.get("active_writes",0)>0,
                can_connect_directly=row["mode"]=="legacy" and await legacy_is_empty(db),
                pending=[m for m in legacy if m["id"] not in verified],
                verified_count=len(verified),has_opening=bool(verified),
                has_journal=any(e.get("kind") not in {"location","supplier","unit"} for e in events))

async def transition(db,user,action,revision,confirmed,reconciled=False):
    if not user.is_active or user.role!=UserRole.SUPER_ADMIN:
        raise HTTPException(403,"Управление модулями доступно только суперадминистратору")
    if confirmed is not True:
        raise HTTPException(422,"Подтвердите переход")
    await ensure_record(db)
    before=await module_record(db)
    if before["revision"]!=revision or before.get("active_writes",0)!=0:
        raise HTTPException(409,"Склад изменился или выполняется операция. Обновите маркетплейс.")
    expected={"connect_empty":("legacy","active"),"prepare":("legacy","preparation"),"cancel_preparation":("preparation","legacy"),
              "activate":("preparation","active"),"pause":("active","paused"),"resume":("paused","active")}
    if action not in expected or before["mode"]!=expected[action][0]:
        raise HTTPException(409,"Недопустимый переход модуля")
    status=await marketplace_status(db)
    if action=="connect_empty" and not status["can_connect_directly"]:
        raise HTTPException(409,"В старом складе появились данные. Обновите страницу и начните подготовку.")
    if action=="cancel_preparation" and status["has_journal"]:
        raise HTTPException(409,"Начальные остатки уже оформлены. Возврат в старый режим запрещён.")
    if action=="activate" and (status["pending"] or reconciled is not True):
        raise HTTPException(409,"Сначала сверить начальные остатки всех складов и подтвердить их")
    result=await db.clinic_modules.find_one_and_update({"_id":KEY,"revision":revision,"mode":before["mode"],"active_writes":0},
            {"$set":{"mode":expected[action][1],"updated_at":datetime.now(timezone.utc),"updated_by":user.id},
             "$inc":{"revision":1},"$push":{"transitions":{"from":before["mode"],"to":expected[action][1],"at":datetime.now(timezone.utc),"actor_id":user.id}}},
            return_document=ReturnDocument.AFTER)
    if not result:
        raise HTTPException(409,"Состояние изменилось. Повторите после обновления.")
    return await marketplace_status(db)
