"""
Laboratories router - HTTP endpoints for laboratory operations
"""
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Query
from typing import List, Optional

from models.laboratory import Laboratory, LaboratoryCreate, LaboratoryUpdate
from models.services import ServicePrice, ServicePriceCreate, ServicePriceUpdate
from models.auth import UserInDB, UserRole
from routers.auth import get_current_active_user, require_role
from database import db
from services.laboratory_service import LaboratoryService
from services.service_price_service import ServicePriceService
from services.price_import_service import PriceImportService

# Router
laboratories_router = APIRouter(tags=["Laboratories"], prefix="/api/laboratories")


# Dependency to get service
def get_laboratory_service():
    return LaboratoryService(db)


def get_import_service():
    return PriceImportService(db)


@laboratories_router.get("", response_model=List[Laboratory])
async def get_laboratories(
    active_only: bool = True,
    current_user: UserInDB = Depends(get_current_active_user),
    service: LaboratoryService = Depends(get_laboratory_service)
):
    """Get all laboratories"""
    return await service.get_laboratories(active_only)


@laboratories_router.get("/{laboratory_id}", response_model=Laboratory)
async def get_laboratory(
    laboratory_id: str,
    current_user: UserInDB = Depends(get_current_active_user),
    service: LaboratoryService = Depends(get_laboratory_service)
):
    """Get laboratory by ID"""
    return await service.get_laboratory(laboratory_id)


@laboratories_router.get("/{laboratory_id}/services", response_model=List[ServicePrice])
async def get_laboratory_services(laboratory_id: str, active_only: bool = True,
    limit: int = Query(100, ge=1, le=100), skip: int = Query(0, ge=0),
    current_user: UserInDB = Depends(get_current_active_user),
    service: LaboratoryService = Depends(get_laboratory_service)):
    """Read price entries linked by laboratory identity, never by category label."""
    await service.get_laboratory(laboratory_id)
    query = {"laboratory_id": laboratory_id}
    if active_only:
        query["is_active"] = True
    rows = await service.db.service_prices.find(query).sort("service_name", 1).skip(skip).limit(limit).to_list(limit)
    return [ServicePrice(**row) for row in rows]


async def active_laboratory(service, laboratory_id):
    laboratory = await service.get_laboratory(laboratory_id)
    if not laboratory.is_active:
        raise HTTPException(409, "Laboratory is inactive")
    return laboratory


@laboratories_router.post("/{laboratory_id}/services", response_model=ServicePrice)
async def create_laboratory_service(laboratory_id: str, body: ServicePriceCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: LaboratoryService = Depends(get_laboratory_service)):
    laboratory = await active_laboratory(service, laboratory_id)
    if body.laboratory_id not in (None, laboratory_id) or body.laboratory_name not in (None, laboratory.name):
        raise HTTPException(422, "Conflicting laboratory identity")
    if body.service_type != "regular" or body.components:
        raise HTTPException(422, "Laboratory services must be individual prices")
    normalized = body.model_copy(update={"laboratory_id": laboratory.id, "laboratory_name": laboratory.name,
                                       "category": body.category or "Лаборатория"})
    return await ServicePriceService(service.db).create_service_price(normalized)


@laboratories_router.put("/{laboratory_id}/services/{price_id}", response_model=ServicePrice)
async def update_laboratory_service(laboratory_id: str, price_id: str, body: ServicePriceUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: LaboratoryService = Depends(get_laboratory_service)):
    laboratory = await active_laboratory(service, laboratory_id)
    if (body.laboratory_id not in (None, laboratory_id) or body.laboratory_name not in (None, laboratory.name)
            or body.is_active is not None or body.service_type not in (None, "regular") or body.components is not None):
        raise HTTPException(422, "Conflicting or unsupported laboratory service update")
    normalized = body.model_copy(update={"laboratory_id": laboratory.id, "laboratory_name": laboratory.name})
    return await ServicePriceService(service.db).update_service_price(price_id, normalized, expected_laboratory_id=laboratory.id)


@laboratories_router.delete("/{laboratory_id}/services/{price_id}")
async def delete_laboratory_service(laboratory_id: str, price_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: LaboratoryService = Depends(get_laboratory_service)):
    await service.get_laboratory(laboratory_id)
    return await ServicePriceService(service.db).delete_service_prices([price_id], expected_laboratory_id=laboratory_id)


@laboratories_router.post("", response_model=Laboratory)
async def create_laboratory(
    laboratory: LaboratoryCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: LaboratoryService = Depends(get_laboratory_service)
):
    """Create new laboratory (admin only)"""
    return await service.create_laboratory(laboratory)


@laboratories_router.put("/{laboratory_id}", response_model=Laboratory)
async def update_laboratory(
    laboratory_id: str,
    laboratory_update: LaboratoryUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: LaboratoryService = Depends(get_laboratory_service)
):
    """Update laboratory (admin only)"""
    return await service.update_laboratory(laboratory_id, laboratory_update)


@laboratories_router.delete("/{laboratory_id}")
async def delete_laboratory(
    laboratory_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    service: LaboratoryService = Depends(get_laboratory_service)
):
    """Delete (deactivate) laboratory (admin only)"""
    return await service.delete_laboratory(laboratory_id)


@laboratories_router.get("/statistics/all")
async def get_laboratory_statistics(
    laboratory_id: Optional[str] = None,
    current_user: UserInDB = Depends(get_current_active_user),
    service: LaboratoryService = Depends(get_laboratory_service)
):
    """Get statistics for laboratories"""
    return await service.get_laboratory_statistics(laboratory_id)


@laboratories_router.post("/{laboratory_id}/import-price")
async def import_laboratory_price(
    laboratory_id: str,
    file: UploadFile = File(...),
    update_existing: bool = Query(False, description="Обновлять существующие услуги"),
    skip_duplicates: bool = Query(True, description="Пропускать дубликаты"),
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN])),
    lab_service: LaboratoryService = Depends(get_laboratory_service),
    import_service: PriceImportService = Depends(get_import_service)
):
    """Загрузить прайс конкретной лаборатории.

    Файл парсится как прайс услуг, но каждой услуге проставляются
    laboratory_id/laboratory_name и категория = имя лаборатории — так услуги
    оказываются привязанными к выбранной лабе и видны в её прайслисте.
    """
    lab = await lab_service.get_laboratory(laboratory_id)

    lab_name = lab.name
    result = await import_service.import_file(
        await file.read(), file.filename, update_existing, skip_duplicates,
        laboratory={'id': lab.id, 'name': lab_name}
    )

    return {
        **result,
        "laboratory": {"id": lab.id, "name": lab_name},
        "parsed": {
            **result['services']
        },
    }
