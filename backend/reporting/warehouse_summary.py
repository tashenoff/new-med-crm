"""Strict aggregate-only warehouse snapshot. No patient, employee or price fields."""
from typing import Literal
from pydantic import StrictInt, StrictStr, model_validator
from datetime import date
from .contract import ClosedModel, Scope

PATH = "/api/reporting/warehouse/summary"
SCOPE = "warehouse.summary.read"
PERMISSION = "warehouse_view"
MAX_RESPONSE_BYTES = 4096


class WarehouseSummary(ClosedModel):
    metric: Literal["warehouse_stock_summary"]
    as_of_date: StrictStr
    location_count: StrictInt
    active_material_count: StrictInt
    stocked_positions: StrictInt
    shortage_positions: StrictInt
    expired_lot_positions: StrictInt
    expiring_30d_lot_positions: StrictInt
    data_source: Literal["crm_api"]

    @model_validator(mode="after")
    def validate_snapshot(self):
        if date.fromisoformat(self.as_of_date).isoformat() != self.as_of_date:
            raise ValueError("invalid date")
        for value in (self.location_count, self.active_material_count, self.stocked_positions,
                      self.shortage_positions, self.expired_lot_positions, self.expiring_30d_lot_positions):
            if not 0 <= value <= 1_000_000:
                raise ValueError("invalid count")
        return self


class WarehouseSummaryEnvelope(ClosedModel):
    scope: Scope
    report: WarehouseSummary
