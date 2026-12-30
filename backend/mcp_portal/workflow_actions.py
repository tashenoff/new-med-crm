"""Explicit warehouse workflow dispatcher; no caller-chosen URL or role."""
import json
from hashlib import sha256
from uuid import UUID
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from models.auth import UserInDB, UserRole
from reporting.internal_principal import internal_principal
from services.module_control import marketplace_status, transition
from .catalog_actions import safe_identity

def fail(status, code):
    raise HTTPException(status, detail={"code":code})

def bounded_status(value):
    # Large legacy lists must not make the state/transition unusable.
    result = dict(value)
    result["pending_count"] = len(result["pending"])
    result["pending"] = result["pending"][:100]
    return result

async def run_workflow(request, section, arguments, grant, current, sections, db, clinic):
    from .api import authenticate, now
    spec = section.workflow
    try:
        if type(arguments) is not dict or (section.action and arguments.get("confirmed") is not True):
            raise ValueError()
        data = spec.model.model_validate(arguments).model_dump(exclude_none=True)
        digest = sha256(json.dumps(arguments,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    except (ValidationError, TypeError, ValueError):
        fail(422,"INVALID_ARGUMENTS")
    if not section.action:
        value = bounded_status(await marketplace_status(db))
        latest, _, fresh = await authenticate(request)
        if latest["_id"] != grant["_id"] or section not in fresh:
            fail(403,"FORBIDDEN")
        return value

    operation_id = str(UUID(data.pop("operation_id")))
    data.pop("confirmed")
    key = sha256((clinic+":"+grant["_id"]+":"+operation_id).encode()).hexdigest()
    audit = db.mcp_workflow_audit
    previous = await audit.find_one({"_id":key})
    if previous:
        if previous.get("tool")==spec.tool and previous.get("digest")==digest and previous.get("state")=="completed":
            return {**previous["result"], "duplicate":True}
        fail(409,"WAREHOUSE_OPERATION_ALREADY_ATTEMPTED")

    # The real owner has been verified as active super-admin by authenticate.
    # Only the narrow module service receives that role, never the REST bridge.
    permitted = set(section.permissions)
    if "finance" in {x.key for x in sections}:
        permitted.add("finance_view")
    user = UserInDB(id=grant["owner_id"], full_name=current.get("full_name") or "MCP",
        role=UserRole.SUPER_ADMIN if section.key=="marketplace_transition" else UserRole.ADMIN,
        is_active=True, permissions=sorted(permitted), hashed_password="internal-mcp-not-a-password")
    path = "/api/warehouse/commands"
    body = None
    if section.key in {"warehouse_operations","warehouse_configuration"}:
        body = {"operation_id":key, **data["command"]}
    elif section.key=="warehouse_reversal":
        # The source journal is immutable, so this check cannot race with an edit.
        if not await db.warehouse_journal_v1.find_one({"_id":data["original_id"],"kind":"writeoff","location_id":data["location_id"]}):
            fail(409,"WAREHOUSE_CONFLICT_RECHECK")
        body = {"operation_id":key,"kind":"reverse",**data}
    elif section.key=="warehouse_material_restore":
        path = "/api/materials/"+quote(safe_identity(data["id"]),safe="")+"/restore"
    elif section.key!="marketplace_transition":
        fail(403,"FORBIDDEN")

    latest, _, fresh = await authenticate(request)
    if latest["_id"] != grant["_id"] or section not in fresh:
        fail(403,"FORBIDDEN")
    try:
        await audit.insert_one({"_id":key,"connection_id":grant["_id"],"clinic_id":clinic,
            "tool":spec.tool,"digest":digest,"state":"pending","created_at":now()})
    except DuplicateKeyError:
        fail(409,"WAREHOUSE_OPERATION_ALREADY_ATTEMPTED")
    try:
        if section.key=="marketplace_transition":
            value = bounded_status(await transition(db,user,data["action"],data["revision"],True,data["reconciled"]))
            result = {"status":"changed",**value}
        else:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app),
                base_url="http://mcp-internal",follow_redirects=False,timeout=15) as client:
                with internal_principal(user,warehouse_preparation=True) as credential:
                    response = await client.post(path,json=body,headers={"Authorization":"Bearer "+credential})
            if response.status_code not in (200,201):
                if 400<=response.status_code<500:
                    raise HTTPException(response.status_code)
                raise RuntimeError("Warehouse route outcome unknown")
            if len(response.content)>512_000:
                raise ValueError("Warehouse response too large")
            value = response.json()
            if section.key=="warehouse_material_restore":
                if value.get("id")!=data["id"] or value.get("is_active") is not True:
                    raise ValueError("Missing restored identity")
                result = {"status":"restored","id":value["id"]}
            else:
                if type(value.get("_id")) is not int or value.get("kind")!=body["kind"]:
                    raise ValueError("Missing journal identity")
                result = {"status":"recorded","event_id":value["_id"],"kind":value["kind"],
                    **{k:value[k] for k in ("location_id","target_location_id","counts","config","original_id") if k in value}}
    except HTTPException as error:
        # Most 4xx errors are definite validation/concurrency failures.
        if error.status_code in {400,401,403,404,409,422}:
            await audit.update_one({"_id":key},{"$set":{"state":"rejected","updated_at":now()}})
            fail(error.status_code, "FORBIDDEN" if error.status_code in (401,403) else
                 "WAREHOUSE_CONFLICT_RECHECK" if error.status_code==409 else "WAREHOUSE_OPERATION_REJECTED")
        await audit.update_one({"_id":key},{"$set":{"state":"unknown","updated_at":now()}})
        fail(502,"WAREHOUSE_OUTCOME_UNKNOWN")
    except Exception:
        await audit.update_one({"_id":key},{"$set":{"state":"unknown","updated_at":now()}})
        fail(502,"WAREHOUSE_OUTCOME_UNKNOWN")
    result["duplicate"]=False
    await audit.update_one({"_id":key},{"$set":{"state":"completed","result":result,"updated_at":now()}})
    return result
