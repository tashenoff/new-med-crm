"""Resolve patients linked to the chosen physician or physician specialty.

Clinical links are live visits, non-archived consultation sheets and treatment
plans. A cancelled/no-show booking or an archived estimate alone is not a link.
Both selections must match the same physician before patient IDs are collected.
"""
import re

from bson import ObjectId

from services.consultation_archive import ACTIVE_CONSULTATION_PLAN


def identity_variants(values):
    """Consistently support UUID/string IDs and old MongoDB ObjectIds."""
    identities = set()
    for value in values:
        if isinstance(value, (str, ObjectId)) and str(value):
            identities.add(str(value))
            if ObjectId.is_valid(str(value)):
                identities.add(ObjectId(str(value)))
    return list(identities)


async def patient_doctor_condition(db, doctor_id=None, specialty=None):
    physician_conditions = []
    if doctor_id:
        aliases = identity_variants([doctor_id])
        physician_conditions.append({"$or": [
            {"id": {"$in": aliases}},
            {"_id": {"$in": aliases}},
        ]})
    if specialty:
        # Match a name, never interpret user-entered regex metacharacters.
        exact = {"$regex": r"^\s*" + re.escape(specialty.strip()) + r"\s*$",
                 "$options": "i"}
        physician_conditions.append({"$or": [
            {"specialty": exact}, {"specialties": exact},
        ]})

    query = {"$and": physician_conditions}
    doctor_ids = set()
    async for doctor in db.doctors.find(query, {"id": 1}):
        doctor_ids.update(identity_variants([doctor.get("id"), doctor.get("_id")]))
    if not doctor_ids:
        return {"id": {"$in": []}}

    doctor_match = {"$in": list(doctor_ids)}
    links = (
        (db.appointments, {"doctor_id": doctor_match,
                           "status": {"$nin": ["cancelled", "no_show"]}}),
        (db.consultation_sheets, {"doctor_id": doctor_match, "archived_at": None}),
        (db.treatment_plans, {"assigned_doctor_id": doctor_match,
                              **ACTIVE_CONSULTATION_PLAN}),
    )
    patient_ids = set()
    for collection, conditions in links:
        patient_ids.update(identity_variants(await collection.distinct("patient_id", conditions)))
    aliases = list(patient_ids)
    return {"$or": [{"id": {"$in": aliases}}, {"_id": {"$in": aliases}}]}
