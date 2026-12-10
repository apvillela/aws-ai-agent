"""
In-memory stand-in for the slice of the HubSpot API that Sentinel uses, so the whole
install → webhook → score → write-back → task flow runs without a HubSpot account.

    uvicorn fake_hubspot:app --app-dir scripts --port 9090
    HUBSPOT_API_BASE=http://localhost:9090 HUBSPOT_AUTHORIZE_URL=http://localhost:9090/oauth/authorize ...

Mirrors the documented contract (2026-09 paths, form-encoded token endpoint returning
hub_id, invalid_grant on a revoked refresh token, 409 on duplicate properties, task
association type 204). Test-only routes live under /_test.
"""

import itertools
import secrets
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse

V = "2026-09"
CLIENT_ID = "fake-client-id"
CLIENT_SECRET = "fake-client-secret"

app = FastAPI(title="fake HubSpot")
_ids = itertools.count(1000)
state: dict = {}


def reset() -> None:
    state.clear()
    state.update({
        "portals": {},        # hub_id -> {"contacts": {id: props}, "groups": set, "properties": {}, "tasks": []}
        "codes": {},          # auth code -> hub_id
        "access": {},         # access token -> hub_id
        "refresh": {},        # refresh token -> hub_id
        "installed": set(),
        "calls": [],
        "expires_in": 1800,
        "app_tokens": set(),  # client_credentials tokens (webhooks journal)
        "subscriptions": [],  # journal subscriptions
        "journal": [],        # [{"offset", "journalEvents", "publishedAt"}], oldest first
    })


reset()


def _portal(hub_id: int) -> dict:
    return state["portals"].setdefault(hub_id, {"contacts": {}, "groups": set(), "properties": {}, "tasks": []})


def _auth(request: Request) -> int | None:
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    hub = state["access"].get(token)
    state["calls"].append({"method": request.method, "path": request.url.path, "hub": hub})
    return hub


def _unauthorized() -> JSONResponse:
    return JSONResponse({"status": "error", "category": "INVALID_AUTHENTICATION"}, status_code=401)


def _issue(hub_id: int) -> dict:
    access, refresh = "acc-" + secrets.token_hex(8), "ref-" + secrets.token_hex(8)
    state["access"][access] = hub_id
    state["refresh"][refresh] = hub_id
    return {"token_type": "bearer", "access_token": access, "refresh_token": refresh, "hub_id": hub_id,
            "scopes": ["oauth", "crm.objects.contacts.read", "crm.objects.contacts.write",
                       "crm.schemas.contacts.write"], "expires_in": state["expires_in"]}


# ── OAuth ─────────────────────────────────────────────────────────────────────

@app.get("/oauth/authorize")
def authorize(request: Request, redirect_uri: str, hub_id: int = 4242):
    # The real page asks the user to pick a portal; here ?hub_id= picks it.
    code = "code-" + secrets.token_hex(6)
    state["codes"][code] = hub_id
    query = urlencode({"code": code, "state": request.query_params.get("state", "")})
    return RedirectResponse(f"{redirect_uri}?{query}", status_code=302)


@app.post(f"/oauth/{V}/token")
async def token(request: Request) -> JSONResponse:
    form = dict(await request.form())
    if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
        return JSONResponse({"error": "invalid_client"}, status_code=401)
    if form.get("grant_type") == "authorization_code":
        hub = state["codes"].pop(form.get("code"), None)
        if hub is None:
            return JSONResponse({"error": "invalid_grant", "error_description": "bad code"}, status_code=400)
        state["installed"].add(hub)
        return JSONResponse(_issue(hub))
    if form.get("grant_type") == "client_credentials":
        if "developer.webhooks_journal.read" not in (form.get("scope") or "").split():
            return JSONResponse({"error": "invalid_scope"}, status_code=400)
        token = "app-" + secrets.token_hex(8)
        state["app_tokens"].add(token)
        return JSONResponse({"token_type": "bearer", "access_token": token, "expires_in": 1800})
    if form.get("grant_type") == "refresh_token":
        hub = state["refresh"].get(form.get("refresh_token"))
        if hub is None or hub not in state["installed"]:
            return JSONResponse({"error": "invalid_grant", "error_description": "refresh token revoked",
                                 "status": "BAD_REFRESH_TOKEN"}, status_code=400)
        return JSONResponse(_issue(hub))
    return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)


