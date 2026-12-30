"""Reviewed non-generic MCP mutation targets. Transport-safe, no database import."""
from dataclasses import dataclass
from typing import Annotated, Literal
from types import MappingProxyType
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, StringConstraints, model_validator

Name = Annotated[StrictStr, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Text = Annotated[StrictStr, StringConstraints(max_length=2000)]
Identifier = Annotated[StrictStr, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Money = Annotated[float, Field(strict=True, ge=0, le=1_000_000_000, allow_inf_nan=False)]
Percent = Annotated[float, Field(strict=True, ge=0, le=100, allow_inf_nan=False)]


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Named(Closed):
    name: Name | None = None
    description: Text | None = None


class LaboratoryFields(Named):
    address: Text | None = None
    phone: Text | None = None
    email: Text | None = None
    contact_person: Text | None = None


class PaymentTypeFields(Named):
    commission_rate: Percent | None = None


class RoomFields(Named):
    number: Identifier | None = None
    equipment: list[Name] | None = Field(None, max_length=100)


class Component(Closed):
    service_id: Identifier
    quantity: Annotated[StrictInt, Field(ge=1, le=1000)] = 1
    discount: Percent = 0
    doctor_id: Identifier | None = None


class PriceFields(Closed):
    service_name: Name | None = None
    service_name_kz: Text | None = None
    service_code: Text | None = None
    barcode: Text | None = None
    category: Name | None = None
    price: Money | None = None
    unit: Name | None = None
    description: Text | None = None
    payment_type: Text | None = None
    disable_discount: StrictBool | None = None
    require_medical_history: StrictBool | None = None
    show_in_online_booking: StrictBool | None = None
    service_type: Literal["regular", "complex"] | None = None
    components: list[Component] | None = Field(None, max_length=100)
    laboratory_id: Identifier | None = None


class LabPriceFields(Closed):
    service_name: Name | None = None
    service_name_kz: Text | None = None
    service_code: Text | None = None
    barcode: Text | None = None
    category: Name | None = None
    price: Money | None = None
    unit: Name | None = None
    description: Text | None = None
    disable_discount: StrictBool | None = None
    require_medical_history: StrictBool | None = None


class DoctorRateFields(Closed):
    """Only compensation settings, never personal data or service eligibility."""
    payment_type: Literal["percentage", "fixed", "hybrid", "monthly"] | None = None
    payment_value: Money | None = None
    currency: Literal["KZT"] | None = None
    hybrid_percentage_value: Percent | None = None
    consultation_compensation_mode: Literal["none", "inherit", "separate"] | None = None
    consultation_payment_type: Literal["percentage", "fixed", "hybrid"] | None = None
    consultation_payment_value: Money | None = None
    consultation_currency: Literal["KZT"] | None = None
    consultation_hybrid_percentage_value: Percent | None = None

    @model_validator(mode="after")
    def explicit_tariff(self):
        for prefix in ("", "consultation_"):
            kind = getattr(self, prefix + "payment_type")
            value = getattr(self, prefix + "payment_value")
            percent = getattr(self, prefix + "hybrid_percentage_value")
            if kind is not None and value is None:
                raise ValueError("Changing tariff type requires an explicit value")
            if kind == "percentage" and value > 100:
                raise ValueError("Percentage must be between 0 and 100")
            if kind == "hybrid" and percent is None:
                raise ValueError("Hybrid tariff requires an explicit percentage")
        if self.consultation_compensation_mode == "separate" and (
            self.consultation_payment_type is None or self.consultation_payment_value is None
        ):
            raise ValueError("Separate consultation requires explicit type and value")
        return self


@dataclass(frozen=True)
class Target:
    route: str
    collection: str
    model: type[BaseModel]
    required_create: tuple[str, ...]
    lab_price: bool = False


LAB_TARGETS = MappingProxyType({
    "laboratory": Target("/api/laboratories", "laboratories", LaboratoryFields, ("name",)),
    "laboratory_service": Target("/api/laboratories/{laboratory_id}/services", "service_prices", LabPriceFields, ("service_name", "price"), True),
})
PRICE_TARGETS = MappingProxyType({
    "price": Target("/api/service-prices", "service_prices", PriceFields, ("service_name", "price")),
})
DIRECTORY_TARGETS = MappingProxyType({
    "category": Target("/api/service-categories", "service_categories", Named, ("name",)),
    "specialty": Target("/api/specialties", "specialties", Named, ("name",)),
    "payment_type": Target("/api/payment-types", "payment_types", PaymentTypeFields, ("name",)),
})
DOCTOR_RATE_TARGETS = MappingProxyType({
    "doctor_rate": Target("/api/doctors", "doctors", DoctorRateFields, ()),
})
class WarehouseThresholdFields(Closed):
    warehouse_name: Name
    min_stock: Money = 0

class MaterialFields(Closed):
    name: Name | None = None
    unit: Name | None = None
    barcode: Text | None = None
    material_type: Name | None = None
    is_product: StrictBool | None = None
    warehouses: list[WarehouseThresholdFields] | None = Field(None, max_length=100)

MATERIAL_TARGETS = MappingProxyType({
    "material": Target("/api/materials", "materials", MaterialFields, ("name", "unit")),
})

ROOM_TARGETS = MappingProxyType({
    "room": Target("/api/rooms", "rooms", RoomFields, ("name",)),
})


@dataclass(frozen=True)
class Mutation:
    tool: str
    operation: Literal["create", "edit", "delete"]
    targets: dict[str, Target]
    confirm_required: bool = False

    @property
    def description(self):
        if self.confirm_required:
            return ("Update one existing doctor compensation tariff. Resource doctor_rate, exact doctor id, confirmed=true. Main payment_type percentage/fixed/hybrid/monthly; payment_value is percent, KZT per completed occurrence, or monthly KZT respectively. Hybrid requires hybrid_percentage_value. Consultation mode none/inherit/separate; separate requires explicit consultation tariff. Does not change service assignments or historical accounting events. Read rates first, only change explicitly authorized settings, use one UUID operation_id per action.")
        if set(self.targets) == {"material"}:
            return (f"{self.operation.capitalize()} one warehouse material catalog entry (resource=material). "
                    "Create requires name and unit; fields include barcode, material_type, is_product and "
                    "warehouses=[{warehouse_name, min_stock}]. Never set balance or inventory directly. "
                    "Archive only with confirmed=true and zero remaining stock; restore via restore_warehouse_material. "
                    "Use the exact material id for edits/archive and reuse one UUID operation_id on retry.")
        details = "; ".join(f"{key}: fields {', '.join(target.model.model_fields)}"
                            for key, target in self.targets.items())
        return (f"{self.operation.capitalize()} one explicitly selected clinic catalog record. Resources: {details}. "
                "Laboratory service requires laboratory_id; server resolves the lab linkage. "
                "Delete requires confirmed=true and deactivates only the selected record; no cascade or bulk selection. "
                "Only call when the requested change is authorized. Generate a UUID operation_id once per action and reuse it for retries.")

    @property
    def schema(self):
        props = {"resource": {"type": "string", "enum": list(self.targets)},
                 "id": {"type": "string", "minLength": 1, "maxLength": 200},
                 "laboratory_id": {"type": "string", "minLength": 1, "maxLength": 200},
                 "operation_id": {"type": "string", "format": "uuid"}}
        required = ["resource", "operation_id"]
        if self.operation != "create":
            required.append("id")
        definitions, choices = {}, []
        if self.operation == "delete" or self.confirm_required:
            props["confirmed"] = {"const": True, "type": "boolean"}
            required.append("confirmed")
        if self.operation != "delete":
            for key, target in self.targets.items():
                schema = target.model.model_json_schema()
                definitions.update(schema.pop("$defs", {}))
                if self.operation == "create":
                    schema["required"] = list(target.required_create)
                choices.append(schema)
            props["data"] = {"type": "object", "anyOf": choices}
            required.append("data")
        result = {"type": "object", "additionalProperties": False, "properties": props, "required": required}
        if definitions:
            result["$defs"] = definitions
        return result
