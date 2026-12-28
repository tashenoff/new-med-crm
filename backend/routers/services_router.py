"""
Services router - HTTP endpoints for service prices and services operations
Uses ServicePriceService for business logic
"""
from fastapi import APIRouter, HTTPException, Depends, status, Query, Response
from services.consultation_archive import ACTIVE_CONSULTATION_PLAN
from pydantic import BaseModel, Field
from permission_policy import has_permission
from typing import List, Optional
from datetime import date, datetime

# Import service models
from models.services import (
    ServicePrice,
    ServicePriceCreate,
    ServicePriceUpdate,
    Service,
    ServiceCreate
)

# Import auth dependencies
from models.auth import UserInDB, UserRole
from routers.auth import get_current_active_user, require_role
from database import db, get_database
from services.service_report_operations import CLINIC_TZ, check_summary_scope, load_report, report_scope

# Import service
from services.service_price_service import ServicePriceService
from services.service_report_amounts import service_report_amounts, cents, service_name_for_report

# Router
services_api_router = APIRouter(tags=["Services"])


# Dependency to get service
def get_service_price_service():
    return ServicePriceService(db)


# ============================================================================
# Service Prices Endpoints
# ============================================================================

@services_api_router.get("/service-prices", response_model=List[ServicePrice])
async def get_service_prices(
    category: Optional[str] = None,
    active_only: bool = True,
    search: Optional[str] = None,
    service_type: Optional[str] = None,
    current_user: UserInDB = Depends(get_current_active_user),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Get all service prices from directory"""
    return await service.get_service_prices(category, active_only, search, service_type)


@services_api_router.get("/service-prices/{price_id}/component-shares")
async def get_complex_component_shares(
    price_id: str,
    current_user: UserInDB = Depends(get_current_active_user),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Доли услуг комплекса для оплаты (дефолтная цена, коэффициент, доля со скидкой)."""
    return await service.complex_component_shares(price_id)


@services_api_router.get("/service-prices/{price_id}/specialists-availability")
async def get_complex_specialists_availability(
    price_id: str,
    date: str,
    current_user: UserInDB = Depends(get_current_active_user),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Специалисты комплексной услуги (из состава) и их доступность на дату."""
    return await service.complex_specialists_availability(price_id, date)


@services_api_router.get("/service-prices/statistics/lab")
async def get_lab_price_statistics(
    current_user: UserInDB = Depends(get_current_active_user),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Get laboratory service price statistics - total count and cost"""
    return await service.get_lab_price_statistics()


@services_api_router.post("/service-prices", response_model=ServicePrice)
async def create_service_price(
    service_price: ServicePriceCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MARKETER])),
    price_service: ServicePriceService = Depends(get_service_price_service)
):
    """Create new service price"""
    return await price_service.create_service_price(service_price)


@services_api_router.put("/service-prices/{price_id}", response_model=ServicePrice)
async def update_service_price(
    price_id: str,
    service_price_update: ServicePriceUpdate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MARKETER])),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Update service price"""
    return await service.update_service_price(price_id, service_price_update)


class ServicePricesBulkDelete(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=5000)
    category: Optional[str] = None


@services_api_router.delete("/service-prices/bulk")
async def delete_service_prices(
    selection: ServicePricesBulkDelete,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MARKETER])),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Deactivate explicitly selected prices using the existing directory-delete grant."""
    if not all(has_permission(current_user, key) for key in ("directory_view", "directory_delete")):
        raise HTTPException(403, "Permission denied")
    return await service.delete_service_prices(selection.ids, selection.category)


@services_api_router.delete("/service-prices/{price_id}")
async def delete_service_price(
    price_id: str,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MARKETER])),
    service: ServicePriceService = Depends(get_service_price_service)
):
    """Delete (deactivate) service price"""
    return await service.delete_service_price(price_id)


# ============================================================================
# Services Endpoints
# ============================================================================