@app.delete(f"/appinstalls/{V}/external-install")
def external_uninstall(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    state["installed"].discard(hub)
    for table in ("access", "refresh"):
        state[table] = {t: h for t, h in state[table].items() if h != hub}
    return JSONResponse(None, status_code=204)


# ── Properties ────────────────────────────────────────────────────────────────

@app.post(f"/crm/properties/{V}/contacts/groups")
async def create_group(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    body = await request.json()
    portal = _portal(hub)
    if body["name"] in portal["groups"]:
        return JSONResponse({"status": "error", "category": "OBJECT_ALREADY_EXISTS"}, status_code=409)
    portal["groups"].add(body["name"])
    return JSONResponse(body, status_code=201)


@app.post(f"/crm/properties/{V}/contacts")
async def create_property(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    body = await request.json()
    portal = _portal(hub)
    missing = [k for k in ("groupName", "name", "label", "type", "fieldType") if not body.get(k)]
    if missing or body["groupName"] not in portal["groups"] | {"contactinformation"}:
        return JSONResponse({"status": "error", "message": f"invalid property {missing}"}, status_code=400)
    if body["name"] in portal["properties"]:
        return JSONResponse({"status": "error", "category": "OBJECT_ALREADY_EXISTS"}, status_code=409)
    portal["properties"][body["name"]] = body
    return JSONResponse(body, status_code=201)


# ── Contacts ──────────────────────────────────────────────────────────────────

def _contact_out(cid: str, props: dict, wanted: list[str]) -> dict:
    return {"id": cid, "properties": {k: props.get(k) for k in wanted if k in props}}


@app.post(f"/crm/objects/{V}/contacts/batch/read")
async def batch_read(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    body = await request.json()
    contacts = _portal(hub)["contacts"]
    results = [_contact_out(i["id"], contacts[i["id"]], body.get("properties", []))
               for i in body["inputs"] if i["id"] in contacts]
    return {"status": "COMPLETE", "results": results}


@app.post(f"/crm/objects/{V}/contacts/search")
async def search(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    body = await request.json()
    contacts = _portal(hub)["contacts"]
    filters = [f for g in body.get("filterGroups", []) for f in g.get("filters", [])]
    rows = []
    for cid, props in contacts.items():
        ok = all(props.get(f["propertyName"]) in (None, "") if f["operator"] == "NOT_HAS_PROPERTY" else True
                 for f in filters)
        if ok:
            rows.append(_contact_out(cid, props, body.get("properties", [])))
    start = int(body.get("after") or 0)
    page = rows[start:start + int(body.get("limit", 100))]
    out = {"total": len(rows), "results": page}
    if start + len(page) < len(rows):
        out["paging"] = {"next": {"after": str(start + len(page))}}
    return out


@app.post(f"/crm/objects/{V}/contacts/batch/update")
async def batch_update(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    body = await request.json()
    portal = _portal(hub)
    for item in body["inputs"]:
        unknown = [k for k in item["properties"] if k.startswith("sentinel_") and k not in portal["properties"]]
        if unknown:
            return JSONResponse({"status": "error", "message": f"Property values were not valid: {unknown}"},
                                status_code=400)
        if item["id"] not in portal["contacts"]:
            return JSONResponse({"status": "error", "message": f"contact {item['id']} not found"}, status_code=400)
        portal["contacts"][item["id"]].update(item["properties"])
    return {"status": "COMPLETE", "results": [{"id": i["id"]} for i in body["inputs"]]}


# ── Tasks ─────────────────────────────────────────────────────────────────────

@app.post(f"/crm/objects/{V}/tasks")
async def create_task(request: Request):
    hub = _auth(request)
    if hub is None:
        return _unauthorized()
    body = await request.json()
    props = body.get("properties", {})
    if not props.get("hs_timestamp"):
        return JSONResponse({"status": "error", "message": "hs_timestamp is required"}, status_code=400)
    for assoc in body.get("associations", []):
        if assoc["types"][0].get("associationTypeId") != 204:
            return JSONResponse({"status": "error", "message": "task→contact must be type 204"}, status_code=400)
    task = {"id": str(next(_ids)), "properties": props, "associations": body.get("associations", [])}
    _portal(hub)["tasks"].append(task)
    return JSONResponse(task, status_code=201)


# ── Webhooks journal (app lifecycle) ──────────────────────────────────────────

def _app_auth(request: Request) -> bool:
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    state["calls"].append({"method": request.method, "path": request.url.path, "hub": "app"})
    return token in state["app_tokens"]


@app.get(f"/webhooks-journal/subscriptions/{V}")
def list_subscriptions(request: Request):
    if not _app_auth(request):
        return _unauthorized()
    return {"results": state["subscriptions"]}


@app.post(f"/webhooks-journal/subscriptions/{V}")
async def create_subscription(request: Request):
    if not _app_auth(request):
        return _unauthorized()
    body = await request.json()
    if body.get("subscriptionType") != "APP_LIFECYCLE_EVENT" or body.get("eventTypeId") not in ("4-1909196", "4-1916193"):
        return JSONResponse({"status": "error", "category": "VALIDATION_ERROR"}, status_code=400)
    sub = {"id": str(next(_ids)), "appId": 1, **body, "createdAt": datetime.now(timezone.utc).isoformat()}
    state["subscriptions"].append(sub)
    return JSONResponse(sub, status_code=201)


def _pointer(request: Request, entry: dict) -> dict:
    return {"url": f"{str(request.base_url).rstrip('/')}/_journal/files/{entry['offset']}",
            "expiresAt": datetime.now(timezone.utc).isoformat(), "currentOffset": entry["offset"]}


@app.get(f"/webhooks-journal/journal/{V}/earliest")
def journal_earliest(request: Request):
    if not _app_auth(request):
        return _unauthorized()
    if not state["journal"]:
        return JSONResponse(None, status_code=204)
    return _pointer(request, state["journal"][0])


@app.get(f"/webhooks-journal/journal/{V}/offset/{{offset}}/next")
def journal_next(offset: str, request: Request):
    if not _app_auth(request):
        return _unauthorized()
    offsets = [e["offset"] for e in state["journal"]]
    if offset not in offsets:
        return JSONResponse({"status": "error", "category": "OBJECT_NOT_FOUND"}, status_code=404)
    i = offsets.index(offset) + 1
    if i >= len(offsets):
        return JSONResponse(None, status_code=204)
    return _pointer(request, state["journal"][i])


@app.get("/_journal/files/{offset}")
def journal_file(offset: str):
    entry = next((e for e in state["journal"] if e["offset"] == offset), None)
    return entry or JSONResponse({"error": "expired"}, status_code=404)


# ── Test helpers ──────────────────────────────────────────────────────────────

@app.post("/_test/contacts/{hub_id}")
async def seed_contacts(hub_id: int, request: Request):
    """Body: [{"id": "1", "email": "...", ...}] → contacts with those properties."""
    for c in await request.json():
        _portal(hub_id)["contacts"][str(c.pop("id"))] = c
    return {"ok": True}


@app.post("/_test/revoke/{hub_id}")
def revoke(hub_id: int):
    """Simulate the customer uninstalling the app inside HubSpot."""
    state["installed"].discard(hub_id)
    state["access"] = {t: h for t, h in state["access"].items() if h != hub_id}
    return {"ok": True}


@app.post("/_test/uninstall/{hub_id}")
def uninstall_in_hubspot(hub_id: int):
    """The customer removes the app inside HubSpot: tokens die and, if subscribed, the journal records it."""
    revoke(hub_id)
    subscribed = any(s.get("eventTypeId") == "4-1916193" and s.get("portalId") in (hub_id, None)
                     for s in state["subscriptions"])
    if subscribed:
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        state["journal"].append({"offset": str(uuid.uuid4()), "publishedAt": now, "journalEvents": [{
            "type": "app_lifecycle_event", "occurredAt": now, "action": "APP_UNINSTALL", "portalId": hub_id,
            "eventTypeId": "4-1916193", "properties": {"hs_app_id": 1}}]})
    return {"ok": True, "journal": subscribed}


@app.post("/_test/reset")
def test_reset():
    reset()
    return {"ok": True}


@app.get("/_test/state")
def dump():
    return {
        "portals": {h: {"contacts": p["contacts"], "groups": sorted(p["groups"]),
                        "properties": sorted(p["properties"]), "tasks": p["tasks"]}
                    for h, p in state["portals"].items()},
        "installed": sorted(state["installed"]),
        "subscriptions": state["subscriptions"],
        "journal": state["journal"],
        "calls": state["calls"][-200:],
    }
