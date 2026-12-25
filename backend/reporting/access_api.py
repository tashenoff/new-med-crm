"""Protected metadata probe for remote MCP discovery; never reads report records."""
from fastapi import APIRouter, HTTPException, Request, Response

from .access import authorize
from .access_contract import ACCESS_PATH, AccessEnvelope
from .contract import ReportError
from .registry import REGISTRY


def create_access_router(resolvers):
    router = APIRouter(tags=["Read-only reporting access"])

    @router.get(ACCESS_PATH, response_model=AccessEnvelope)
    async def access(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            if request.query_params:
                raise ReportError("INVALID_ARGUMENTS")
            allowed, resolved, errors = [], None, []
            for name, spec in REGISTRY.items():
                try:
                    scope = authorize(await resolvers[name](request),
                                      required_scope=spec.scope, required_permission=spec.permission)
                except ReportError as error:
                    if error.code not in {"AUTH_REQUIRED", "FORBIDDEN"}:
                        raise
                    errors.append(error.code)
                    continue
                if resolved is not None and scope != resolved:
                    raise ReportError("FORBIDDEN")
                resolved = scope
                allowed.append(name)
            if not allowed:
                raise ReportError("AUTH_REQUIRED" if "AUTH_REQUIRED" in errors else "FORBIDDEN")
            return AccessEnvelope(scope=resolved, allowed_tools=tuple(allowed))
        except ReportError as error:
            raise HTTPException(error.status, detail={"code": error.code, "complete": False},
                                headers={"Cache-Control": "no-store"}) from None
        except Exception:
            raise HTTPException(503, detail={"code": "SOURCE_UNAVAILABLE", "complete": False},
                                headers={"Cache-Control": "no-store"}) from None

    return router
