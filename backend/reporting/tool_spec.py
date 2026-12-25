"""Trusted, transport-independent description of a single read-only MCP tool."""
from dataclasses import dataclass
from importlib import import_module
from typing import Callable

from .contract import ReportError, parse_period

PERIOD_SCHEMA = {"type": "object", "additionalProperties": False,
    "properties": {"date_from": {"type": "string", "format": "date"},
                   "date_to": {"type": "string", "format": "date"}},
    "required": ["date_from", "date_to"]}
EMPTY_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {}}


def period_query(period):
    return {"date_from": period.date_from, "date_to": period.date_to}


def match_period(report, period):
    return report.period == period


def empty_arguments(arguments):
    if type(arguments) is not dict or arguments:
        raise ReportError("INVALID_ARGUMENTS")
    return None


def empty_query(_):
    return {}


def snapshot_matches(report, _):
    return True  # Closed output envelope validates the snapshot itself.


@dataclass(frozen=True)
class ToolSpec:
    name: str
    module: str
    path: str
    scope: str
    permission: str
    description: str
    envelope: type
    max_bytes: int
    api_module: str
    router_factory: str
    source_method: str = ""
    # Backend-only extension hooks (loaded only inside the CRM process).
    reader_factory: str = ""
    gate: str = ""
    input_schema: dict = None
    parse: Callable = parse_period
    query: Callable = period_query
    matches: Callable = match_period

    def __post_init__(self):
        if self.input_schema is None:
            object.__setattr__(self, "input_schema", PERIOD_SCHEMA)

    def backend(self):
        return import_module(self.api_module, package="reporting")
