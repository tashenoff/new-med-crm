"""Reviewed non-generic MCP mutation targets. Transport-safe, no database import."""
from dataclasses import dataclass
from typing import Annotated, Literal
from types import MappingProxyType
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, StringConstraints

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
ROOM_TARGETS = MappingProxyType({
    "room": Target("/api/rooms", "rooms", RoomFields, ("name",)),
})


@dataclass(frozen=True)
class Mutation:
    tool: str
    operation: Literal["create", "edit", "delete"]
    targets: dict[str, Target]

    @property
    def description(self):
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
        if self.operation == "delete":
            props["confirmed"] = {"const": True, "type": "boolean"}
            required.append("confirmed")
        else:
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
