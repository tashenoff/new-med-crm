"""Daily receipts use the same local-Mongo fixture as the operations report."""
import pytest

from test_service_report_operations import OPS, http, test_db_name

pytestmark = pytest.mark.asyncio

async def daily(client, who="boss", day="2026-12-14", **extra):
    return await client.get(OPS, params={"day": day, **extra},
                            headers={"Authorization": "Bearer " + who})


async def test_day_includes_prepayments_and_receipts_but_not_non_receipt_rows(http):
    response = await daily(http, page_size=2)
    assert response.status_code == 200, response.text
    result = response.json()
    assert (result["count"], result["total"], len(result["items"])) == (6, 7250, 2)
    summary = result["daily"]
    assert (summary["received_minor"], summary["count"]) == (725000, 6)
    assert {group["id"]: (group["received_minor"], group["count"]) for group in summary["methods"]} == {
        "id:cash-id": (235000, 3), "id:terminal-id": (100000, 1), "id:qr-id": (310000, 1),
        "unknown": (80000, 1),
    }
    assert {row["kind"]: row["amount_minor"] for row in summary["excluded"]} == {
        "deposit_correction": -10000, "historical_deposit": 55000,
    }
    all_rows = (await daily(http)).json()["items"]
    assert not {"deposit_correction", "historical_deposit"}.intersection(item["kind"] for item in all_rows)
    assert any(item["kind"] == "appointment_deposit" for item in all_rows)
    assert any(item["kind"] == "plan_advance" for item in all_rows)


async def test_day_boundaries_are_utc_plus_five_not_server_midnight(http):
    november = await daily(http, day="2026-11-30")
    december = await daily(http, day="2026-12-01")
    assert november.status_code == december.status_code == 200
    assert november.json()["daily"]["received_minor"] == 5000
    assert december.json()["daily"]["received_minor"] == 50000


async def test_day_filter_and_clinic_subtotal_never_leak_into_employee_report(http):
    all_filtered = await daily(http, employee_id="two", payment_method="id:qr-id")
    assert all_filtered.status_code == 200, all_filtered.text
    summary = all_filtered.json()["daily"]
    assert summary["received_minor"] == 310000 and summary["clinic_received_minor"] == 725000
    own = await daily(http, who="one")
    assert own.status_code == 200
    data = own.json()
    assert data["daily"]["received_minor"] == 335000
    assert "clinic_received_minor" not in data["daily"] and "clinic_count" not in data["daily"]
    assert not data["employees"] and all("employee" not in item for item in data["items"])
    other_clerk = (await daily(http, who="two")).json()
    assert other_clerk["scope"] == "mine" and other_clerk["daily"]["received_minor"] == 390000
    assert "clinic_received_minor" not in other_clerk["daily"] and other_clerk["employees"] == []
    blocked = await daily(http, who="one", employee_id="two")
    assert blocked.status_code == 403


async def test_day_zero_and_bad_date_preserve_read_only_flow(http):
    zero = await daily(http, employee_id="nobody")
    assert zero.status_code == 200, zero.text
    assert zero.json()["daily"]["received_minor"] == 0
    assert zero.json()["daily"]["clinic_received_minor"] == 725000
    assert (await daily(http, day="9999-12-31")).status_code == 422
    assert (await daily(http, day="2026-02-30")).status_code == 422
    assert (await daily(http, year=2026)).status_code == 422
    assert (await http.post(OPS, params={"day":"2026-12-14"},
                            headers={"Authorization":"Bearer boss"})).status_code == 405
