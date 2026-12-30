"""Closed, transport-safe models for reviewed warehouse and marketplace tools."""
from dataclasses import dataclass
from typing import Annotated, Literal
from pydantic import Field, StrictInt, StrictStr, StrictBool, StringConstraints
from .catalog_mutations import Closed, Name, Identifier

# Decimal strings preserve physical quantities and accounting precision.
Quantity = Annotated[StrictStr, StringConstraints(pattern=r"^[0-9]{1,13}(\.[0-9]{1,9})?$", max_length=23)]
Date = Annotated[StrictStr, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Note = Annotated[StrictStr, StringConstraints(strip_whitespace=True, max_length=300)]
UUIDText = Annotated[StrictStr, StringConstraints(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]

class Empty(Closed):
    pass

class Confirmed(Closed):
    operation_id: UUIDText
    confirmed: Literal[True]

class Transition(Confirmed):
    action: Literal["connect_empty","prepare","cancel_preparation","activate","pause","resume"]
    revision: Annotated[StrictInt, Field(ge=0)]
    reconciled: StrictBool = False

class MaterialLine(Closed):
    material_id: Identifier
    quantity: Quantity

class LotLine(MaterialLine):
    purchase_price: Quantity
    purchase_unit: Name | None = None
    pack_size: Quantity = "1"
    batch: Note | None = None
    expiry: Date | None = None

class CountLine(MaterialLine):
    expected_quantity: Quantity
    purchase_price: Quantity | None = None
    batch: Note | None = None
    expiry: Date | None = None

class WriteoffLine(MaterialLine):
    lot_id: Identifier | None = None

class AtLocation(Closed):
    location_id: Identifier
    comment: Note | None = None

class Receipt(AtLocation):
    kind: Literal["receipt"]
    supplier_id: Identifier
    date: Date | None = None
    lines: list[LotLine] = Field(min_length=1,max_length=100)

class Opening(AtLocation):
    kind: Literal["opening"]
    # A zero count may use purchase_price "0".
    comment: Name
    lines: list[LotLine] = Field(min_length=1,max_length=100)

class Inventory(AtLocation):
    kind: Literal["inventory"]
    lines: list[CountLine] = Field(min_length=1,max_length=100)

class Transfer(AtLocation):
    kind: Literal["transfer"]
    target_location_id: Identifier
    lines: list[MaterialLine] = Field(min_length=1,max_length=100)

class Writeoff(AtLocation):
    kind: Literal["writeoff"]
    reason: Name
    employee: Note | None = None
    lines: list[WriteoffLine] = Field(min_length=1,max_length=100)

class Physical(Confirmed):
    command: Annotated[Receipt | Opening | Inventory | Transfer | Writeoff, Field(discriminator="kind")]

class Location(Closed):
    kind: Literal["location"]
    name: Name
    room_id: Identifier | None = None

class Supplier(Closed):
    kind: Literal["supplier"]
    name: Name
    contact: Note | None = None

class Unit(Closed):
    kind: Literal["unit"]
    name: Name

class Configure(Confirmed):
    command: Annotated[Location | Supplier | Unit, Field(discriminator="kind")]

class Reverse(Confirmed):
    location_id: Identifier
    original_id: Annotated[StrictInt, Field(ge=1)]
    comment: Name

class Restore(Confirmed):
    id: Identifier

@dataclass(frozen=True)
class Workflow:
    tool: str
    action_kind: str
    model: type[Closed]
    description: str
    @property
    def schema(self):
        return self.model.model_json_schema()

MARKETPLACE_READ = Workflow("read_marketplace", "read", Empty,
    "Read the Warehouse 2.0 Marketplace state, revision, pending legacy counts and whether direct connection is safe. Works even while the warehouse is paused.")
MARKETPLACE_CHANGE = Workflow("change_warehouse_module", "transition", Transition,
    "Change only Warehouse 2.0 lifecycle. Read read_marketplace first and use its exact revision. connect_empty only when can_connect_directly; resume if paused; prepare for legacy data; activate requires reconciled=true after verified opening counts. Pause stops writes. Ask the operator to confirm this exact transition; confirmed=true. No grant changes. Reuse a UUID operation_id for retries.")
PHYSICAL = Workflow("record_warehouse_operation", "inventory", Physical,
    "Record a real warehouse journal operation: receipt, opening balance, inventory physical count, transfer or writeoff. First read warehouse positions and IDs. All quantities and prices are decimal strings in the material base unit (receipt/opening use purchase units and pack_size; purchase_price per purchase unit). Inventory quantity is the actual counted balance, expected_quantity is the last observed balance; a positive variance requires purchase_price. Read again on conflict. Opening requires a reason; writeoff reason must be from the warehouse state, not clinical consumption. Review the exact counts and confirm before posting; reuse one UUID operation_id. No direct balance edits.")
CONFIGURE = Workflow("configure_warehouse", "create", Configure,
    "Create one warehouse location (optionally linked to an existing room), supplier or unit. Read existing warehouse first, obtain confirmation, reuse one UUID operation_id. No direct ledger edits.")
REVERSE = Workflow("reverse_warehouse_writeoff", "reverse", Reverse,
    "Reverse one recorded writeoff using its journal event ID and location; requires reason and confirmed=true. The original remains in the journal. Clinical consumption is handled in HMS, not here. Reuse one UUID operation_id.")
RESTORE = Workflow("restore_warehouse_material", "edit", Restore,
    "Restore a previously archived material by ID (does not change stock). Confirm and reuse one UUID operation_id.")
