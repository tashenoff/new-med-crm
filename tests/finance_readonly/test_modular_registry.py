"""Registry and warehouse discovery/call boundary on synthetic data only."""
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
import sys
import importlib.util
import json

import httpx
import pytest
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from reporting.registry import REGISTRY, ALL_TOOLS, ROUTES, build_registry
from reporting.modules.warehouse import WAREHOUSE_TOOL
from reporting.modules.finance import TOOLS as FINANCE
from reporting.warehouse_summary import PATH, SCOPE, PERMISSION
from reporting.access_contract import ACCESS_PATH
from reporting.contract import ReportError
from reporting.configured import build_bound_routers
from reporting.grok_oauth import SCOPES
from tools.finance_mcp.live_client import bound_adapter
from tools.finance_mcp.remote_access import check_access
from test_live_adapters import BINDING, TOKEN, Store, database, grant, Collection
from reporting.live_access import API_ORIGIN
from services.warehouse_ledger import today


class ModuleCollection:
    def __init__(self):
        self.mode = "legacy"

    async def find_one(self, query):
        assert query == {"_id": "warehouse_v2"}
        return {"_id": "warehouse_v2", "mode": self.mode, "revision": 0, "active_writes": 0}


def fixture():
    db, store = database(), Store()
    db.clinic_modules = ModuleCollection()
    db.users.rows[0]["role"] = "admin"
    staff = db.staff.rows[0]
    staff.update(permission_mode="explicit", custom_permissions=["finance_view", "payroll_view", PERMISSION])
    now = date.fromisoformat(today())
    db.materials = Collection([{"id": "material-a", "name": "A", "unit": "ml", "is_active": True,
        "warehouses": [{"warehouse_name": "main", "min_stock": 8}]},
        {"id": "material-b", "name": "B", "is_active": True, "warehouses": []}])
    db.warehouse_journal_v1 = Collection([{
        "_id": 1, "clinical": {"patient_id": "PRIVATE PATIENT"}, "actor_name": "PRIVATE NAME",
        "lots": [{"id": "lot-a", "material_id": "material-a", "expiry": (now - timedelta(days=1)).isoformat(), "unit_cost": "3"},
                 {"id": "lot-b", "material_id": "material-a", "expiry": (now + timedelta(days=10)).isoformat(), "unit_cost": "4"}],
        "changes": [{"location_id": "main", "lot_id": "lot-a", "quantity": "2"},
                    {"location_id": "main", "lot_id": "lot-b", "quantity": "5"}],
    }])
    app = FastAPI()
    for router in build_bound_routers(db, BINDING, store):
        app.include_router(router)
    return db, store, httpx.ASGITransport(app=app)


def test_registry_single_source_and_duplicate_rejection():
    assert tuple(REGISTRY) == ALL_TOOLS
    assert tuple(spec.name for spec in FINANCE) == ALL_TOOLS[:5]
    assert ROUTES[PATH] == (SCOPE, PERMISSION)
    assert REGISTRY[WAREHOUSE_TOOL].module == "warehouse"
    assert SCOPE not in SCOPES  # Grok's existing explicit consent is never widened.
    for duplicate in (FINANCE[0], replace(FINANCE[0], name="other"),
                      replace(FINANCE[0], name="other", path="/api/reporting/other")):
        with pytest.raises(ValueError):
            build_registry(FINANCE, (duplicate,))


