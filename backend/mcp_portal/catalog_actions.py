"""Execute reviewed catalogue mutations through the same protected REST routes."""
import json
from hashlib import sha256
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from models.auth import UserInDB, UserRole
from reporting.internal_principal import internal_principal


def fail(status, code):
    raise HTTPException(status, detail={"code": code})


def safe_identity(value):
    if (type(value) is not str or not 1 <= len(value) <= 200 or value in (".", "..")
            or value != value.strip() or any(c in value for c in ("/", chr(92), "%", "?", "#"))
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        fail(422, "INVALID_ARGUMENTS")
    return value


async def active_lab(db, identity, clinic):
    identity = safe_identity(identity)
    lab = await db.laboratories.find_one({"id": identity, "is_active": True},
        {"_id": 0, "id": 1, "name": 1, "clinic_id": 1})
    if not lab or lab.get("clinic_id", clinic) != clinic:
        fail(404, "CATALOG_RECORD_NOT_FOUND")
    return lab


async def prepare_action(db, mutation, arguments, clinic):
    if type(arguments) is not dict or type(arguments.get("resource")) is not str:
        fail(422, "INVALID_ARGUMENTS")
    target = mutation.targets.get(arguments.get("resource"))
    if target is None:
        fail(422, "INVALID_ARGUMENTS")
    operation = mutation.operation
    required = {"resource", "operation_id"}
    required.add("confirmed" if operation == "delete" else "data")
    if mutation.confirm_required:
        required.add("confirmed")
    if operation != "create":
        required.add("id")
    if target.lab_price:
        required.add("laboratory_id")
    if set(arguments) != required or ((operation == "delete" or mutation.confirm_required) and arguments.get("confirmed") is not True):
        fail(422, "INVALID_ARGUMENTS")
    try:
        operation_id = str(UUID(arguments["operation_id"]))
        if type(arguments["operation_id"]) is not str or str(UUID(arguments["operation_id"])) != arguments["operation_id"].lower():
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        fail(422, "INVALID_ARGUMENTS")
    identity = safe_identity(arguments["id"]) if operation != "create" else None
    lab_id = safe_identity(arguments["laboratory_id"]) if target.lab_price else None
    if lab_id:
        if operation == "delete":
            lab = await db.laboratories.find_one({"id": lab_id}, {"_id": 0, "id": 1, "clinic_id": 1})
            if not lab or lab.get("clinic_id", clinic) != clinic:
                fail(404, "CATALOG_RECORD_NOT_FOUND")
        else:
            await active_lab(db, lab_id, clinic)
    if identity:
        filter = {"id": identity}
        if lab_id:
            filter["laboratory_id"] = lab_id
        item = await db[target.collection].find_one(filter, {"_id": 0, "id": 1, "clinic_id": 1, "is_active": 1})
        if not item or item.get("clinic_id", clinic) != clinic:
            fail(404, "CATALOG_RECORD_NOT_FOUND")
        if item.get("is_active") is False:
            fail(409, "CATALOG_RECORD_INACTIVE")
    if operation == "delete":
        if arguments["confirmed"] is not True:
            fail(422, "INVALID_ARGUMENTS")
        body = None
    else:
        try:
            body = target.model.model_validate(arguments["data"]).model_dump(exclude_none=True, exclude_unset=True)
        except ValidationError:
            fail(422, "INVALID_ARGUMENTS")
        if not body or (operation == "create" and not set(target.required_create) <= set(body)):
            fail(422, "INVALID_ARGUMENTS")
        # Resolve laboratory identity for general price mutations, never trust a caller's
        # denormalized laboratory name. Lab-specific REST routes derive identity themselves.
        if target.collection == "service_prices" and not lab_id and "laboratory_id" in body:
            lab = await active_lab(db, body["laboratory_id"], clinic)
            body["laboratory_id"] = lab["id"]
            body["laboratory_name"] = lab["name"]
    path = target.route.replace("{laboratory_id}", quote(lab_id, safe="")) if lab_id else target.route
    verb = {"create":"POST", "edit":"PUT", "delete":"DELETE"}[operation]
    if operation != "create":
        if target.collection == "service_prices" and not target.lab_price and operation == "delete":
            # Guard against deactivating a component of an active package; never accept a bulk list.
            path = "/api/service-prices/bulk"
            body = {"ids":[identity]}
        else:
            path += "/" + quote(identity, safe="")
    return operation_id, identity, verb, path, body


async def mutate_catalog(request, section, arguments, grant, current, db, clinic):
    from .api import authenticate, now
    mutation = section.mutation
    # Duplicates return the same result even if the referenced row is now deactivated.
    try:
        operation_id = str(UUID(arguments["operation_id"]))
        digest = sha256(json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()
    except (KeyError, TypeError, ValueError, AttributeError):
        fail(422, "INVALID_ARGUMENTS")
    key = sha256((clinic + ":" + grant["_id"] + ":" + operation_id).encode()).hexdigest()
    old = await db.mcp_catalog_audit.find_one({"_id": key})
    if old:
        if old.get("tool") == section.tool_name and old.get("digest") == digest and old.get("state") == "completed":
            return {**old["result"], "duplicate": True}
        fail(409, "CATALOG_OPERATION_ALREADY_ATTEMPTED")
    operation_id, identity, verb, path, body = await prepare_action(db, mutation, arguments, clinic)
    # Enforce concrete route existence before reserving the write. No path supplied by a model.
    if not any(isinstance(route, APIRoute) and verb in route.methods and route.path_regex.fullmatch(path)
               for route in request.app.routes):
        fail(503, "RESOURCE_UNAVAILABLE")
    latest, _, fresh = await authenticate(request)
    if latest["_id"] != grant["_id"] or section not in fresh:
        fail(403, "FORBIDDEN")
    try:
        await db.mcp_catalog_audit.insert_one({"_id": key, "connection_id": grant["_id"], "clinic_id": clinic, "tool":section.tool_name,
             "digest":digest, "state":"pending", "created_at":now(), "resource":arguments["resource"]})
    except DuplicateKeyError:
        fail(409, "CATALOG_OPERATION_ALREADY_ATTEMPTED")
    user = UserInDB(id=grant["owner_id"], full_name=current.get("full_name") or "MCP", role=UserRole.ADMIN,
                    is_active=True, permissions=list(section.permissions), hashed_password="internal-mcp-not-a-password")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://mcp-internal",
                                     follow_redirects=False, timeout=15) as client:
            with internal_principal(user, warehouse_preparation=section.key.startswith("warehouse_material_")) as credential:
                async with client.stream(verb, path, json=body, headers={"Authorization":"Bearer "+credential}) as response:
                    if response.status_code not in (200, 201):
                        status = response.status_code
                        if 400 <= status < 500:
                            await db.mcp_catalog_audit.update_one({"_id":key},{"$set":{"state":"rejected","updated_at":now()}})
                            fail(status if status in {400,401,403,404,409,422} else 409, "CATALOG_OPERATION_REJECTED")
                        raise RuntimeError("Catalog route returned server error")
                    if response.headers.get("content-type", "").split(";")[0] != "application/json":
                        raise ValueError("Invalid response content type")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(raw)+len(chunk)>128_000:
                            raise ValueError("Response exceeds limit")
                        raw.extend(chunk)
        value=json.loads(raw)
        if mutation.operation == "create":
            try:
                identity = safe_identity(value["id"])
            except (HTTPException, KeyError, TypeError):
                raise ValueError("Missing valid created record identity") from None
        if mutation.operation == "delete" and isinstance(value,dict) and "deleted_count" in value and value["deleted_count"] != 1:
            raise ValueError("No matching entry deactivated")
        result={"status":{"create":"created","edit":"updated","delete":"deactivated"}[mutation.operation],
                "resource":arguments["resource"],"id":identity,"duplicate":False}
    except HTTPException:
        raise
    except Exception:
        await db.mcp_catalog_audit.update_one({"_id":key},{"$set":{"state":"unknown","updated_at":now()}})
        fail(502, "CATALOG_OUTCOME_UNKNOWN")
    await db.mcp_catalog_audit.update_one({"_id":key},{"$set":{"state":"completed","result":result,"updated_at":now()}})
    return result
