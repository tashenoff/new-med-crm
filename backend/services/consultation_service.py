from typing import List, Optional
from copy import deepcopy
from datetime import datetime
import json
import os
from bson import ObjectId
from fastapi import HTTPException
from models.consultation import ConsultationSheet, ConsultationSheetCreate, ConsultationSheetUpdate, ICD10Code
from database import get_database
from services.consultation_archive import ACTIVE_CONSULTATION_PLAN
from services.accounting_ledger_service import assign_ledger_identities, reject_ledger_writer, COMPLETED_PAID_POLICY, AUTO_COMPLETION_POLICY, snapshot_analysis_catalogs


class ConsultationService:
    def __init__(self):
        self.db = get_database()
        self.collection = self.db.consultation_sheets
        self.icd10_codes = self._load_icd10_codes()
    
    def _load_icd10_codes(self) -> List[ICD10Code]:
        """Загрузить справочник МКБ-10"""
        try:
            icd10_path = os.path.join(os.path.dirname(__file__), '..', 'data', 'icd10_codes.json')
            with open(icd10_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return [ICD10Code(**item) for item in data]
        except Exception as e:
            print(f"Error loading ICD-10 codes: {e}")
            return []
    
    def search_icd10_codes(self, query: str) -> List[ICD10Code]:
        """Поиск кодов МКБ-10 по запросу"""
        query = query.lower()
        results = []
        
        for code in self.icd10_codes:
            if query in code.code.lower() or query in code.name.lower():
                results.append(code)
                if len(results) >= 20:  # Ограничение результатов
                    break
        
        return results
    
    def get_icd10_code(self, code: str) -> Optional[ICD10Code]:
        """Получить код МКБ-10 по коду"""
        for icd_code in self.icd10_codes:
            if icd_code.code == code:
                return icd_code
        return None
    
    async def _find_doctor_by_id(self, doctor_id: str):
        """Найти врача по ID (поддержка разных форматов идентификаторов)"""
        if not doctor_id:
            return None
        
        # Сначала ищем по полю id
        doctor = await self.db.doctors.find_one({"id": doctor_id})
        if doctor:
            return doctor
        
        # Затем ищем по _id как строке
        doctor = await self.db.doctors.find_one({"_id": doctor_id})
        if doctor:
            return doctor
        
        # Пробуем искать по _id как ObjectId
        try:
            doctor = await self.db.doctors.find_one({"_id": ObjectId(doctor_id)})
            if doctor:
                return doctor
        except:
            pass
        
        return None
    
    async def create_consultation_sheet(
        self, 
        data: ConsultationSheetCreate, 
        user_id: str, 
        user_name: str
    ) -> ConsultationSheet:
        """Создать консультационный лист"""
        # Получить имя врача (с поддержкой разных форматов ID)
        doctor = await self._find_doctor_by_id(data.doctor_id)
        doctor_name = doctor.get("full_name", "Неизвестный врач") if doctor else "Неизвестный врач"
        
        consultation_sheet = ConsultationSheet(
            patient_id=data.patient_id,
            doctor_id=data.doctor_id,
            doctor_name=doctor_name,
            complaints=data.complaints,
            anamnesis=data.anamnesis,
            anamnesis_morbi=data.anamnesis_morbi,
            anamnesis_vitae=data.anamnesis_vitae,
            local_status=data.local_status,
            examination=data.examination,
            icd10_codes=data.icd10_codes,
            diagnosis=data.diagnosis,
            recommendations=data.recommendations,
            treatment_services=data.treatment_services,
            treatment=data.treatment,
            notes=data.notes,
            created_by=user_id,
            created_by_name=user_name
        )
        
        sheet_dict = consultation_sheet.dict()
        await self.collection.insert_one(sheet_dict)
        
        # Автоматическое создание плана лечения если назначены услуги
        if data.treatment_services and len(data.treatment_services) > 0:
            await self._create_treatment_plan_from_consultation(
                consultation_sheet, 
                user_id, 
                user_name
            )
        
        return consultation_sheet
    
    async def get_consultation_sheet(self, sheet_id: str) -> Optional[ConsultationSheet]:
        """Получить консультационный лист по ID"""
        sheet_data = await self.collection.find_one({"id": sheet_id})
        if sheet_data:
            archived = await self.db.treatment_plans.find_one({
                "consultation_sheet_id": sheet_id, "patient_id": sheet_data["patient_id"],
                "consultation_archived_at": {"$type": "date"},
            }, {"_id": 0, "consultation_archived_at": 1})
            values = {**sheet_data}
            if archived and archived.get("consultation_archived_at") is not None:
                values["archived_at"] = archived["consultation_archived_at"]
            return ConsultationSheet(**values)
        return None
    
    async def get_patient_consultation_sheets(self, patient_id: str) -> List[ConsultationSheet]:
        """Получить все консультационные листы пациента"""
        sheets = []
        cursor = self.collection.find({"patient_id": patient_id}).sort("created_at", -1)
        async for sheet_data in cursor:
            sheets.append(sheet_data)
        return await self._with_archive_state(sheets)

    async def _with_archive_state(self, sheets):
        if not sheets:
            return []
        archived = {}
        # One batched read, with an exact (patient, sheet) link and no treatment data.
        query = {"consultation_sheet_id": {"$in": [sheet["id"] for sheet in sheets]},
                 "consultation_archived_at": {"$type": "date"}}
        async for plan in self.db.treatment_plans.find(query,
                {"_id": 0, "patient_id": 1, "consultation_sheet_id": 1, "consultation_archived_at": 1}):
            archived[(plan["patient_id"], plan["consultation_sheet_id"])] = plan["consultation_archived_at"]
        return [ConsultationSheet(**{**sheet, "archived_at":
                    sheet.get("archived_at") or archived.get((sheet["patient_id"], sheet["id"]))})
                for sheet in sheets]
    
    async def update_consultation_sheet(
        self, 
        sheet_id: str, 
        data: ConsultationSheetUpdate,
        user_id: str = None,
        user_name: str = None
    ) -> Optional[ConsultationSheet]:
        """Обновить консультационный лист"""
        # Получаем текущий консультационный лист для сравнения
        existing_sheet = await self.get_consultation_sheet(sheet_id)
        if not existing_sheet:
            return None
        if existing_sheet.archived_at is not None:
            raise HTTPException(409, "Консультация в архиве.")
        update_data = {k: v for k, v in data.dict().items() if v is not None}
        existing_data = existing_sheet.dict()
        # The UI sends the whole form. Only actual financial/doctor changes
        # must pass the ledger lock; ordinary clinical notes remain editable.
        for key in ("doctor_id", "treatment_services"):
            if key in update_data and update_data[key] == existing_data.get(key):
                del update_data[key]
        linked_plan = await self.db.treatment_plans.find_one({"consultation_sheet_id": sheet_id})
        if linked_plan and any(key in update_data for key in ("doctor_id", "treatment_services")):
            reject_ledger_writer(linked_plan)

        if update_data:
            update_data["updated_at"] = datetime.utcnow()
            
            # Если обновляется doctor_id, обновить и doctor_name (с поддержкой разных форматов ID)
            if "doctor_id" in update_data:
                doctor = await self._find_doctor_by_id(update_data["doctor_id"])
                if doctor:
                    update_data["doctor_name"] = doctor.get("full_name", "Неизвестный врач")
            
            result = await self.collection.update_one(
                {"id": sheet_id, "archived_at": None, "updated_at": existing_sheet.updated_at},
                {"$set": update_data}
            )
            if not result.matched_count:
                raise HTTPException(409, "Консультация изменилась. Обновите карточку.")
            
            # Если обновлены услуги, обновить план лечения
            if "treatment_services" in update_data and update_data["treatment_services"]:
                updated_sheet = await self.get_consultation_sheet(sheet_id)
                if updated_sheet:
                    await self._update_treatment_plan_from_consultation(
                        updated_sheet,
                        user_id or existing_sheet.created_by,
                        user_name or existing_sheet.created_by_name
                    )
        
        return await self.get_consultation_sheet(sheet_id)
    
    async def delete_consultation_sheet(self, sheet_id: str) -> bool:
        """Удалить консультационный лист"""
        linked_plan = await self.db.treatment_plans.find_one({"consultation_sheet_id": sheet_id})
        if linked_plan:
            reject_ledger_writer(linked_plan)
        result = await self.collection.delete_one({"id": sheet_id, "archived_at": None})
        return result.deleted_count > 0
    
    async def _create_treatment_plan_from_consultation(
        self,
        consultation: ConsultationSheet,
        user_id: str,
        user_name: str
    ):
        """Создать план лечения на основе консультации"""
        from models.treatment_plan import TreatmentPlan
        from datetime import datetime
        import uuid
        
        # Подготовить услуги для плана лечения
        services = []
        total_cost = 0.0
        
        for ts in consultation.treatment_services:
            service = {
                "service_id": ts.service_id,
                "service_name": ts.service_name,
                "category": ts.category if hasattr(ts, 'category') and ts.category else None,  # Категория из прайса
                "quantity_total": ts.quantity,
                "quantity_completed": 0,
                "price_per_unit": ts.price_per_unit,
                "total_price": ts.total_price,
                "status": "pending",
                "payment_status": "unpaid"
            }
            
            if getattr(ts, 'unit', None) == 'зуб':
                service.update(unit=ts.unit, teeth_numbers=list(ts.teeth_numbers), discount=ts.discount)

            # Копировать данные о курсе если есть
            if hasattr(ts, 'is_course') and ts.is_course:
                service["is_course"] = ts.is_course
                if hasattr(ts, 'quantity_total'):
                    service["quantity_total"] = ts.quantity_total
                if hasattr(ts, 'quantity_completed'):
                    service["quantity_completed"] = ts.quantity_completed
                if hasattr(ts, 'course_duration_days'):
                    service["course_duration_days"] = ts.course_duration_days
                if hasattr(ts, 'course_frequency_per_day'):
                    service["course_frequency_per_day"] = ts.course_frequency_per_day
                if hasattr(ts, 'sessions'):
                    service["sessions"] = ts.sessions
                if hasattr(ts, 'payment_type'):
                    service["payment_type"] = ts.payment_type
            else:
                service["is_course"] = False

            # Комплексная услуга: сохраняем состав в строке плана (для зарплаты/печати)
            service["is_complex"] = bool(getattr(ts, 'is_complex', False))
            if service["is_complex"]:
                from services.treatment_plan_service import TreatmentPlanService
                service["components"] = getattr(ts, 'components', None) or []
                await TreatmentPlanService(self.db)._prepare_new_complex_row(service)

            services.append(service)
            total_cost += ts.total_price
        
        # Создать план лечения
        await snapshot_analysis_catalogs(self.db, services)
        treatment_plan = TreatmentPlan(
            compensation_policy=COMPLETED_PAID_POLICY,
            payment_completion_policy=AUTO_COMPLETION_POLICY,
            id=str(uuid.uuid4()),
            patient_id=consultation.patient_id,
            title=f"План лечения от {consultation.consultation_date.strftime('%d.%m.%Y')}",
            description=f"Назначен врачом {consultation.doctor_name}",
            services=services,
            total_cost=total_cost,
            status="approved",
            created_by=user_id,
            created_by_name=user_name,
            assigned_doctor_id=consultation.doctor_id,
            doctor_name=consultation.doctor_name,  # Имя врача для отчётов
            notes=consultation.recommendations or "",
            payment_status="unpaid",
            paid_amount=0.0,
            payment_date=None,
            execution_status="pending",
            started_at=None,
            completed_at=None,
            appointment_ids=[],
            consultation_sheet_id=consultation.id,  # Сохраняем ссылку на консультацию
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        
        # Сохранить в базу
        plan_dict = treatment_plan.dict()
        assign_ledger_identities(plan_dict["services"])
        await self.db.treatment_plans.insert_one(plan_dict)
        from services.treatment_plan_service import TreatmentPlanService
        await TreatmentPlanService(self.db).replay_appointment_deposits(consultation.patient_id)
    
    async def _update_treatment_plan_from_consultation(
        self,
        consultation: ConsultationSheet,
        user_id: str,
        user_name: str
    ):
        """Обновить план лечения на основе консультации или создать новый"""
        from datetime import datetime
        import uuid
        
        existing_plan = await self.db.treatment_plans.find_one({
            "consultation_sheet_id": consultation.id
        })
        if existing_plan:
            reject_ledger_writer(existing_plan)
        if existing_plan:
            incoming_ids = {service.service_id for service in consultation.treatment_services}
            for previous in existing_plan.get("services", []):
                if (previous.get("is_complex") and previous.get("service_id") not in incoming_ids
                        and any(component.get("paid") for component in previous.get("components", []))):
                    raise HTTPException(status_code=400, detail="Cannot remove paid complex service")
        
        # Подготовить услуги для плана лечения
        services = []
        total_cost = 0.0
        
        for ts in consultation.treatment_services:
            service = {
                "service_id": ts.service_id,
                "service_name": ts.service_name,
                "category": ts.category if hasattr(ts, 'category') and ts.category else None,  # Категория из прайса
                "quantity_total": ts.quantity,
                "quantity_completed": 0,
                "price_per_unit": ts.price_per_unit,
                "total_price": ts.total_price,
                "status": "pending",
                "payment_status": "unpaid"
            }
            
            # Если услуга уже есть в существующем плане - сохранить её статус
            if existing_plan:
                for existing_service in existing_plan.get("services", []):
                    if existing_service.get("service_id") == ts.service_id:
                        for key in ("service_row_id", "occurrence_ids"):
                            # Unpaid dental edits may change the number of billable occurrences.
                            if (key == 'occurrence_ids' and getattr(ts, 'unit', None) == 'зуб'
                                    and len(existing_service.get(key, [])) != ts.quantity):
                                continue
                            if key in existing_service:
                                service[key] = existing_service[key]
                        service["quantity_completed"] = existing_service.get("quantity_completed", 0)
                        service["status"] = existing_service.get("status", "pending")
                        service["payment_status"] = existing_service.get("payment_status", "unpaid")
                        break
            
            if getattr(ts, 'unit', None) == 'зуб':
                service.update(unit=ts.unit, teeth_numbers=list(ts.teeth_numbers), discount=ts.discount)

            # Копировать данные о курсе если есть
            if hasattr(ts, 'is_course') and ts.is_course:
                service["is_course"] = ts.is_course
                if hasattr(ts, 'quantity_total'):
                    service["quantity_total"] = ts.quantity_total
                if hasattr(ts, 'quantity_completed'):
                    service["quantity_completed"] = ts.quantity_completed
                if hasattr(ts, 'course_duration_days'):
                    service["course_duration_days"] = ts.course_duration_days
                if hasattr(ts, 'course_frequency_per_day'):
                    service["course_frequency_per_day"] = ts.course_frequency_per_day
                if hasattr(ts, 'sessions'):
                    service["sessions"] = ts.sessions
                if hasattr(ts, 'payment_type'):
                    service["payment_type"] = ts.payment_type
            else:
                service["is_course"] = False

            # Комплексная услуга: сохраняем состав в строке плана (для зарплаты/печати)
            service["is_complex"] = bool(getattr(ts, 'is_complex', False))
            if service["is_complex"]:
                service["components"] = getattr(ts, 'components', None) or []

            if existing_plan:
                previous = next((row for row in existing_plan.get("services", [])
                                 if row.get("service_id") == ts.service_id), None)
                if previous and previous.get("is_complex"):
                    # Keep nested legacy components separate from the original CAS snapshot.
                    service = {**service, **deepcopy(previous)}

            if service.get("is_complex") and not (existing_plan and previous and previous.get("is_complex")):
                from services.treatment_plan_service import TreatmentPlanService
                await TreatmentPlanService(self.db)._prepare_new_complex_row(service)

            services.append(service)
            total_cost += service["total_price"]
        
        if not existing_plan or existing_plan.get("compensation_policy") == COMPLETED_PAID_POLICY:
            await snapshot_analysis_catalogs(self.db, services)
        if existing_plan:
            # Обновляем существующий план лечения
            assign_ledger_identities(services)
            result = await self.db.treatment_plans.update_one(
                {"id": existing_plan["id"], "services": existing_plan.get("services"),
                 "accounting_events.0": {"$exists": False}, **ACTIVE_CONSULTATION_PLAN,
                 "updated_at": existing_plan.get("updated_at")},
                {"$set": {
                    "services": services,
                    "total_cost": total_cost,
                    "notes": consultation.recommendations or "",
                    "updated_at": datetime.utcnow()
                }}
            )
            if not result.matched_count:
                raise HTTPException(status_code=409, detail="Concurrent plan update; retry consultation edit")
        else:
            # Создаём новый план лечения
            from models.treatment_plan import TreatmentPlan
            
            treatment_plan = TreatmentPlan(
                compensation_policy=COMPLETED_PAID_POLICY,
                payment_completion_policy=AUTO_COMPLETION_POLICY,
                id=str(uuid.uuid4()),
                patient_id=consultation.patient_id,
                title=f"План лечения от {consultation.consultation_date.strftime('%d.%m.%Y')}",
                description=f"Назначен врачом {consultation.doctor_name}",
                services=services,
                total_cost=total_cost,
                status="approved",
                created_by=user_id,
                created_by_name=user_name,
                assigned_doctor_id=consultation.doctor_id,
                doctor_name=consultation.doctor_name,  # Имя врача для отчётов
                notes=consultation.recommendations or "",
                payment_status="unpaid",
                paid_amount=0.0,
                payment_date=None,
                execution_status="pending",
                started_at=None,
                completed_at=None,
                appointment_ids=[],
                consultation_sheet_id=consultation.id,  # Сохраняем ссылку на консультацию
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow()
            )
            
            plan_dict = treatment_plan.dict()
            assign_ledger_identities(plan_dict["services"])
            await self.db.treatment_plans.insert_one(plan_dict)

        from services.treatment_plan_service import TreatmentPlanService
        await TreatmentPlanService(self.db).replay_appointment_deposits(consultation.patient_id)


consultation_service = ConsultationService()
