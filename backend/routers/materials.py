"""
Materials router - CRUD for warehouse materials
"""
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from typing import List, Optional
from io import BytesIO

import pandas as pd

from models.material import Material, MaterialCreate, MaterialUpdate
from models.auth import UserInDB, UserRole
from routers.auth import get_current_active_user, require_role
from database import db
from services.material_service import MaterialService
from services.warehouse_ledger import WarehouseLedger, project, stock_rows
from routers.warehouse import location_scope
from decimal import Decimal
from fastapi import HTTPException
from services.module_control import module_mode, new_warehouse_visible, warehouse_write

materials_router = APIRouter(tags=["Materials"])


def get_material_service():
    return MaterialService(db)


async def projected_materials(service, user, status, search):
    materials = await service.get_materials(status=status, search=search)
    mode=await module_mode(db)
    if mode=="paused":
        raise HTTPException(409,"Склад приостановлен")
    if not new_warehouse_visible(mode,user):
        return materials
    ledger = WarehouseLedger(db)
    events = await ledger.events()
    scope = await location_scope(user, events)
    rows = stock_rows(events, [m.model_dump() for m in materials], scope)
    for m in materials:
        m.balance = float(sum((Decimal(r["quantity"]) for r in rows if r["material_id"]==m.id), Decimal(0)))
        m.start_period = 0
        m.incoming = m.outgoing = m.inventory = 0
        for e in events:
            for c in e.get("changes", []):
                if c["material_id"] != m.id or (scope is not None and c["location_id"] not in scope):
                    continue
                q=float(c["quantity"])
                if q>0: m.incoming += q
                else: m.outgoing -= q
        m.inventory = m.balance
    return materials


@materials_router.get("/materials", response_model=List[Material])
async def list_materials(
    search: Optional[str] = None,
    status: str = "active",
    current_user: UserInDB = Depends(get_current_active_user),
    service: MaterialService = Depends(get_material_service)
):
    """Вернуть список материалов по статусу (active/deleted/all)"""
    return await projected_materials(service, current_user, status, search)


@materials_router.post("/materials", response_model=Material)
async def create_material(
    material_data: MaterialCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: MaterialService = Depends(get_material_service)
):
    """Создать новый материал"""
    async with warehouse_write(db,{"legacy","active","preparation"} if current_user.role==UserRole.SUPER_ADMIN else {"legacy","active"}) as mode:
        return await service.create_material(material_data,legacy=mode=="legacy")


@materials_router.put("/materials/{material_id}", response_model=Material)
async def update_material(
    material_id: str,
    material_update: MaterialUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: MaterialService = Depends(get_material_service)
):
    """Обновить материал"""
    async with warehouse_write(db,{"legacy","active","preparation"} if current_user.role==UserRole.SUPER_ADMIN else {"legacy","active"}) as mode:
        return await service.update_material(material_id, material_update,legacy=mode=="legacy")


@materials_router.delete("/materials/{material_id}")
async def delete_material(
    material_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: MaterialService = Depends(get_material_service)
):
    """Удалить материал (soft delete)"""
    async with warehouse_write(db,{"legacy","active","preparation"} if current_user.role==UserRole.SUPER_ADMIN else {"legacy","active"}) as mode:
        if mode=="legacy":
            return await service.delete_material(material_id,deleted_by=current_user.email)
        ledger=WarehouseLedger(db)
        events=await ledger.events()
        lots, balances, *_ = project(events)
        if any(q>0 and lots[lid]["material_id"]==material_id for (_,lid),q in balances.items()):
            from fastapi import HTTPException
            raise HTTPException(409, "Сначала оформите движение оставшегося материала")
        m=await service.get_material(material_id)
        if m.balance and not any(c["material_id"]==material_id for e in events if e["kind"]=="opening" for c in e.get("counts",[])):
            from fastapi import HTTPException
            raise HTTPException(409, "Сначала сверить старый остаток")
        return await service.delete_material(material_id, deleted_by=current_user.email)


@materials_router.post("/materials/{material_id}/restore", response_model=Material)
async def restore_material(
    material_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: MaterialService = Depends(get_material_service)
):
    """Восстановить удалённый материал"""
    async with warehouse_write(db,{"legacy","active","preparation"} if current_user.role==UserRole.SUPER_ADMIN else {"legacy","active"}):
        return await service.restore_material(material_id)


@materials_router.get("/materials/export")
async def export_materials(
    search: Optional[str] = None,
    status: str = "active",
    current_user: UserInDB = Depends(get_current_active_user),
    service: MaterialService = Depends(get_material_service)
):
    """Экспорт списка материалов в Excel"""
    materials = await projected_materials(service, current_user, status, search)
    rows = []
    for material in materials:
        rows.append({
            "Название": material.name,
            "На начало периода": material.start_period,
            "Приход за период": material.incoming,
            "Расход за период": material.outgoing,
            "Инвентаризация": material.inventory,
            "Остаток": material.balance,
            "Единица измерения": material.unit,
            "Тип": material.material_type,
            "Штрих-код": material.barcode or "",
            "Склады": "; ".join(
                f"{wh.warehouse_name}:{wh.min_stock}" for wh in material.warehouses or []
            )
        })

    df = pd.DataFrame(rows)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Materials")
    output.seek(0)

    headers = {
        "Content-Disposition": 'attachment; filename="materials.xlsx"'
    }
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers
    )