@services_api_router.get("/services", response_model=List[Service])
async def get_services(
    category: Optional[str] = None,
    search: Optional[str] = None,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.DOCTOR]))
):
    """Get all services, optionally filtered by category and search query"""
    query = {}
    if category:
        query["category"] = category
    
    if search:
        # Case-insensitive search in service name
        query["name"] = {"$regex": search, "$options": "i"}
    
    services = await db.services.find(query).sort("category", 1).sort("name", 1).to_list(1000)
    return [Service(**service_item) for service_item in services]





@services_api_router.post("/services", response_model=Service)
async def create_service(
    service_data: ServiceCreate,
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MARKETER]))
):
    """Create a new service (admin only)"""
    service_obj = Service(**service_data.dict())
    await db.services.insert_one(service_obj.dict())
    return service_obj


@services_api_router.post("/services/initialize")
async def initialize_default_services(
    current_user: UserInDB = Depends(require_role([UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MARKETER]))
):
    """Initialize default services (admin only)"""
    existing_count = await db.services.count_documents({})
    if existing_count > 0:
        return {"message": f"Services already exist ({existing_count} services found)"}
    
    default_services = [
        # Стоматология
        {"name": "14C-уреазный дыхательный тест на определение Хеликобактер пилори (Helicobacter pylori)", "category": "Стоматолог", "price": 9960.0},
        {"name": "17-OH Прогестерон (17-ОП)", "category": "Стоматолог", "price": 4200.0},
        {"name": "Лечение кариеса", "category": "Стоматолог", "price": 15000.0},
        {"name": "Удаление зуба", "category": "Стоматолог", "price": 8000.0},
        {"name": "Установка пломбы", "category": "Стоматолог", "price": 12000.0},
        {"name": "Чистка зубов", "category": "Стоматолог", "price": 6000.0},
        # Гинекология
        {"name": "Консультация гинеколога", "category": "Гинекология", "price": 5000.0},
        {"name": "УЗИ органов малого таза", "category": "Гинекология", "price": 7000.0},
        # Ортодонт
        {"name": "Установка брекетов", "category": "Ортодонт", "price": 150000.0},
        {"name": "Коррекция прикуса", "category": "Ортодонт", "price": 25000.0},
        # Дерматовенеролог
        {"name": "Консультация дерматолога", "category": "Дерматовенеролог", "price": 4500.0},
        {"name": "Удаление новообразований", "category": "Дерматовенеролог", "price": 8000.0},
        # Медикаменты
        {"name": "Антибиотики", "category": "Медикаменты", "price": 2500.0},
        {"name": "Обезболивающие", "category": "Медикаменты", "price": 1200.0},
    ]
    
    services = [Service(**service_data) for service_data in default_services]
    await db.services.insert_many([service_obj.dict() for service_obj in services])
    
    return {"message": f"Successfully initialized {len(services)} default services"}
# ============================================================================
# Reports Endpoints
# ============================================================================

@services_api_router.get("/reports/services-report/operations")
async def get_service_payment_operations(
    response: Response,
    year: Optional[int] = Query(None, ge=1970, le=9998),
    month: Optional[int] = Query(None, ge=1, le=12),
    day: Optional[date] = Query(None),
    payment_method: Optional[str] = Query(None, max_length=260),
    employee_id: Optional[str] = Query(None, max_length=160),
    page: int = Query(1, ge=1, le=1000),
    page_size: int = Query(50, ge=1, le=100),
    current_user: UserInDB = Depends(get_current_active_user),
    report_db=Depends(get_database),
):
    scope = report_scope(current_user)
    response.headers['Cache-Control'] = 'private, no-store'
    if day is not None:
        if year is not None or month is not None:
            raise HTTPException(422, "Выберите день либо месяц/год.")
        if day.year < 1970 or day > datetime.now(CLINIC_TZ).date():
            raise HTTPException(422, "Выберите сегодня или прошедшую дату.")
        year, month = day.year, day.month
    elif year is None:
        raise HTTPException(422, "Укажите дату или год.")
    return await load_report(report_db, scope=scope, user_id=current_user.id, year=year,
        month=month, day=day, method_id=payment_method, actor_id=employee_id, page=page, page_size=page_size)


