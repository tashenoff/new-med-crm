"""Bounded HTTP adapter reusing the report contract; no duplicated calculation."""
import json

import httpx
from pydantic import ValidationError

from reporting.contract import ReportError
from reporting.registry import REGISTRY, ALL_TOOLS
from reporting.tool_spec import PERIOD_SCHEMA as INPUT_SCHEMA
from reporting.modules.finance import (
    FINANCE_TOOL as TOOL_NAME, BREAKDOWN_TOOL, AMOUNTS_DUE_TOOL, SERVICES_RENDERED_TOOL, PAYROLL_TOOL,
)

MARKER = "new-med-finance-synthetic-v1"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


class ReportApi:
    def __init__(self, client, binding, spec, *, synthetic_only=False):
        # Both bindings and descriptors are trusted host code, never model arguments.
        self.client, self.binding, self.synthetic_only = client, binding, synthetic_only
        self.spec = spec
        self.path, self.envelope_type, self.max_bytes = spec.path, spec.envelope, spec.max_bytes

    async def read(self, period):
        try:
            async with self.client.stream("GET", self.path,
                    params=self.spec.query(period), follow_redirects=False) as response:
                errors = {401: "AUTH_REQUIRED", 403: "FORBIDDEN", 409: "INCOMPLETE_ACCOUNTING"}
                if response.status_code in errors:
                    raise ReportError(errors[response.status_code])
                if response.status_code != 200:
                    raise ReportError("SOURCE_UNAVAILABLE")
                if response.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                    raise ReportError("SOURCE_CONTRACT_INVALID")
                if self.synthetic_only and response.headers.get("x-finance-synthetic") != MARKER:
                    raise ReportError("SOURCE_CONTRACT_INVALID")
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(raw) + len(chunk) > self.max_bytes:
                        raise ReportError("SOURCE_CONTRACT_INVALID")
                    raw.extend(chunk)
            payload = json.loads(raw, object_pairs_hook=unique_object)
            envelope = self.envelope_type.model_validate_json(json.dumps(payload))
            if envelope.scope != self.binding:
                raise ReportError("FORBIDDEN")
            if not self.spec.matches(envelope.report, period):
                raise ReportError("SOURCE_CONTRACT_INVALID")
            if self.synthetic_only and envelope.report.data_source != "synthetic_demo":
                raise ReportError("SOURCE_CONTRACT_INVALID")
            return envelope.report.model_dump(mode="json")
        except ReportError:
            raise
        except (ValidationError, ValueError, TypeError, UnicodeError):
            raise ReportError("SOURCE_CONTRACT_INVALID") from None
        except Exception:
            raise ReportError("SOURCE_UNAVAILABLE") from None


# Compatibility imports for existing stdio demos/tests. Live registration is generic.
class FinanceApi(ReportApi):
    tool_name = TOOL_NAME
    def __init__(self, client, binding, *, synthetic_only=False):
        super().__init__(client, binding, REGISTRY[self.tool_name], synthetic_only=synthetic_only)


class PayrollApi(FinanceApi):
    tool_name = PAYROLL_TOOL


class BreakdownApi(FinanceApi):
    tool_name = BREAKDOWN_TOOL


class AmountsDueApi(FinanceApi):
    tool_name = AMOUNTS_DUE_TOOL


class ServicesRenderedApi(FinanceApi):
    tool_name = SERVICES_RENDERED_TOOL


class Adapter:
    def __init__(self, *legacy_apis, apis=None, **legacy_named):
        # Existing local demo construction is preserved; real clients use an explicit registry map.
        values = [item for item in (*legacy_apis, *legacy_named.values()) if item is not None]
        self.apis = dict(apis or {})
        for item in values:
            if item.spec.name in self.apis:
                raise ValueError("Duplicate adapter")
            self.apis[item.spec.name] = item
        if any(name not in REGISTRY or api.spec != REGISTRY[name] for name, api in self.apis.items()):
            raise ValueError("Invalid adapter")

    async def list_names(self):
        return tuple(name for name in REGISTRY if name in self.apis) if self.apis else ALL_TOOLS

    async def call(self, name, arguments):
        spec = REGISTRY.get(name)
        if spec is None:
            raise ReportError("UNKNOWN_TOOL")
        parsed = spec.parse(arguments)
        api = self.apis.get(name)
        if api is None:
            raise ReportError("REPORTING_UNCONFIGURED")
        return await api.read(parsed)
