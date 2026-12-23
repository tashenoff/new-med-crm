"""HTTP tests with a strict in-memory collection double; no database connection."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from models.auth import UserRole
from routers import services_router
from services.service_price_service import ServicePriceService


def values(document, path):
    if not path:
        return [document]
    if isinstance(document, list):
        return [value for item in document for value in values(item, path)]
    if isinstance(document, dict) and path[0] in document:
        return values(document[path[0]], path[1:])
    return []


def matches(document, query):
    for key, expression in query.items():
        candidates = values(document, key.split("."))
        if isinstance(expression, dict):
            if set(expression) == {"$in"}:
                if not any(value in expression["$in"] for value in candidates):
                    return False
            elif set(expression) == {"$nin"}:
                if any(value in expression["$nin"] for value in candidates):
                    return False
            else:
                raise AssertionError(f"Unexpected Mongo expression: {expression}")
        elif expression not in candidates:
            return False
    return True


class Cursor:
    def __init__(self, documents):
        self.documents = deepcopy(documents)

    def sort(self, field, direction):
        self.documents.sort(key=lambda row: row.get(field, ""), reverse=direction < 0)
        return self

    async def to_list(self, length):
        return self.documents if length is None else self.documents[:length]


class Collection:
    def __init__(self, documents):
        self.documents = deepcopy(documents)
        self.updates = []

    def find(self, query, projection=None):
        return Cursor([row for row in self.documents if matches(row, query)])

    async def find_one(self, query, projection=None):
        rows = await self.find(query, projection).to_list(1)
        return rows[0] if rows else None

    async def update_many(self, query, update):
        assert set(update) == {"$set"}
        self.updates.append((deepcopy(query), deepcopy(update)))
        matched = 0
        for row in self.documents:
            if matches(row, query):
                row.update(update["$set"])
                matched += 1
        return SimpleNamespace(modified_count=matched, matched_count=matched)

    async def insert_one(self, document):
        self.documents.append(deepcopy(document))

    async def count_documents(self, query):
        return len(await self.find(query).to_list(None))

    async def distinct(self, field, query):
        return [row[field] for row in await self.find(query).to_list(None)]


class BulkPriceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = SimpleNamespace(
            service_prices=Collection([
                {"id": "a", "service_name": "A", "category": "Dental", "price": 100, "is_active": True},
                {"id": "b", "service_name": "B", "category": "Dental", "price": 200, "is_active": True},
                {"id": "c", "service_name": "C", "category": "Lab", "price": 50, "is_active": True},
                {"id": "d", "service_name": "D", "category": "Dental", "price": 60, "is_active": False},
            ]),
            treatment_plans=Collection([{"id": "historical", "services": [{"service_id": "a", "paid": True}],
                                         "accounting_events": [{"id": "receipt", "amount_kzt": 100}]}]),
            specialties=Collection([{"id": "dent", "name": "Dental", "is_active": True}]),
            service_categories=Collection([{"id": "cat", "name": "Dental", "is_active": True}]),
        )
        app = FastAPI()
        app.include_router(services_router.services_api_router, prefix="/api")
        self.user = SimpleNamespace(role=UserRole.ADMIN, is_active=True, permissions=["directory_view", "directory_delete"])
        app.dependency_overrides[services_router.get_current_active_user] = lambda: self.user
        app.dependency_overrides[services_router.get_service_price_service] = lambda: ServicePriceService(self.db)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def delete(self, ids, category="Dental"):
        return await self.client.request("DELETE", "/api/service-prices/bulk", json={"ids": ids, "category": category})

    async def test_exact_batch_preserves_history_and_unselected_catalog(self):
        before = await self.db.treatment_plans.find_one({"id": "historical"})
        result = await self.delete(["a", "b"])
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {"deleted_count": 2, "requested_count": 2})
        self.assertEqual(await self.db.service_prices.count_documents({}), 4)
        self.assertEqual(await self.db.service_prices.distinct("id", {"is_active": True}), ["c"])
        self.assertEqual((await self.db.service_prices.find_one({"id": "a"}))["price"], 100)
        self.assertEqual(await self.db.treatment_plans.find_one({"id": "historical"}), before)
        self.assertEqual(await self.db.specialties.count_documents({}), 1)
        self.assertEqual(await self.db.service_categories.count_documents({}), 1)
        query, update = self.db.service_prices.updates[0]
        self.assertEqual(query, {"id": {"$in": ["a", "b"]}, "is_active": True, "category": "Dental"})
        self.assertEqual(set(update["$set"]), {"is_active", "updated_at"})
        response = await self.client.get("/api/service-prices")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["id"] for row in response.json()], ["c"])
        self.assertEqual((await self.delete(["a", "b"])).status_code, 409)

    async def test_invalid_or_stale_selection_changes_nothing(self):
        for ids, category, status in [
            ([], "Dental", 422), (["a", "a"], "Dental", 422), ([" "], "Dental", 422),
            (["a", "unknown"], "Dental", 409), (["a", "c"], "Dental", 409),
            (["a", "d"], "Dental", 409),
        ]:
            with self.subTest(ids=ids):
                response = await self.delete(ids, category)
                self.assertEqual(response.status_code, status, response.text)
                self.assertEqual(await self.db.service_prices.count_documents({"is_active": True}), 3)
                self.assertEqual(self.db.service_prices.updates, [])

    async def test_active_package_dependency_requires_explicit_selection(self):
        await self.db.service_prices.insert_one({"id": "package", "service_name": "Package", "category": "Dental",
            "service_type": "complex", "components": [{"service_id": "a"}], "price": 200, "is_active": True})
        result = await self.delete(["a", "b"])
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(await self.db.service_prices.count_documents({"is_active": True}), 4)
        result = await self.delete(["a", "b", "package"])
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["deleted_count"], 3)
        self.assertEqual(await self.db.service_prices.count_documents({}), 5)

    async def test_role_and_delete_permission_enforced(self):
        self.user.permissions = ["directory_view", "directory_edit"]
        self.assertEqual((await self.delete(["a", "b"])).status_code, 403)
        self.user.permissions = ["directory_view", "directory_delete"]
        self.user.role = UserRole.DOCTOR
        self.assertEqual((await self.delete(["a", "b"])).status_code, 403)
        self.assertEqual(await self.db.service_prices.count_documents({"is_active": True}), 3)


if __name__ == "__main__":
    unittest.main()
