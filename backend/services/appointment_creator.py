"""Write-once appointment provenance; unknown histories are never guessed."""
from models.auth import UserRole


def creator_fields(user):
    role = getattr(user, "role", None)
    if role == UserRole.PATIENT:
        return {"created_by": None, "created_by_role": "patient", "creation_source": "self_booking"}
    identity = getattr(user, "id", None)
    if isinstance(identity, str) and identity:
        return {"created_by": identity, "created_by_role": getattr(role, "value", role), "creation_source": "staff"}
    return {"created_by": None, "created_by_role": None, "creation_source": "unknown"}


def hide_creator_for_patient(appointment, user):
    if user.role == UserRole.PATIENT:
        appointment = {**appointment, "created_by": None, "created_by_role": None}
    return appointment