@services_api_router.get("/reports/services-report")
async def get_services_report(
    year: Optional[int] = Query(None, ge=1, le=9998),
    month: Optional[int] = Query(None, ge=1, le=12),
    categories: Optional[str] = None,
    doctor_ids: Optional[str] = None,
    current_user: UserInDB = Depends(get_current_active_user),
):
    """
    Отчет по оказанным услугам.
    Агрегирует данные из планов лечения: название услуги, категория,
    цена, ожидаемый доход и фактически оплаченная сумма.

    Параметры:
    - year: год для фильтрации (например, 2026)
    - month: месяц для фильтрации (1-12). Если указан year, фильтр по месяцу применяется только в пределах года.
    - categories: фильтр по категориям/специальностям (через запятую, например "Терапия,Хирургия")
    - doctor_ids: фильтр по врачам (ID через запятую)
    """
    check_summary_scope(current_user)
    # Формируем фильтр по дате
    date_filter = dict(ACTIVE_CONSULTATION_PLAN)
    if year is not None:
        start_date = datetime(year, month or 1, 1, 0, 0, 0)
        if month is not None:
            next_month = month + 1 if month < 12 else 1
            next_year = year if month < 12 else year + 1
            end_date = datetime(next_year, next_month, 1, 0, 0, 0)
        else:
            end_date = datetime(year + 1, 1, 1, 0, 0, 0)
        date_filter = {
            **ACTIVE_CONSULTATION_PLAN,
            "created_at": {
                "$gte": start_date,
                "$lt": end_date
            }
        }

    # Фильтр по врачам (поддерживает несколько ID через запятую)
    if doctor_ids:
        ids_list = [id.strip() for id in doctor_ids.split(",") if id.strip()]
        if len(ids_list) == 1:
            date_filter["assigned_doctor_id"] = ids_list[0]
        elif len(ids_list) > 1:
            date_filter["assigned_doctor_id"] = {"$in": ids_list}

    # Получаем планы лечения с фильтром
    treatment_plans = await db.treatment_plans.find(date_filter).to_list(10001)
    if len(treatment_plans) > 10000:
        raise HTTPException(422, "Select a narrower report period (maximum 10000 plans)")

    # Агрегируем по каждой услуге
    services_map = {}

    for plan in treatment_plans:
        plan_services = plan.get("services", [])
        if not plan_services:
            continue

        for svc, (expected, paid) in zip(plan_services, service_report_amounts(plan)):
            svc_name = service_name_for_report(svc)

            svc_category = (svc.get("category") or "Без категории")

            # Фильтр по категориям
            if categories:
                categories_list = [cat.strip().lower() for cat in categories.split(",") if cat.strip()]
                if categories_list and svc_category.lower() not in categories_list:
                    continue

            unit_price = svc.get("price_per_unit", svc.get("price", 0))
            quantity = svc.get("quantity_total", svc.get("quantity", 1))

            if svc_name not in services_map:
                services_map[svc_name] = {
                    "service_name": svc_name,
                    "category": svc_category,
                    "price": float(unit_price),
                    "total_expected": 0,
                    "total_paid": 0,
                    "total_outstanding": 0,
                    "quantity_total": 0
                }

            services_map[svc_name]["total_expected"] += cents(expected)
            services_map[svc_name]["quantity_total"] += quantity

            services_map[svc_name]["total_paid"] += cents(paid)
            services_map[svc_name]["total_outstanding"] += max(0, cents(expected) - cents(paid))

    # Преобразуем в список и сортируем
    result = list(services_map.values())
    result.sort(key=lambda x: x["total_expected"], reverse=True)

    totals = {
        "total_expected": sum(r["total_expected"] for r in result) / 100,
        "total_paid": sum(r["total_paid"] for r in result) / 100,
        "total_outstanding": sum(r["total_outstanding"] for r in result) / 100,
        "services_count": len(result)
    }

    for row in result:
        for field in ("total_expected", "total_paid", "total_outstanding"):
            row[field] /= 100
    return {
        "metric_basis": "net_service_charges_and_allocated_payments_by_plan_creation_date",
        "items": result,
        "totals": totals,
        "period": {
            "year": year,
            "month": month
        }
    }


