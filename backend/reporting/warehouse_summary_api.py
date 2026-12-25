"""Bounded warehouse summary; authorized independently of financial reports."""
from decimal import Decimal
from fastapi import APIRouter, HTTPException, Request, Response

from .access import authorize
from .api import unconfigured_context, unconfigured_source
from .contract import ReportError
from .live_access import bounded_find
from .warehouse_summary import PATH, PERMISSION, SCOPE, WarehouseSummary, WarehouseSummaryEnvelope

MAX_EVENTS = 10_000
MAX_MATERIALS = 2_000
MAX_PROJECTION_WORK = 3_000_000


async def check_module_access(db, scope):
    # Warehouse staff may see only assigned rooms. This clinic-wide aggregate
    # is intentionally manager-only, not a way around those per-room checks.
    from permission_policy import effective_permissions
    from services.module_control import module_mode
    if await module_mode(db) != "active":
        raise ReportError("FORBIDDEN")
    users = await bounded_find(db.users, {"$or": [{"id": scope.subject_id}, {"_id": scope.subject_id}]},
        {"_id": 1, "id": 1, "is_active": 1, "role": 1, "clinic_id": 1}, limit=1, overflow_code="FORBIDDEN")
    rows = await bounded_find(db.staff, {"_id": scope.subject_id},
        {"_id": 1, "is_active": 1, "role": 1, "clinic_id": 1, "permission_mode": 1, "custom_permissions": 1}, limit=1,
        overflow_code="FORBIDDEN")
    if (len(users) != 1 or len(rows) != 1 or users[0].get("is_active") is not True
            or rows[0].get("is_active") is not True
            or users[0].get("role") != rows[0].get("role")
            or any(row.get("clinic_id", scope.clinic_id) != scope.clinic_id for row in (users[0], rows[0]))
            or rows[0].get("role") not in {"admin", "super_admin", "administrator"}
            or PERMISSION not in effective_permissions(rows[0])):
        raise ReportError("FORBIDDEN")


def build_reader(db, binding):
    async def read(scope, _):
        binding.verify(db)
        if scope.subject_id != binding.owner_id or scope.clinic_id != binding.clinic_id:
            raise ReportError("FORBIDDEN")
        await check_module_access(db, scope)
        from services.warehouse_ledger import project, stock_rows, today
        # Restrict the database projection: clinical context, employee names,
        # comments, supplier contacts, prices and patient identifiers are never read.
        events = await bounded_find(db.warehouse_journal_v1, {},
            {"_id": 1, "config.kind": 1, "config.item.id": 1, "config.item.name": 1,
             "lots.id": 1, "lots.material_id": 1, "lots.expiry": 1,
             "changes.location_id": 1, "changes.lot_id": 1, "changes.quantity": 1},
            limit=MAX_EVENTS)
        # Unit configuration has a scalar item; projecting only nested fields can
        # omit it. Units are irrelevant to this aggregate, so skip these events'
        # config and ignore supplier configs entirely.
        events.sort(key=lambda event: event["_id"])
        if any(event["_id"] != index for index, event in enumerate(events, 1)):
            raise ReportError("INCOMPLETE_ACCOUNTING")
        for event in events:
            if event.get("config", {}).get("kind") != "location":
                event.pop("config", None)
        materials = await bounded_find(db.materials, {}, {"_id": 0, "id": 1, "name": 1, "unit": 1,
            "material_type": 1, "is_active": 1, "warehouses": 1}, limit=MAX_MATERIALS)
        lots, balances, locations, _, _ = project(events)
        material_ids = {material["id"] for material in materials}
        if len(material_ids) != len(materials) or any(
            not quantity.is_finite() or quantity < 0 or location not in locations or lot not in lots
            or lots[lot]["material_id"] not in material_ids for (location, lot), quantity in balances.items()
        ):
            raise ReportError("INCOMPLETE_ACCOUNTING")
        if len(locations) * max(1, len(materials)) * max(1, len(balances)) > MAX_PROJECTION_WORK:
            raise ReportError("INCOMPLETE_ACCOUNTING")
        rows = stock_rows(events, materials, include_cost=False)
        report = WarehouseSummary(metric="warehouse_stock_summary", as_of_date=today(),
            location_count=len(locations),
            active_material_count=sum(m.get("is_active", True) is True for m in materials),
            stocked_positions=sum(Decimal(row["quantity"]) > 0 for row in rows),
            shortage_positions=sum(Decimal(row["shortage"]) > 0 for row in rows),
            expired_lot_positions=sum(lot["expired"] for row in rows for lot in row["lots"]),
            expiring_30d_lot_positions=sum(lot["expiring"] for row in rows for lot in row["lots"]),
            data_source="crm_api")
        await check_module_access(db, scope)
        return report
    return read


def create_router(resolve_context=unconfigured_context, read_snapshot=unconfigured_source):
    router = APIRouter(tags=["Read-only warehouse reporting"])

    @router.get(PATH, response_model=WarehouseSummaryEnvelope)
    async def summary(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            scope = authorize(await resolve_context(request), required_scope=SCOPE, required_permission=PERMISSION)
            if request.query_params:
                raise ReportError("INVALID_ARGUMENTS")
            return WarehouseSummaryEnvelope(scope=scope, report=await read_snapshot(scope, None))
        except ReportError as error:
            raise HTTPException(error.status, detail={"code": error.code, "complete": False},
                                headers={"Cache-Control": "no-store"}) from None
        except Exception:
            raise HTTPException(503, detail={"code": "SOURCE_UNAVAILABLE", "complete": False},
                                headers={"Cache-Control": "no-store"}) from None
    return router


router = create_router()