@pytest.mark.asyncio
async def test_warehouse_discovery_and_call_require_module_grant_and_manager():
    db, store, transport = fixture()
    headers = {"Authorization": "Bearer " + TOKEN}
    async with httpx.AsyncClient(transport=transport, base_url=API_ORIGIN, headers=headers) as client:
        async with bound_adapter(BINDING, TOKEN, transport=transport) as adapter:
            for mode in ("legacy", "preparation", "paused", "active"):
                db.clinic_modules.mode = mode
                assert WAREHOUSE_TOOL not in await check_access(client, BINDING)
                assert (await client.get(PATH)).status_code == 403
            assert db.warehouse_journal_v1.reads == []
            store.grants += (grant(SCOPE),)
            for mode in ("legacy", "preparation", "paused"):
                db.clinic_modules.mode = mode
                assert WAREHOUSE_TOOL not in await check_access(client, BINDING)
                with pytest.raises(ReportError, match="FORBIDDEN"):
                    await adapter.call(WAREHOUSE_TOOL, {})
            db.clinic_modules.mode = "active"
            assert WAREHOUSE_TOOL in await check_access(client, BINDING)
            assert db.warehouse_journal_v1.reads == []
            with pytest.raises(ReportError, match="INVALID_ARGUMENTS"):
                await adapter.call(WAREHOUSE_TOOL, {"clinic_id": "other"})
            assert (await client.get(PATH, params={"date_from": "2026-12-25"})).status_code == 422
            report = await adapter.call(WAREHOUSE_TOOL, {})
            assert report["active_material_count"] == 2
            assert report["location_count"] == 1
            assert report["stocked_positions"] == 1 and report["shortage_positions"] == 1
            assert report["expired_lot_positions"] == report["expiring_30d_lot_positions"] == 1
            assert "PRIVATE" not in str(report) and "cost" not in str(report)
            assert "clinical" not in db.warehouse_journal_v1.reads[-1][1]
            assert "actor_name" not in db.warehouse_journal_v1.reads[-1][1]
            assert "lots.unit_cost" not in db.warehouse_journal_v1.reads[-1][1]
            for change in ({"custom_permissions": ["finance_view"]}, {"role": "doctor", "custom_permissions": [PERMISSION]}):
                db.staff.rows[0].update(change)
                with pytest.raises(ReportError, match="FORBIDDEN"):
                    await adapter.call(WAREHOUSE_TOOL, {})
            db.staff.rows[0].update(role="admin", custom_permissions=["finance_view", PERMISSION])
            db.clinic_modules.mode = "paused"
            assert WAREHOUSE_TOOL not in await check_access(client, BINDING)
            with pytest.raises(ReportError, match="FORBIDDEN"):
                await adapter.call(WAREHOUSE_TOOL, {})
            db.clinic_modules.mode = "active"
            store.grants = tuple(g for g in store.grants if g.scope != SCOPE)
            assert WAREHOUSE_TOOL not in await check_access(client, BINDING)
            with pytest.raises(ReportError, match="FORBIDDEN"):
                await adapter.call(WAREHOUSE_TOOL, {})


@pytest.mark.asyncio
async def test_module_reports_never_allow_writes_or_anonymous_use():
    db, store, transport = fixture()
    db.clinic_modules.mode = "active"
    store.grants += (grant(SCOPE),)
    async with httpx.AsyncClient(transport=transport, base_url=API_ORIGIN) as client:
        assert (await client.get(PATH)).status_code == 401
        assert (await client.post(PATH, json={})).status_code == 405
    assert db.warehouse_journal_v1.reads == []


@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("mcp.server.streamable_http_manager") is None,
                    reason="modern MCP SDK required")
async def test_wire_mcp_module_switch_is_immediate():
    from tools.finance_mcp.http_server import create_http_app, MCP_PATH

    db, store, backend = fixture()
    store.grants += (grant(SCOPE),)
    app = create_http_app(BINDING, api_transport=backend)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN,
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json, text/event-stream",
                 "MCP-Protocol-Version": "2025-06-18"},
    ) as client:
        async def rpc(method, params):
            response = await client.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            assert response.status_code == 200, response.text
            return response.json()["result"]
        assert WAREHOUSE_TOOL not in [tool["name"] for tool in (await rpc("tools/list", {}))["tools"]]
        db.clinic_modules.mode = "active"
        tools = {tool["name"]: tool for tool in (await rpc("tools/list", {}))["tools"]}
        assert len(tools) == 6
        assert tools[WAREHOUSE_TOOL]["inputSchema"]["additionalProperties"] is False
        result = await rpc("tools/call", {"name": WAREHOUSE_TOOL, "arguments": {}})
        assert not result.get("isError", False), result
        assert json.loads(result["content"][0]["text"])["shortage_positions"] == 1
        db.clinic_modules.mode = "paused"
        assert WAREHOUSE_TOOL not in [tool["name"] for tool in (await rpc("tools/list", {}))["tools"]]
        denied = await rpc("tools/call", {"name": WAREHOUSE_TOOL, "arguments": {}})
        assert denied["isError"] is True
        assert denied["content"][0]["text"] == "FORBIDDEN"
