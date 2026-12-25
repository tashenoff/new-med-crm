"""Sidecar bridge for the marketplace credential type. No database access."""
import json
from reporting.contract import ReportError
from reporting.portal_catalog import PORTAL_TOOLS, PORTAL_ACCESS_PATH, PORTAL_CALL_PATH
from .core import unique_object


async def read_json(response, maximum):
    if response.status_code in (401, 403):
        raise ReportError("AUTH_REQUIRED" if response.status_code == 401 else "FORBIDDEN")
    if response.status_code in (400, 422):
        raise ReportError("INVALID_ARGUMENTS")
    if response.status_code == 409:
        raise ReportError("REPLY_ALREADY_ATTEMPTED")
    if response.status_code == 413:
        raise ReportError("NARROW_FILTERS_REQUIRED")
    if response.status_code == 502:
        # Return a fixed ambiguity code for a send; never echo provider details.
        try:
            raw_error = await response.aread()
            if len(raw_error) <= 2048 and json.loads(raw_error).get("detail", {}).get("code") == "REPLY_DELIVERY_UNKNOWN":
                raise ReportError("REPLY_DELIVERY_UNKNOWN")
        except ReportError:
            raise
        except (ValueError, AttributeError, TypeError):
            pass
    if response.status_code != 200:
        raise ReportError("SOURCE_UNAVAILABLE")
    if response.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise ReportError("SOURCE_CONTRACT_INVALID")
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        if len(raw) + len(chunk) > maximum:
            raise ReportError("SOURCE_CONTRACT_INVALID")
        raw.extend(chunk)
    try:
        return json.loads(raw, object_pairs_hook=unique_object)
    except (ValueError, UnicodeError):
        raise ReportError("SOURCE_CONTRACT_INVALID") from None


async def portal_access(client):
    async with client.stream("GET", PORTAL_ACCESS_PATH, follow_redirects=False) as response:
        value = await read_json(response, 8192)
    if type(value) is not dict or set(value) != {"allowed_tools"}:
        raise ReportError("SOURCE_CONTRACT_INVALID")
    names = value["allowed_tools"]
    if (type(names) is not list or not names or any(type(name) is not str or name not in PORTAL_TOOLS for name in names)
            or len(set(names)) != len(names)):
        raise ReportError("SOURCE_CONTRACT_INVALID")
    return tuple(names)


async def portal_call(client, name, arguments):
    if name not in PORTAL_TOOLS or type(arguments) is not dict:
        raise ReportError("INVALID_ARGUMENTS")
    async with client.stream("POST", PORTAL_CALL_PATH, json={"name": name, "arguments": arguments},
                             follow_redirects=False) as response:
        value = await read_json(response, 512_000)
    if type(value) is not dict or set(value) != {"result"}:
        raise ReportError("SOURCE_CONTRACT_INVALID")
    return value["result"]
