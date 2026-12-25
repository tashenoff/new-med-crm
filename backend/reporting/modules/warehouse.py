"""Warehouse tools are visible only for an active module and an exact grant."""
from .. import warehouse_summary as summary
from ..tool_spec import ToolSpec, EMPTY_SCHEMA, empty_arguments, empty_query, snapshot_matches

WAREHOUSE_TOOL = "get_warehouse_summary"
TOOLS = (
    ToolSpec(WAREHOUSE_TOOL, "warehouse", summary.PATH, summary.SCOPE, summary.PERMISSION,
        "Current clinic-wide stock overview: locations, active materials, stocked and shortage positions, "
        "expired and next-30-day lot positions. No costs, patient information or detailed movements. "
        "Requires active Warehouse and a separately authorized warehouse manager.",
        summary.WarehouseSummaryEnvelope, summary.MAX_RESPONSE_BYTES, ".warehouse_summary_api", "create_router",
        reader_factory="build_reader", gate="check_module_access", input_schema=EMPTY_SCHEMA,
        parse=empty_arguments, query=empty_query, matches=snapshot_matches),
)
