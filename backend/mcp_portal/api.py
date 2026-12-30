"""Marketplace-managed MCP credentials and a bounded, scoped normal-API bridge."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
import secrets
from string import Formatter
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr
from pymongo.errors import DuplicateKeyError

from clinic_boundary import assert_single_clinic
from database import db
from models.auth import UserRole, UserInDB
from permission_policy import effective_permissions
from routers.auth import get_current_active_user
from services.module_control import module_mode
from reporting.internal_principal import internal_principal
from reporting.portal_catalog import SECTIONS, BY_KEY, PORTAL_TOOLS, PORTAL_ACCESS_PATH, PORTAL_CALL_PATH, PORTAL_TOKEN_PREFIX, WAREHOUSE_KEYS, PREPARATION_KEYS, DEPENDENCIES
from reporting.live_access import API_ORIGIN

router = APIRouter(tags=["MCP marketplace"])
MAX_CONNECTIONS = 50
LIFETIME_SECONDS = 30 * 24 * 60 * 60
MAX_BYTES = 128_000


def now():
    return int(datetime.now(timezone.utc).timestamp())


def clinic_id():
    return os.environ.get("APP_CLINIC_ID", os.environ.get("CONSENT_CLINIC_ID", "clinic"))


def fail(status, code):
    raise HTTPException(status, detail={"code": code})


def no_store(response):
    response.headers["Cache-Control"] = "no-store"


class GrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr
    sections: list[StrictStr]
    confirmed: StrictBool


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr
    arguments: dict


async def owner(owner_id):
    # Current role and explicit grants are checked on every MCP request.
    rows = await db.users.find({"$or": [{"id": owner_id}, {"_id": owner_id}]},
        {"id": 1, "_id": 1, "role": 1, "is_active": 1, "clinic_id": 1,
         "password_expires_at": 1, "full_name": 1}).limit(2).to_list(2)
    staff = await db.staff.find({"_id": owner_id},
        {"_id": 1, "user_id": 1, "role": 1, "is_active": 1, "clinic_id": 1,
         "custom_permissions": 1, "permission_mode": 1}).limit(2).to_list(2)
    if len(rows) != 1 or len(staff) != 1:
        fail(403, "OWNER_UNAVAILABLE")
    user, member = rows[0], staff[0]
    if (user.get("is_active") is not True or member.get("is_active") is not True
            or str(user.get("id") or user["_id"]) != owner_id or member.get("user_id") not in (None, owner_id)
            or user.get("role") != "super_admin" or member.get("role") != "super_admin"
            or any(item.get("clinic_id", clinic_id()) != clinic_id() for item in (user, member))):
        fail(403, "OWNER_UNAVAILABLE")
    expires = user.get("password_expires_at")
    if expires is not None:
        if not isinstance(expires, datetime):
            fail(403, "OWNER_UNAVAILABLE")
        expires = expires.replace(tzinfo=timezone.utc) if expires.tzinfo is None else expires
        if expires.timestamp() <= now():
            fail(403, "OWNER_UNAVAILABLE")
    return user, set(effective_permissions(member))


async def manager(user):
    if not user.is_active or user.role != UserRole.SUPER_ADMIN:
        fail(403, "FORBIDDEN")
    await assert_single_clinic(db)
    return await owner(user.id)


def validate_grant(body, permissions):
    selected = body.sections
    if (body.confirmed is not True or not body.name.strip() or len(body.name.strip()) > 80
            or not selected or len(selected) != len(set(selected)) or set(selected) - set(BY_KEY)):
        fail(422, "INVALID_GRANT")
    if "whatsapp_reply" in selected and "whatsapp" not in selected:
        fail(422, "WHATSAPP_READ_REQUIRED")
    if any(key in selected and dependency not in selected for key, dependency in DEPENDENCIES.items()):
        fail(422, "REQUIRED_READ_SECTION")
    if any(not set(BY_KEY[key].permissions) <= permissions for key in selected):
        fail(403, "OWNER_PERMISSION_REQUIRED")
    return [section.key for section in SECTIONS if section.key in selected]


def public(row):
    return {"id": row["_id"], "name": row["name"], "sections": row["sections"],
            "active": row["active"] and row["expires_at"] > now(), "expires_at": row["expires_at"],
            "created_at": row["created_at"]}


def available_section(key, mode):
    return key not in WAREHOUSE_KEYS or mode=="active" or (mode=="preparation" and key in PREPARATION_KEYS)


def effective_sections(selected, permissions, mode):
    allowed = {item.key for item in SECTIONS if item.key in selected
               and set(item.permissions) <= permissions and available_section(item.key, mode)}
    # Preserve the old active-only warehouse grant unless the owner explicitly
    # selects the new marketplace read scope for preparation access.
    if mode == "preparation" and "marketplace" not in allowed:
        allowed -= WAREHOUSE_KEYS
    return [item for item in SECTIONS if item.key in allowed
            and (item.key not in DEPENDENCIES or DEPENDENCIES[item.key] in allowed)]


async def usable_sections(grant, permissions):
    mode = await module_mode(db) if set(grant["sections"]) & WAREHOUSE_KEYS else None
    return effective_sections(grant["sections"], permissions, mode)


@router.get("/api/modules/mcp")
async def marketplace(response: Response, user=Depends(get_current_active_user)):
    no_store(response)
    _, permissions = await manager(user)
    base = {"owner_id": user.id, "clinic_id": clinic_id()}
    rows = await db.mcp_connections.find({**base, "active": True, "expires_at": {"$gt": now()}},
        {"token_hash": 0}).sort("created_at", -1).limit(MAX_CONNECTIONS).to_list(MAX_CONNECTIONS)
    rows += await db.mcp_connections.find({**base, "$or": [{"active": False}, {"expires_at": {"$lte": now()}}]},
        {"token_hash": 0}).sort("created_at", -1).limit(20).to_list(20)
    mode = await module_mode(db)
    return {"url": API_ORIGIN + "/api/reporting/mcp",
            "sections": [{"key": item.key, "group": item.group, "title": item.title, "action": item.action, "action_kind": item.action_kind,
                          "allowed": set(item.permissions) <= permissions,
                          "available": available_section(item.key, mode)}
                         for item in SECTIONS],
            "connections": [{**public(row), "effective_sections": [
                item.key for item in effective_sections(row["sections"], permissions, mode)
                if row.get("active") and row["expires_at"] > now()
            ]} for row in rows]}


@router.post("/api/modules/mcp")
async def create_connection(body: GrantRequest, response: Response, user=Depends(get_current_active_user)):
    no_store(response)
    _, permissions = await manager(user)
    sections = validate_grant(body, permissions)
    if await db.mcp_connections.count_documents({"owner_id": user.id, "active": True, "expires_at": {"$gt": now()}}) >= MAX_CONNECTIONS:
        fail(409, "CONNECTION_LIMIT")
    # Index is created only when a clinic explicitly creates a connection.
    await db.mcp_connections.create_index("token_hash", unique=True)
    token = PORTAL_TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = {"_id": str(uuid4()), "name": body.name.strip(), "owner_id": user.id,
           "clinic_id": clinic_id(), "token_hash": sha256(token.encode()).hexdigest(),
           "sections": sections, "active": True, "created_at": now(), "expires_at": now() + LIFETIME_SECONDS}
    await db.mcp_connections.insert_one(row)
    return {"connection": public(row), "token": token, "url": API_ORIGIN + "/api/reporting/mcp"}


@router.patch("/api/modules/mcp/{connection_id}")
async def edit_connection(connection_id: str, body: GrantRequest, response: Response, user=Depends(get_current_active_user)):
    no_store(response)
    _, permissions = await manager(user)
    sections = validate_grant(body, permissions)
    result = await db.mcp_connections.update_one({"_id": connection_id, "owner_id": user.id,
        "clinic_id": clinic_id(), "active": True, "expires_at": {"$gt": now()}},
        {"$set": {"sections": sections, "name": body.name.strip(), "updated_at": now()}})
    if result.matched_count != 1:
        fail(404, "CONNECTION_UNAVAILABLE")
    return {"updated": True}


@router.delete("/api/modules/mcp/{connection_id}")
async def revoke_connection(connection_id: str, response: Response, user=Depends(get_current_active_user)):
    no_store(response)
    await manager(user)
    result = await db.mcp_connections.update_one({"_id": connection_id, "owner_id": user.id, "clinic_id": clinic_id()},
                                                 {"$set": {"active": False, "revoked_at": now()}})
    if result.matched_count != 1:
        fail(404, "CONNECTION_UNAVAILABLE")
    return {"revoked": True}


async def authenticate(request):
    headers = request.headers.getlist("authorization")
    if len(headers) != 1 or not re.fullmatch(r"Bearer mcpk_[A-Za-z0-9_-]{43}", headers[0]):
        fail(401, "AUTH_REQUIRED")
    grants = await db.mcp_connections.find({"token_hash": sha256(headers[0][7:].encode()).hexdigest(),
        "clinic_id": clinic_id(), "active": True, "expires_at": {"$gt": now()}},
        {"token_hash": 0}).limit(2).to_list(2)
    if len(grants) != 1:
        fail(403, "FORBIDDEN")
    grant = grants[0]
    if (type(grant.get("sections")) is not list or not grant["sections"]
            or len(set(grant["sections"])) != len(grant["sections"]) or set(grant["sections"]) - set(BY_KEY)):
        fail(403, "FORBIDDEN")
    await assert_single_clinic(db)
    user, permissions = await owner(grant["owner_id"])
    sections = await usable_sections(grant, permissions)
    if not sections:
        fail(403, "FORBIDDEN")
    return grant, user, sections


@router.get(PORTAL_ACCESS_PATH)
async def access(request: Request, response: Response):
    no_store(response)
    if request.query_params:
        fail(422, "INVALID_ARGUMENTS")
    _, _, sections = await authenticate(request)
    return {"allowed_tools": [section.tool_name for section in sections]}


def route_arguments(app, path, arguments):
    route = next((route for route in app.routes if isinstance(route, APIRoute)
                  and route.path == path and "GET" in route.methods), None)
    if route is None:
        fail(503, "RESOURCE_UNAVAILABLE")
    path_values, query = arguments.get("path", {}), arguments.get("query", {})
    names = {name for _, name, _, _ in Formatter().parse(path) if name is not None}
    if type(path_values) is not dict or set(path_values) != names or type(query) is not dict or len(query) > 30:
        fail(422, "INVALID_ARGUMENTS")
    safe = {}
    for key, value in path_values.items():
        if (type(value) is not str or not 1 <= len(value) <= 200 or value in (".", "..")
                or any(c in value for c in ("/", chr(92), "%", "?", "#")) or any(ord(c) < 32 for c in value)):
            fail(422, "INVALID_ARGUMENTS")
        safe[key] = quote(value, safe="")
    # Only documented parameters of the reviewed normal API route.
    allowed = {field.alias for field in route.dependant.query_params}
    if set(query) - allowed:
        fail(422, "INVALID_ARGUMENTS")
    query = dict(query)
    for key, value in query.items():
        if type(value) not in (str, int, bool) or isinstance(value, str) and len(value) > 500:
            fail(422, "INVALID_ARGUMENTS")
        if key in {"limit", "page_size", "per_page", "skip", "offset", "page"}:
            try:
                low, high = (0, 100_000) if key in {"skip", "offset"} else ((1, 1000) if key == "page" else (1, 100))
                if type(value) is bool or not low <= int(value) <= high:
                    fail(422, "PAGE_LIMIT")
            except (ValueError, TypeError):
                fail(422, "PAGE_LIMIT")
    if "limit" in allowed:
        query.setdefault("limit", 100)
    return path.format(**safe), query


async def read_resource(request, section, arguments, grant, current, sections):
    if (type(arguments) is not dict or set(arguments) - {"resource", "path", "query"}
            or type(arguments.get("resource")) is not str
            or arguments["resource"] not in {"catalog", *section.resources}):
        fail(422, "INVALID_ARGUMENTS")
    if arguments["resource"] == "catalog":
        if set(arguments) != {"resource"}:
            fail(422, "INVALID_ARGUMENTS")
        resources = []
        for name, template in section.resources.items():
            route = next((route for route in request.app.routes if isinstance(route, APIRoute)
                          and route.path == template and "GET" in route.methods), None)
            if route is not None:
                resources.append({"resource": name,
                    "path": [field.alias for field in route.dependant.path_params],
                    "query": [{"name": field.alias, "required": field.required}
                              for field in route.dependant.query_params]})
        return {"resources": resources}
    path, query = route_arguments(request.app, section.resources[arguments["resource"]], arguments)
    # The normal REST route gets a reduced principal, not the super-admin bypass.
    # Cross-section response redaction sees only explicitly selected permissions.
    permitted = set(section.permissions)
    granted_keys = {item.key for item in sections}
    for key, permission in (("patients", "patients_view"), ("finance", "finance_view"), ("payroll", "payroll_view")):
        if key in granted_keys:
            permitted.add(permission)
    permitted = sorted(permitted)
    user = UserInDB(id=grant["owner_id"], full_name=current.get("full_name") or "MCP", role=UserRole.ADMIN,
                    is_active=True, permissions=permitted, hashed_password="internal-mcp-not-a-password")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://mcp-internal",
                                 follow_redirects=False, timeout=15) as client:
        with internal_principal(user, clinic_cash=(section.key == "finance_cash" and
                path == "/api/reports/services-report/operations"), warehouse_preparation=section.key=="warehouse") as credential:
            async with client.stream("GET", path, params=query, headers={"Authorization": "Bearer " + credential}) as result:
                if result.status_code != 200:
                    fail(result.status_code if result.status_code in {400, 401, 403, 404, 409, 422} else 503,
                         "RESOURCE_DENIED" if result.status_code in {401, 403} else "RESOURCE_UNAVAILABLE")
                if result.headers.get("content-type", "").split(";")[0] != "application/json":
                    fail(502, "RESOURCE_CONTRACT_INVALID")
                raw = bytearray()
                async for chunk in result.aiter_bytes():
                    if len(raw) + len(chunk) > MAX_BYTES:
                        fail(413, "NARROW_FILTERS_REQUIRED")
                    raw.extend(chunk)
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        fail(502, "RESOURCE_CONTRACT_INVALID")


async def reply_whatsapp(request, arguments, grant):
    if (type(arguments) is not dict or set(arguments) != {"message_id", "text"}
            or type(arguments["message_id"]) is not str or not 1 <= len(arguments["message_id"]) <= 200
            or type(arguments["text"]) is not str or not 1 <= len(arguments["text"].strip()) <= 2000):
        fail(422, "INVALID_ARGUMENTS")
    # Recipient and channel are resolved from the existing incoming conversation.
    # The model cannot provide an arbitrary recipient, channel, media URL or broadcast.
    messages = await db.wazzup_messages.find({"message_id": arguments["message_id"], "direction": "incoming"},
        {"_id": 0, "message_id": 1, "phone": 1, "channel_id": 1}).limit(2).to_list(2)
    if len(messages) != 1 or not messages[0].get("phone") or not messages[0].get("channel_id"):
        fail(404, "INBOUND_MESSAGE_NOT_FOUND")
    message = messages[0]
    if not re.fullmatch(r"\+?[0-9]{7,15}", message["phone"]) or not isinstance(message["channel_id"], str):
        fail(422, "INVALID_CONVERSATION")
    # Recheck the current grant immediately before the non-idempotent provider call.
    latest, _, sections = await authenticate(request)
    if latest["_id"] != grant["_id"] or "whatsapp_reply" not in {item.key for item in sections}:
        fail(403, "FORBIDDEN")
    text = arguments["text"].strip()
    key = sha256((clinic_id() + ":" + message["message_id"] + ":" + message["channel_id"]).encode()).hexdigest()
    digest = sha256(text.encode()).hexdigest()
    try:
        await db.mcp_reply_audit.insert_one({"_id": key, "connection_id": grant["_id"], "message_id": message["message_id"],
            "text_hash": digest, "state": "pending", "created_at": now()})
    except DuplicateKeyError:
        previous = await db.mcp_reply_audit.find_one({"_id": key})
        if (previous and previous.get("connection_id") == grant["_id"] and previous.get("text_hash") == digest
                and previous.get("state") == "sent"):
            return {"status": "sent", "message_id": previous["outbound_id"], "duplicate": True}
        fail(409, "REPLY_ALREADY_ATTEMPTED")
    from services.wazzup_service import wazzup_service
    from models.wazzup import SendMessageRequest
    try:
        result = await wazzup_service.send_message(SendMessageRequest(phone=message["phone"],
            channel_id=message["channel_id"], text=text))
        if not result.id:
            raise ValueError("Missing provider message id")
    except Exception:
        # Never retry automatically: the provider may have accepted a message before timeout.
        await db.mcp_reply_audit.update_one({"_id": key}, {"$set": {"state": "unknown", "updated_at": now()}})
        fail(502, "REPLY_DELIVERY_UNKNOWN")
    await db.mcp_reply_audit.update_one({"_id": key},
        {"$set": {"state": "sent", "outbound_id": result.id, "updated_at": now()}})
    return {"status": "sent", "message_id": result.id, "duplicate": False}


@router.post(PORTAL_CALL_PATH)
async def call(body: ToolRequest, request: Request, response: Response):
    no_store(response)
    if request.query_params:
        fail(422, "INVALID_ARGUMENTS")
    grant, current, sections = await authenticate(request)
    section = PORTAL_TOOLS.get(body.name)
    if section is None or section not in sections:
        fail(403, "FORBIDDEN")
    if section.workflow:
        from .workflow_actions import run_workflow
        result = await run_workflow(request, section, body.arguments, grant, current, sections, db, clinic_id())
    elif section.mutation:
        from .catalog_actions import mutate_catalog
        result = await mutate_catalog(request, section, body.arguments, grant, current, db, clinic_id())
    elif section.action:
        result = await reply_whatsapp(request, body.arguments, grant)
    else:
        result = await read_resource(request, section, body.arguments, grant, current, sections)
        # Recheck revocation and module state before returning business data.
        latest, _, fresh = await authenticate(request)
        if latest["_id"] != grant["_id"] or section not in fresh or not set(item.key for item in sections) <= set(item.key for item in fresh):
            fail(403, "FORBIDDEN")
    return {"result": result}
