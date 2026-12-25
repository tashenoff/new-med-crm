"""
Service price service - business logic for service price operations
"""
from motor.motor_asyncio import AsyncIOMotorDatabase
from fastapi import HTTPException
from datetime import datetime
from typing import List, Optional
from math import isfinite

from models.services import ServicePrice, ServicePriceCreate, ServicePriceUpdate
from services.price_identity import service_price_identity


def validate_component_snapshot(components, require_positive_prices=False):
    try:
        identities = [component.get("service_id") for component in components]
        if not identities or not all(identities) or len(set(identities)) != len(identities):
            raise ValueError()
        total_weight = 0
        for component in components:
            price = component.get("price")
            quantity = component.get("quantity", 1)
            discount = component.get("discount", 0) or 0
            for value in (price, quantity, discount):
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
                    raise ValueError()
            if (price <= 0 if require_positive_prices else price < 0) or quantity < 1 or int(quantity) != quantity or not 0 <= discount <= 100:
                raise ValueError()
            total_weight += price * quantity
        if total_weight <= 0:
            raise ValueError()
    except (TypeError, ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid complex component price or identity") from None


class ServicePriceService:
    """Service for service price-related business logic"""
    
    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db
    
    async def get_service_prices(
        self, 
        category: Optional[str] = None, 
        active_only: bool = True,
        search: Optional[str] = None,
        service_type: Optional[str] = None
    ) -> List[ServicePrice]:
        """Get all service prices from directory"""
        filters = {}
        if active_only:
            filters["is_active"] = True
        if category:
            filters["category"] = category
        if service_type:
            filters["service_type"] = service_type
        if search:
            # Case-insensitive search in service name
            filters["service_name"] = {"$regex": search, "$options": "i"}
        
        prices = await self.db.service_prices.find(filters).sort("category", 1).sort("service_name", 1).to_list(None)
        return [ServicePrice(**price) for price in prices]
    
    async def create_service_price(self, service_price: ServicePriceCreate) -> ServicePrice:
        """Create new service price"""
        # Match the import boundary; the same analysis may legitimately be
        # offered by two laboratories or by distinct specialty categories.
        price_dict = service_price.dict()
        existing = await self.db.service_prices.find_one({
            **service_price_identity(price_dict), "is_active": True
        })
        if existing:
            raise HTTPException(status_code=400, detail="Service with this name, category and laboratory already exists")

        # Complex service ("комплексная услуга"): validate the composition against
        # the directory, then mark the price as a package.
        if service_price.service_type == "complex" or service_price.components:
            price_dict["components"] = await self._validate_components(service_price.components)
            price_dict["service_type"] = "complex"

        price_obj = ServicePrice(**price_dict)
        await self.db.service_prices.insert_one(price_obj.dict())
        return price_obj

    async def _validate_components(self, components, exclude_id=None):
        """Validate every component of a complex against the directory.

        Raises fastapi.HTTPException(400) if a component is missing, disabled,
        is itself a complex, or (when exclude_id is given) references the
        complex being edited.
        """
        hydrated = []
        for comp in components:
            details = dict(comp) if isinstance(comp, dict) else comp.dict()
            cid = details.get("service_id")
            if exclude_id and cid == exclude_id:
                raise HTTPException(status_code=400, detail="Комплекс не может включать сам себя")
            doc = await self.db.service_prices.find_one({"id": cid})
            if not doc:
                raise HTTPException(status_code=400, detail="В составе комплекса есть несуществующая услуга")
            if not doc.get("is_active", True):
                raise HTTPException(status_code=400, detail="В составе комплекса есть отключённая услуга")
            if doc.get("service_type") == "complex":
                raise HTTPException(status_code=400, detail="В составе комплекса не может быть другой комплекс")
            details["price"] = doc.get("price", 0) or 0
            details["service_name"] = doc.get("service_name")
            hydrated.append(details)
        validate_component_snapshot(hydrated, require_positive_prices=True)
        return hydrated
    
    async def update_service_price(
        self, 
        price_id: str, 
        service_price_update: ServicePriceUpdate, *, expected_laboratory_id: Optional[str] = None
    ) -> ServicePrice:
        """Update service price"""
        update_dict = {k: v for k, v in service_price_update.dict().items() if v is not None}
        update_dict["updated_at"] = datetime.utcnow()

        target = {"id": price_id}
        if expected_laboratory_id is not None:
            target["laboratory_id"] = expected_laboratory_id
        existing = await self.db.service_prices.find_one(target)
        if not existing:
            raise HTTPException(status_code=404, detail="Service price not found")

        if {"service_name", "category", "laboratory_id", "laboratory_name"} & update_dict.keys():
            prospective = {**existing, **update_dict}
            if not prospective.get("service_name"):
                raise HTTPException(422, "Service name is required")
            old_identity = service_price_identity(existing) if existing.get("service_name") else None
            if service_price_identity(prospective) != old_identity:
                duplicate = await self.db.service_prices.find_one({
                    **service_price_identity(prospective), "id": {"$ne": price_id}, "is_active": True
                })
                if duplicate:
                    raise HTTPException(409, "Service with this name, category and laboratory already exists")

        # Complex composition validation on update: components (if provided) must be
        # resolvable, active, non-complex, and must not reference this very price.
        effective_type = update_dict.get("service_type", existing.get("service_type"))
        if (service_price_update.components is not None and
                (service_price_update.components or effective_type == "complex")) or service_price_update.service_type == "complex":
            update_dict["components"] = await self._validate_components(
                update_dict.get("components", existing.get("components")) or [], exclude_id=price_id)

        result = await self.db.service_prices.update_one(
            target,
            {"$set": update_dict}
        )
        
        if result.matched_count == 0:
            raise HTTPException(status_code=404, detail="Service price not found")
        
        updated_price = await self.db.service_prices.find_one({"id": price_id})
        return ServicePrice(**updated_price)
    
    async def delete_service_price(self, price_id: str) -> dict:
        """Delete (deactivate) service price"""
        result = await self.db.service_prices.update_one(
            {"id": price_id}, 
            {"$set": {"is_active": False, "updated_at": datetime.utcnow()}}
        )
        
        if result.matched_count == 0:
            raise HTTPException(status_code=404, detail="Service price not found")
        
        return {"message": "Service price deleted successfully"}
    
    async def delete_service_prices(self, ids: List[str], category: Optional[str] = None, *, expected_laboratory_id: Optional[str] = None) -> dict:
        """Deactivate exactly the selected directory prices; keep historical records and snapshots."""
        if not ids or len(ids) > 5000 or len(set(ids)) != len(ids) or any(not i.strip() for i in ids):
            raise HTTPException(422, "Выберите от 1 до 5000 уникальных услуг.")

        query = {"id": {"$in": ids}, "is_active": True}
        if category is not None:
            query["category"] = category
        if expected_laboratory_id is not None:
            query["laboratory_id"] = expected_laboratory_id
        selected = await self.db.service_prices.find(query, {"id": 1, "_id": 0}).to_list(len(ids) + 1)
        if len(selected) != len(ids) or {row["id"] for row in selected} != set(ids):
            raise HTTPException(409, "Список услуг изменился. Обновите прайс и повторите выбор.")

        # Do not leave an active package with a component missing from its price list.
        # The package itself may be part of the same explicit selection.
        dependency = await self.db.service_prices.find_one({
            "id": {"$nin": ids}, "is_active": True, "service_type": "complex",
            "components.service_id": {"$in": ids},
        }, {"service_name": 1, "_id": 0})
        if dependency:
            raise HTTPException(409, f"Одна из услуг входит в активный комплекс «{dependency.get('service_name', '')}». "
                                     "Сначала измените его состав или включите комплекс в выбор.")

        # No hard delete and no changes to treatment plans, appointments, accounting or specialties.
        result = await self.db.service_prices.update_many(
            query, {"$set": {"is_active": False, "updated_at": datetime.utcnow()}}
        )
        if expected_laboratory_id is not None and result.modified_count != len(ids):
            raise HTTPException(409, "Laboratory service changed; refresh before retrying")
        return {"deleted_count": result.modified_count, "requested_count": len(ids)}

    async def get_complex_summary(self, complex_price, components):
        """Retail sum of a complex's components from LIVE directory prices,
        plus the economy (sum - package price). Derived from data, not hardcoded."""
        total = 0.0
        for comp in components:
            doc = await self.db.service_prices.find_one({"id": comp.service_id})
            if not doc:
                continue
            unit = doc.get("price", 0) or 0
            total += float(unit) * comp.quantity
        package_price = float(complex_price)
        return {
            "sum_components": round(total, 2),
            "complex_price": package_price,
            "economy": round(total - package_price, 2),
        }

    async def _doctor_availability(self, doctor_id, date_str):
        """Doctor info + schedule window + booked times for a date."""
        doctor = await self.db.doctors.find_one({"id": doctor_id})
        if not doctor:
            return None
        try:
            day_of_week = datetime.strptime(date_str, "%Y-%m-%d").weekday()
        except ValueError:
            day_of_week = None
        sch = None
        if day_of_week is not None:
            from services.monthly_schedule import effective_doctor_schedule
            rows = await effective_doctor_schedule(self.db, doctor_id, date_str)
            sch = rows[0] if rows else None
        booked = await self.db.appointments.distinct("appointment_time", {
            "doctor_id": doctor_id,
            "appointment_date": date_str,
            "status": {"$nin": ["cancelled", "no_show"]},
        })
        # рабочие дни недели врача (из расписания) — для подсказки в календаре
        wk = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        work_days = await self.db.doctor_schedules.distinct("day_of_week", {
            "doctor_id": doctor_id, "is_active": True,
        })
        working_days = [wk[d] for d in sorted(work_days) if isinstance(d, int) and 0 <= d <= 6]
        return {
            "doctor_id": doctor_id,
            "doctor_name": doctor.get("full_name", ""),
            "has_schedule": bool(sch),
            "schedule_start": (sch or {}).get("start_time"),
            "schedule_end": (sch or {}).get("end_time"),
            "booked": booked or [],
            "working_days": working_days,
        }

    async def complex_specialists_availability(self, complex_id, date_str):
        """Candidate doctors per complex service and their availability for a date.

        Doctor is NOT fixed on a complex component: it is chosen in the конс-лист.
        For each component service this returns every doctor who can perform it
        (via get_specialists_for_service) plus that doctor's schedule window for
        the weekday and already-booked times. The receptionist picks a doctor
        first, then a free time."""
        doc = await self.db.service_prices.find_one({"id": complex_id})
        if not doc or doc.get("service_type") != "complex":
            raise HTTPException(status_code=404, detail="Комплексная услуга не найдена")

        services = []
        for comp in doc.get("components") or []:
            candidates = await self.get_specialists_for_service(comp.get("service_id"))
            doctors = []
            for cand in candidates:
                av = await self._doctor_availability(cand["id"], date_str)
                if av:
                    doctors.append(av)
            services.append({
                "service_id": comp.get("service_id"),
                "service_name": comp.get("service_name", ""),
                "quantity": comp.get("quantity", 1),
                "doctors": doctors,
            })
        # "весь комплекс одним специалистом": врачи, умеющие ВСЕ услуги комплекса
        # (пересечение кандидатов по каждой услуге), с расписанием/занятостью врача.
        sets = [ {d["doctor_id"] for d in svc.get("doctors") or []} for svc in services ]
        if services and all(sets) and len(services) > 1:
            common = set.intersection(*sets)
        else:
            common = sets[0] if sets else set()
        common_doctors = [av for av in (services[0].get("doctors") or []) if av["doctor_id"] in common] if services else []
        return {
            "complex_id": complex_id,
            "complex_name": doc.get("service_name"),
            "date": date_str,
            "services": services,
            "common_doctors": common_doctors,
        }

    async def complex_component_shares(self, complex_id):
        """Доли услуг комплекса для оплаты.

        k = цена_комплекса / сумма прайс-цен (по количеству).
        Доля каждой услуги = прайс × кол-во × k × (1 - скидка_услуги/100).
        Индивидуальная скидка на услугу уменьшает ТОЛЬКО её долю (цена комплекса
        как метка не меняется). Все значения производны от данных, без хардкода."""
        doc = await self.db.service_prices.find_one({"id": complex_id})
        if not doc or doc.get("service_type") != "complex":
            raise HTTPException(status_code=404, detail="Комплексная услуга не найдена")
        price = float(doc.get("price", 0) or 0)
        comps = doc.get("components") or []

        def default_of(c):
            return (c.get("price", 0) or 0) * (c.get("quantity", 1) or 1)

        sum_default = sum(default_of(c) for c in comps)
        k = (price / sum_default) if sum_default else 0.0

        out = []
        for c in comps:
            qty = c.get("quantity", 1) or 1
            default = (c.get("price", 0) or 0) * qty
            disc = (c.get("discount", 0) or 0) or 0
            share = default * k * (1 - disc / 100)
            out.append({
                "service_id": c.get("service_id"),
                "service_name": c.get("service_name", ""),
                "quantity": qty,
                "default_price": round(default, 2),
                "discount": disc,
                "share": round(share, 2),
            })
        return {
            "complex_id": doc["id"],
            "complex_name": doc.get("service_name"),
            "complex_price": price,
            "coefficient": k,
            "sum_default": round(sum_default, 2),
            "sum_shares": round(sum(x["share"] for x in out), 2),
            "components": out,
        }

    async def build_complex_plan_line(self, complex_id, quantity=1):
        """Build the SINGLE treatment-plan line for a complex service.

        The complex lands in a plan as one row (price -> total_price); the
        composition is embedded inside the line so salary/print/display can use
        it without re-querying. Rejects non-complex services."""
        doc = await self.db.service_prices.find_one({"id": complex_id})
        if not doc or doc.get("service_type") != "complex":
            raise HTTPException(status_code=400, detail="Комплексная услуга не найдена")
        qty = quantity or 1
        price = float(doc.get("price", 0) or 0)
        components = await self._validate_components(doc.get("components") or [], exclude_id=complex_id)
        return {
            "service_id": doc["id"],
            "service_name": doc.get("service_name"),
            "category": doc.get("category"),
            "price": price,
            "quantity": qty,
            "total_price": round(price * qty, 2),
            "is_complex": True,
            "components": [dict(c) for c in components],
        }

    async def get_specialists_for_service(self, service_id):
        """Doctors who can perform a service: either list the service among their
        provided services, or match the service's category by specialty.
        Used to suggest a specialist for a complex component."""
        service = await self.db.service_prices.find_one({"id": service_id})
        if not service:
            return []
        category = (service.get("category") or "").lower()
        doctors = await self.db.doctors.find({"is_active": True}).to_list(None)
        result = []
        for doc in doctors:
            services = doc.get("services") or []
            ids = [s.get("service_id") if isinstance(s, dict) else s for s in services]
            specs = doc.get("specialties") or ([doc["specialty"]] if doc.get("specialty") else [])
            by_service = service_id in ids
            by_specialty = bool(category and any((sp or "").lower() == category for sp in specs))
            if by_service or by_specialty:
                result.append({"id": doc.get("id"), "full_name": doc.get("full_name")})
        return result

    async def get_service_categories(self) -> dict:
        """Get all service categories"""
        categories = await self.db.service_prices.distinct("category", {"is_active": True, "category": {"$ne": None}})
        return {"categories": categories}
    
    async def get_lab_price_statistics(self) -> dict:
        """Get laboratory price statistics - total count and cost"""
        # A linked lab price may use any category, including the laboratory name
        # assigned by import. Explicit legacy lab categories are counted only
        # for rows with no association. Never fall back to the entire price list.
        lab_categories = ["Лаборатория", "Анализы", "Лабораторные исследования"]
        labs = await self.db.laboratories.find({"is_active": True}, {"_id": 0, "id": 1}).to_list(None)
        linked = [lab["id"] for lab in labs if lab.get("id")]
        filters = {"is_active": True, "$or": [
            {"laboratory_id": {"$in": linked}},
            {"laboratory_id": {"$in": [None, ""]}, "category": {"$in": lab_categories}},
        ]}
        lab_services = await self.db.service_prices.find(filters).to_list(None)

        total_count = len(lab_services)
        total_cost = sum(service.get("price", 0) for service in lab_services)
        
        # Группировка по категориям
        categories_stats = {}
        for service in lab_services:
            category = service.get("category", "Без категории")
            if category not in categories_stats:
                categories_stats[category] = {
                    "count": 0,
                    "total_cost": 0,
                    "services": []
                }
            categories_stats[category]["count"] += 1
            categories_stats[category]["total_cost"] += service.get("price", 0)
            categories_stats[category]["services"].append({
                "name": service.get("service_name"),
                "price": service.get("price", 0)
            })
        
        # Преобразуем услуги в простые dict без MongoDB ObjectId
        services_list = []
        for service in lab_services:
            services_list.append({
                "id": service.get("id"),
                "service_name": service.get("service_name"),
                "category": service.get("category"),
                "price": service.get("price", 0),
                "unit": service.get("unit", "процедура")
            })
        
        return {
            "total_count": total_count,
            "total_cost": total_cost,
            "categories": categories_stats,
            "services": services_list
        }
