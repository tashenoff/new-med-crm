"""
Inventory router - API endpoints for warehouse inventory management
"""
from fastapi import APIRouter, Depends, HTTPException
from typing import List, Optional

from models.inventory import (
    Inventory, InventoryCreate, InventoryUpdate, MaterialNeedsAttention
)
from models.auth import UserInDB, UserRole
from routers.auth import get_current_active_user, require_role
from database import db
from services.inventory_service import InventoryService
from services.warehouse_ledger import WarehouseLedger, stock_rows
from routers.warehouse import location_scope
from services.module_control import module_mode,new_warehouse_visible,warehouse_write

inventory_router = APIRouter(tags=["Inventory"])


def get_inventory_service():
    return InventoryService(db)


@inventory_router.get("/inventories", response_model=List[Inventory])
async def list_inventories(
    warehouse: Optional[str] = None,
    status: Optional[str] = None,
    current_user: UserInDB = Depends(get_current_active_user),
    service: InventoryService = Depends(get_inventory_service)
):
    """Получить список инвентаризаций с фильтрами"""
    if await module_mode(db)=="paused":
        raise HTTPException(409,"Склад приостановлен")
    return await service.get_inventories(warehouse=warehouse, status=status)


@inventory_router.get("/inventories/{inventory_id}", response_model=Inventory)
async def get_inventory(
    inventory_id: str,
    current_user: UserInDB = Depends(get_current_active_user),
    service: InventoryService = Depends(get_inventory_service)
):
    """Получить инвентаризацию по ID"""
    if await module_mode(db)=="paused":
        raise HTTPException(409,"Склад приостановлен")
    return await service.get_inventory(inventory_id)


@inventory_router.post("/inventories", response_model=Inventory)
async def create_inventory(
    inventory_data: InventoryCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.DOCTOR])),
    service: InventoryService = Depends(get_inventory_service)
):
    """Создать новую инвентаризацию"""
    async with warehouse_write(db,{"legacy"}):
        return await service.create_inventory(inventory_data,created_by=current_user.email,employee_name=current_user.full_name)


@inventory_router.put("/inventories/{inventory_id}", response_model=Inventory)
async def update_inventory(
    inventory_id: str,
    inventory_update: InventoryUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.DOCTOR])),
    service: InventoryService = Depends(get_inventory_service)
):
    """Обновить инвентаризацию"""
    async with warehouse_write(db,{"legacy"}):
        return await service.update_inventory(inventory_id,inventory_update)


@inventory_router.delete("/inventories/{inventory_id}")
async def delete_inventory(
    inventory_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: InventoryService = Depends(get_inventory_service)
):
    """Удалить инвентаризацию"""
    async with warehouse_write(db,{"legacy"}):
        return await service.delete_inventory(inventory_id)


@inventory_router.get("/materials/needs-attention", response_model=List[MaterialNeedsAttention])
async def get_materials_needing_attention(
    current_user: UserInDB = Depends(get_current_active_user),
    service: InventoryService = Depends(get_inventory_service)
):
    """Получить список материалов, требующих внимания (остаток ниже минимума)"""
    mode=await module_mode(db)
    if mode=="paused":
        raise HTTPException(409,"Склад приостановлен")
    if not new_warehouse_visible(mode,current_user):
        return await service.get_materials_needing_attention()
    ledger=WarehouseLedger(db)
    events=await ledger.events()
    scope=await location_scope(current_user,events)
    rows=stock_rows(events,await ledger.materials(),scope)
    return [MaterialNeedsAttention(material_id=r["material_id"],material_name=r["name"],
            warehouse_name=r["location_name"],current_stock=float(r["available"]),
            min_stock=float(r["minimum"]),shortage=max(0,float(r["minimum"])-float(r["available"])),unit=r["unit"])
            for r in rows if float(r["shortage"])>0]