@services_api_router.get("/reports/services-report/{service_name}/details")
async def get_service_detail_report(
    service_name: str,
    year: Optional[int] = Query(None, ge=1, le=9998),
    month: Optional[int] = Query(None, ge=1, le=12),
    current_user: UserInDB = Depends(get_current_active_user),
):
    """
    Детальный отчет по конкретной услуге.
    Возвращает список пациентов, которые пользовались данной услугой,
    с информацией о кабинете, количестве планов лечения,
    сумме к оплате и оплаченной сумме.
    """
    from urllib.parse import unquote
    decoded_service_name = unquote(service_name).strip()

    check_summary_scope(current_user)
    # Формируем фильтр по дате
    date_filter = dict(ACTIVE_CONSULTATION_PLAN)
    if year is not None:
        start_date = datetime(year, month or 1, 1, 0, 0, 0)
        if month is not None:
            next_month = month + 1 if month < 12 else 1
            next_year = year if month < 12 else year + 1
            end_date = datetime(next_year, next_month, 1, 0, 0, 0)
        else:
            end_date = datetime(year + 1, 1, 1, 0, 0, 0)
        date_filter = {
            **ACTIVE_CONSULTATION_PLAN,
            "created_at": {
                "$gte": start_date,
                "$lt": end_date
            }
        }

    # Находим все планы лечения, содержащие данную услугу
    all_plans = await db.treatment_plans.find(date_filter).to_list(10001)
    if len(all_plans) > 10000:
        raise HTTPException(422, "Select a narrower report period (maximum 10000 plans)")

    # Фильтруем планы, содержащие нужную услугу
    matching_plans = []
    for plan in all_plans:
        plan_services = plan.get("services", [])
        if not plan_services:
            continue
        for svc in plan_services:
            svc_name = service_name_for_report(svc)
            if svc_name.lower() == decoded_service_name.lower():
                matching_plans.append(plan)
                break

    if not matching_plans:
        return {
            "service_name": decoded_service_name,
            "patients": [],
            "totals": {
                "total_expected": 0,
                "total_paid": 0,
                "total_outstanding": 0,
                "patients_count": 0
            }
        }

    # Группируем по пациентам
    patients_map = {}  # patient_id -> { patient_name, rooms, plans_count, total_expected, total_paid, appointments }

    for plan in matching_plans:
        patient_id = plan.get("patient_id", "")
        if not patient_id:
            continue

        if patient_id not in patients_map:
            patients_map[patient_id] = {
                "patient_id": patient_id,
                "patient_name": "",
                "room_name": "Не указан",
                "plans_count": 0,
                "total_expected": 0,
                "total_paid": 0,
                "total_outstanding": 0,
                "appointment_rooms": set()
            }

        patients_map[patient_id]["plans_count"] += 1

        plan_services = plan.get("services", [])
        for svc, (expected, paid) in zip(plan_services, service_report_amounts(plan)):
            if service_name_for_report(svc).lower() == decoded_service_name.lower():
                patients_map[patient_id]["total_expected"] += cents(expected)
                patients_map[patient_id]["total_paid"] += cents(paid)
                patients_map[patient_id]["total_outstanding"] += max(0, cents(expected) - cents(paid))

        # Получаем информацию о кабинетах из связанных записей
        appointment_ids = plan.get("appointment_ids", [])
        room_found = False
        if appointment_ids:
            appointments = await db.appointments.find(
                {"id": {"$in": appointment_ids}}
            ).to_list(100)
            for apt in appointments:
                room_id = apt.get("room_id")
                if room_id:
                    room = await db.rooms.find_one({"id": room_id})
                    if room and room.get("name"):
                        patients_map[patient_id]["appointment_rooms"].add(room["name"])
                        room_found = True
        
        # Fallback: если кабинет не найден через записи, ищем через расписание врача
        if not room_found:
            assigned_doctor_id = plan.get("assigned_doctor_id") or plan.get("doctor_id")
            plan_created_at = plan.get("created_at")
            if assigned_doctor_id and plan_created_at:
                try:
                    # Определяем день недели по дате создания плана
                    if hasattr(plan_created_at, 'weekday'):
                        day_of_week = plan_created_at.weekday()
                    else:
                        day_of_week = 0
                    
                    # Ищем расписание кабинета для этого врача на этот день недели
                    room_schedules = await db.room_schedules.find({
                        "doctor_id": assigned_doctor_id,
                        "day_of_week": day_of_week,
                        "is_active": True
                    }).to_list(10)
                    
                    for rs in room_schedules:
                        room_id = rs.get("room_id")
                        if room_id:
                            room = await db.rooms.find_one({"id": room_id})
                            if room and room.get("name"):
                                patients_map[patient_id]["appointment_rooms"].add(room["name"])
                except Exception:
                    pass  # Игнорируем ошибки в fallback логике

    # Получаем имена пациентов и собираем финальные данные
    result_patients = []
    for pid, pdata in patients_map.items():
        # Имя пациента
        patient_doc = await db.patients.find_one({"id": pid}, {"full_name": 1, "first_name": 1, "last_name": 1})
        if patient_doc:
            pdata["patient_name"] = patient_doc.get("full_name", "") or \
                f"{patient_doc.get('last_name', '')} {patient_doc.get('first_name', '')}".strip()
        if not pdata["patient_name"]:
            pdata["patient_name"] = "Неизвестный пациент"

        # Кабинет (берем первый из найденных или оставляем "Не указан")
        if pdata["appointment_rooms"]:
            pdata["room_name"] = ", ".join(sorted(pdata["appointment_rooms"]))
        del pdata["appointment_rooms"]  # Убираем служебное поле

        result_patients.append(pdata)

    # Сортируем по сумме ожидаемого дохода (убывание)
    result_patients.sort(key=lambda x: x["total_expected"], reverse=True)

    totals = {
        "total_expected": sum(p["total_expected"] for p in result_patients) / 100,
        "total_paid": sum(p["total_paid"] for p in result_patients) / 100,
        "total_outstanding": sum(p["total_outstanding"] for p in result_patients) / 100,
        "patients_count": len(result_patients)
    }

    for row in result_patients:
        for field in ("total_expected", "total_paid", "total_outstanding"):
            row[field] /= 100
    return {
        "service_name": decoded_service_name,
        "patients": result_patients,
        "totals": totals
    }


