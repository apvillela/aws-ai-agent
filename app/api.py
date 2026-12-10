"""
HTTP entry points: the demo lead endpoint, the HubSpot OAuth install, the HubSpot webhook
and a small admin surface.

Everything does the minimum and hands off to the queue. Scoring happens in the worker, so
a request never waits on the Receita, a website or Gemini.
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import cnpj
import db
import hubspot as hs
import scoring

API_KEY = os.environ.get("API_KEY", "")
EMAIL_REGEX = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

# Optional override when a proxy rewrites the host or path HubSpot signed.
WEBHOOK_URL_OVERRIDE = os.environ.get("WEBHOOK_URL", "")
MAX_SIGNATURE_AGE = 300  # 5 minutes, per HubSpot's replay window
STATE_MAX_AGE = 600

# Only creation events start an enrichment. Subscribing to contact.propertyChange would let
# the CRM sync job's own write-back re-trigger enrichment in an endless loop.
CREATION_EVENTS = {"contact.creation"}
CONTACT_OBJECT_TYPE = "0-1"

app = FastAPI(title="Sentinel")


def _authorized(request: Request) -> bool:
    # Fails closed: an unset API_KEY rejects everything rather than opening the endpoint.
    given = request.headers.get("x-api-key", "").encode("utf-8", "replace")
    return bool(API_KEY) and hmac.compare_digest(given, API_KEY.encode())


@app.get("/health")
def health() -> dict:
    db.conn().execute("SELECT 1")
    return {"ok": True}


# ── POST /leads (demo tenant) ─────────────────────────────────────────────────

def validate_payload(body: object) -> tuple[list[str], dict | None]:
    if not isinstance(body, dict):
        return ["Request body must be a JSON object"], None
    errors = []
    email = body.get("contact_email")
    if not isinstance(email, str) or not EMAIL_REGEX.match(email.strip()):
        errors.append("contact_email is required and must be a valid email address")
    raw_cnpj = body.get("cnpj")
    if raw_cnpj not in (None, "") and not cnpj.valid(str(raw_cnpj)):
        errors.append("cnpj has invalid check digits")
    employees = body.get("numemployees")
    if employees is not None and (not isinstance(employees, int) or isinstance(employees, bool)
                                  or not 0 <= employees <= 10_000_000):
        errors.append("numemployees must be an integer between 0 and 10000000")
    for key in ("company_name", "industry", "contact_name"):
        if body.get(key) is not None and not isinstance(body[key], str):
            errors.append(f"{key} must be a string")
    if errors:
        return errors, None
    return [], {
        "contact_email": email.strip().lower(),
        "cnpj": cnpj.digits(str(raw_cnpj)) if raw_cnpj else None,
        "company_name": (body.get("company_name") or "").strip() or None,
        "industry": (body.get("industry") or "").strip().lower() or None,
        "contact_name": (body.get("contact_name") or "").strip() or None,
        "numemployees": employees,
    }


def _queue_lead(lead: dict) -> JSONResponse:
    tenant = db.get_tenant(1)
    message = {"lead_id": str(uuid.uuid4()), **lead, "source": "api",
               "received_at": datetime.now(timezone.utc).isoformat()}
    result = db.enqueue_leads(tenant, [message])
    if not result["queued"]:
        return JSONResponse({"error": "Lead quota exceeded", "detail": result["warning"]}, status_code=429)
    print(json.dumps({"lead_id": message["lead_id"], "action": "queued"}))
    return JSONResponse({"lead_id": message["lead_id"], "message": "Lead accepted and queued for enrichment"},
                        status_code=202)


@app.post("/leads")
async def post_leads(request: Request) -> JSONResponse:
    if not _authorized(request):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    try:
        body = json.loads(await request.body() or b"{}")
    except json.JSONDecodeError:
        return JSONResponse({"error": "Invalid JSON in request body"}, status_code=400)
    errors, lead = validate_payload(body)
    if errors or lead is None:
        return JSONResponse({"errors": errors}, status_code=400)
    try:
        return await run_in_threadpool(_queue_lead, lead)
    except Exception as exc:
        print(f"ERROR queueing lead: {type(exc).__name__}: {exc}")
        return JSONResponse({"error": "Internal server error"}, status_code=500)


# ── OAuth install ─────────────────────────────────────────────────────────────
#
# Stateless CSRF protection: the state is a timestamped nonce signed with the client
# secret, so no session store is needed between /install and the callback.

def _sign(message: str) -> str:
    return hmac.new(hs.client_secret().encode(), message.encode(), hashlib.sha256).hexdigest()


def make_state() -> str:
    payload = f"{int(time.time())}.{secrets.token_urlsafe(12)}"
    return f"{payload}.{_sign(payload)}"


def valid_state(state: str) -> bool:
    try:
        ts, nonce, sig = state.split(".")
        expected = _sign(f"{ts}.{nonce}").encode()
        return hmac.compare_digest(sig.encode("utf-8", "replace"), expected) and time.time() - int(ts) < STATE_MAX_AGE
    except (ValueError, KeyError, TypeError):
        return False


@app.get("/hubspot/install")
def hubspot_install() -> RedirectResponse:
    return RedirectResponse(hs.authorize_url(make_state()), status_code=302)


def _complete_install(code: str) -> dict:
    tokens = hs.exchange_code(code)
    tenant = db.install_tenant(
        int(tokens["hub_id"]), f"portal {tokens['hub_id']}", tokens["access_token"], tokens["refresh_token"],
        int(tokens.get("expires_in", 1800)), scoring.DEFAULT_ICP, scoring.DEFAULT_ICP["perfis"],
    )
    # Property creation runs in the worker: the callback must answer fast, and a retry
    # there is free if HubSpot hiccups.
    db.enqueue("install", [{"hub_id": tenant["hub_id"]}], tenant["id"])
    return tenant


@app.get("/hubspot/oauth/callback")
async def hubspot_callback(code: str = "", state: str = "", error: str = "") -> HTMLResponse:
    if error:
        return HTMLResponse(f"<h1>Instalação cancelada</h1><p>{html.escape(error[:100])}</p>", status_code=400)
    if not code or not valid_state(state):
        return HTMLResponse("<h1>Link de instalação inválido ou expirado</h1>", status_code=400)
    try:
        tenant = await run_in_threadpool(_complete_install, code)
    except Exception as exc:
        print(f"ERROR oauth callback: {type(exc).__name__}: {exc}")
        return HTMLResponse("<h1>Não foi possível concluir a instalação</h1><p>Tente de novo.</p>", status_code=502)
    print(f"Installed on portal {tenant['hub_id']} as tenant {tenant['id']}")
    return HTMLResponse(
        "<h1>Sentinel instalado</h1><p>Os próximos contatos novos vão receber score, prioridade e motivo. "
        "Pode fechar esta aba.</p>"
    )


# ── POST /hubspot/webhook ─────────────────────────────────────────────────────
#
# One URL for every installed portal; each event carries its portalId. HubSpot gives
# the endpoint 5 seconds, cannot send an API key (the HMAC v3 signature is the auth) and
# retries failures for 24 hours, so every path returns an explicit status.

def _valid_signature(request: Request, raw_body: str) -> bool:
    """Fails closed on anything unexpected, including a missing client secret."""
    try:
        signature = request.headers.get("x-hubspot-signature-v3")
        timestamp = request.headers.get("x-hubspot-request-timestamp")
        if not signature or not timestamp:
            print("Rejecting webhook: missing signature or timestamp header")
            return False
        if (time.time() * 1000) - int(timestamp) > MAX_SIGNATURE_AGE * 1000:
            print("Rejecting webhook: timestamp outside the replay window")
            return False
        url = WEBHOOK_URL_OVERRIDE or str(request.url)
        message = f"{request.method}{url}{raw_body}{timestamp}"
        expected = base64.b64encode(
            hmac.new(hs.client_secret().encode(), message.encode(), hashlib.sha256).digest()
        ).decode()
        return hmac.compare_digest(expected, signature)
    except Exception as exc:
        print(f"Rejecting webhook: signature check failed: {type(exc).__name__}: {exc}")
        return False


def _is_contact_creation(event: dict) -> bool:
    kind = event.get("subscriptionType")
    return kind in CREATION_EVENTS or (kind == "object.creation" and str(event.get("objectTypeId")) == CONTACT_OBJECT_TYPE)


def _is_privacy_deletion(event: dict) -> bool:
    kind = event.get("subscriptionType")
    return kind == "contact.privacyDeletion" or (
        kind == "object.privacyDeletion" and str(event.get("objectTypeId")) == CONTACT_OBJECT_TYPE)


def _handle_portal(hub_id: str, created: list[str], forgotten: list[str]) -> dict:
    tenant = db.tenant_by_hub(hub_id)
    if not tenant or tenant["status"] != "active":
        return {"portal": hub_id, "ignored": "not installed"}
    out: dict = {"portal": hub_id}
    if forgotten:
        out["forgotten"] = db.conn().execute(
            "DELETE FROM leads WHERE tenant_id = %s AND hubspot_contact_id = ANY(%s)", (tenant["id"], forgotten)
        ).rowcount
        # A job still waiting for this contact would otherwise score it again; finished or
        # dead ones keep their row (quota, dedup) but lose the contact's data.
        db.conn().execute(
            "DELETE FROM jobs WHERE tenant_id = %s AND status = 'pending' AND payload->>'hubspot_contact_id' = ANY(%s)",
            (tenant["id"], forgotten),
        )
        db.conn().execute(
            "UPDATE jobs SET payload = '{}'::jsonb WHERE tenant_id = %s AND payload->>'hubspot_contact_id' = ANY(%s)",
            (tenant["id"], forgotten),
        )
    if created:
        try:
            leads = [lead for lead in (hs.to_lead(c, tenant) for c in hs.get_contacts(tenant, created)) if lead]
        except hs.Uninstalled:
            db.uninstall_tenant(tenant["id"])
            return {"portal": hub_id, "ignored": "uninstalled"}
        result = hs.publish(tenant, leads)
        out.update(result, skipped=len(created) - len(leads))
    return out


def _resolve(by_portal: dict[str, dict[str, list[str]]]) -> JSONResponse:
    try:
        results = [_handle_portal(hub, ids["created"], ids["forgotten"]) for hub, ids in by_portal.items()]
    except Exception as exc:
        # An explicit 500 tells HubSpot to retry and says what broke.
        print(f"ERROR resolving contacts: {type(exc).__name__}: {exc}")
        return JSONResponse({"error": "Failed to resolve contacts"}, status_code=500)
    print(f"Webhook: {json.dumps(results)}")
    return JSONResponse({"portals": results})


@app.post("/hubspot/webhook")
async def hubspot_webhook(request: Request) -> JSONResponse:
    raw_body = (await request.body()).decode()
    if not _valid_signature(request, raw_body):
        return JSONResponse({"error": "Invalid signature"}, status_code=401)
    try:
        events = json.loads(raw_body)
    except json.JSONDecodeError:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    if not isinstance(events, list):
        events = [events]

    # Up to 100 events per delivery, possibly several portals and repeated objects.
    by_portal: dict[str, dict[str, list[str]]] = {}
    for e in events:
        if not isinstance(e, dict) or not e.get("objectId") or not e.get("portalId"):
            continue
        bucket = by_portal.setdefault(str(e["portalId"]), {"created": [], "forgotten": []})
        key = "created" if _is_contact_creation(e) else "forgotten" if _is_privacy_deletion(e) else None
        if key and str(e["objectId"]) not in bucket[key]:
            bucket[key].append(str(e["objectId"]))
    by_portal = {k: v for k, v in by_portal.items() if v["created"] or v["forgotten"]}
    if not by_portal:
        return JSONResponse({"queued": 0, "message": "No actionable events"})
    return await run_in_threadpool(_resolve, by_portal)


# ── Admin ─────────────────────────────────────────────────────────────────────

@app.post("/hubspot/disconnect")
async def hubspot_disconnect(request: Request) -> JSONResponse:
    """Disconnect a portal from our side: HubSpot uninstall + deletion of its data."""
    if not _authorized(request):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    try:
        hub_id = int((json.loads(await request.body() or b"{}") or {}).get("hub_id"))
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"error": "hub_id must be an integer"}, status_code=400)
    tenant = db.tenant_by_hub(hub_id)
    if not tenant or tenant["status"] != "active":
        return JSONResponse({"error": "Unknown portal"}, status_code=404)
    try:
        await run_in_threadpool(hs.disconnect, tenant)
    except hs.Uninstalled:
        await run_in_threadpool(db.uninstall_tenant, tenant["id"])
    return JSONResponse({"disconnected": hub_id})


@app.get("/tenants/{hub_id}/usage")
def tenant_usage(hub_id: int, request: Request) -> JSONResponse:
    if not _authorized(request):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    tenant = db.tenant_by_hub(hub_id)
    if not tenant:
        return JSONResponse({"error": "Unknown portal"}, status_code=404)
    usage = db.lead_usage(tenant["id"])
    spend = db.conn().execute(
        "SELECT coalesce(sum(cost_usd), 0) AS usd, coalesce(sum(calls), 0) AS calls FROM llm_usage "
        "WHERE tenant_id = %s AND day = current_date", (tenant["id"],)).fetchone()
    return JSONResponse({
        "status": tenant["status"], "leads_today": usage["day"], "leads_this_month": usage["month"],
        "monthly_quota": tenant["monthly_lead_quota"], "hard_cap": int(tenant["monthly_lead_quota"] * (1 + db.OVERAGE_TOLERANCE)),
        "llm_usd_today": float(spend["usd"]), "llm_calls_today": int(spend["calls"]),
        "llm_budget_usd": float(tenant["daily_llm_budget_usd"]),
    })
