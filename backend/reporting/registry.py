"""One allowlisted registry for transport, discovery, grants and router wiring.

Adding a reviewed module means importing its manifest here; never load modules,
paths or permissions supplied by the model, client or untrusted configuration.
"""
from types import MappingProxyType
import re
from .modules import finance, warehouse


def build_registry(*manifests):
    result = {}
    paths, scopes = set(), set()
    for specs in manifests:
        for spec in specs:
            if (spec.name in result or spec.path in paths or spec.scope in scopes
                    or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", spec.module)
                    or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", spec.name)
                    or not spec.path.startswith("/api/reporting/") or not spec.scope.endswith(".read")
                    or not spec.permission.endswith("_view") or spec.max_bytes <= 0):
                raise ValueError("Invalid or duplicate reporting tool")
            result[spec.name] = spec
            paths.add(spec.path)
            scopes.add(spec.scope)
    return MappingProxyType(result)


REGISTRY = build_registry(finance.TOOLS, warehouse.TOOLS)
ALL_TOOLS = tuple(REGISTRY)
ROUTES = MappingProxyType({spec.path: (spec.scope, spec.permission) for spec in REGISTRY.values()})