@services_api_router.get("/reports/services-report/filters")
async def get_services_report_filters(
    current_user: UserInDB = Depends(get_current_active_user),
):
    """
    Возвращает доступные фильтры для отчета по оказанным услугам:
    - специальности (из справочника specialties)
    - список врачей
    """
    check_summary_scope(current_user)
    # Получаем специальности из справочника specialties
    specialties_docs = await db.specialties.find(
        {"is_active": True},
        {"name": 1}
    ).to_list(1000)
    categories = sorted([s["name"] for s in specialties_docs if s.get("name")], key=lambda x: x.lower())

    # Получаем всех активных врачей напрямую из коллекции doctors
    doctors_docs = await db.doctors.find(
        {"is_active": True},
        {"id": 1, "full_name": 1, "specialty": 1, "specialties": 1}
    ).to_list(1000)
    doctors = [
        {
            "id": doc.get("id") or str(doc.get("_id")),
            "name": doc.get("full_name", "Неизвестный врач"),
            "specialties": doc.get("specialties") or ([doc["specialty"]] if doc.get("specialty") else [])
        }
        for doc in doctors_docs if doc.get("id") or doc.get("_id")
    ]
    # Сортировка по имени
    doctors.sort(key=lambda x: x["name"].lower())

    return {
        "categories": categories,
        "doctors": doctors
    }
