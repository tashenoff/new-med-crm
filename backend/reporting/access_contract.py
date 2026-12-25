"""FastAPI-free contract shared by the CRM route and external MCP client."""
from pydantic import StrictStr, field_validator

from .contract import ClosedModel, Scope
from .registry import ALL_TOOLS
from .modules.finance import FINANCE_TOOL, BREAKDOWN_TOOL, AMOUNTS_DUE_TOOL, SERVICES_RENDERED_TOOL, PAYROLL_TOOL

ACCESS_PATH = "/api/reporting/access"


class AccessEnvelope(ClosedModel):
    scope: Scope
    allowed_tools: tuple[StrictStr, ...]

    @field_validator("allowed_tools")
    @classmethod
    def known_unique_names(cls, names):
        if not names or len(names) != len(set(names)) or set(names) - set(ALL_TOOLS):
            raise ValueError("unknown or repeated tool")
        return names
