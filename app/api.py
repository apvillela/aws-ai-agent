"""
HTTP entry points: the public lead endpoint and the HubSpot webhook.

Both do the minimum and hand off to the queue. All scoring happens in the worker, so a
request never waits on Gemini.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

import db
import hubspot as hs

API_KEY = os.environ.get("API_KEY", "")
# Mirrors the old API Gateway usage plan: the demo endpoint spends Gemini quota.
DAILY_LEAD_QUOTA = int(os.environ.get("DAILY_LEAD_QUOTA", "100"))

VALID_BUDGET_SIGNALS = ("high", "medium", "low", "unknown")
EMAIL_REGEX = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

# Optional override when a proxy rewrites the host or path HubSpot signed.
WEBHOOK_URL_OVERRIDE = os.environ.get("WEBHOOK_URL", "")
MAX_SIGNATURE_AGE = 300  # 5 minutes, per HubSpot's replay window

# Only creation events are subscribed. Subscribing to contact.propertyChange would let
# the CRM sync job's own write-back re-trigger enrichment in an endless loop.
ACCEPTED_EVENTS = {"contact.creation"}

app = FastAPI(title="Sentinel")


@app.get("/health")
def health() -> dict:
    db.conn().execute("SELECT 1")
    return {"ok": True}


# ── POST /leads ───────────────────────────────────────────────────────────────

def validate_payload(body: object) -> tuple[list[str], dict | None]:
    if not isinstance(body, dict):
        return ["Request body must be a JSON object"], None

    errors = []

    def non_empty_str(key: str) -> bool:
        return isinstance(body.get(key), str) and body[key].strip() != ""

    if not non_empty_str("company_name"):
        errors.append("company_name is required and must be a non-empty string")
    if not non_empty_str("sector"):
        errors.append("sector is required and must be a non-empty string")

    size = body.get("company_size")
    if size is None:
        errors.append("company_size is required")
    # bool is an int subclass in Python; `true` must not pass as 1 employee.
    elif not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        errors.append("company_size must be a positive integer")

    budget = body.get("budget_signal")
    if not budget:
        errors.append("budget_signal is required")
    elif budget not in VALID_BUDGET_SIGNALS:
        errors.append(f"budget_signal must be one of: {', '.join(VALID_BUDGET_SIGNALS)}")

    email = body.get("contact_email")
    if not email or not isinstance(email, str):
        errors.append("contact_email is required")
    elif not EMAIL_REGEX.match(email):
        errors.append("contact_email must be a valid email address")

    if errors:
        return errors, None

    return [], {
        "company_name": body["company_name"].strip(),
        "sector": body["sector"].strip().lower(),
        "company_size": size,
        "budget_signal": budget,
        "contact_email": email.lower().strip(),
    }


def _queue_lead(lead: dict) -> JSONResponse:
    if db.enqueued_today("enrich") >= DAILY_LEAD_QUOTA:
        return JSONResponse({"error": "Daily quota exceeded"}, status_code=429)

    message = {
        "lead_id": str(uuid.uuid4()),
        **lead,
        "source": "api",
        "received_at": datetime.now(timezone.utc).isoformat(),
    }
    db.enqueue("enrich", [message])
    print(json.dumps({"lead_id": message["lead_id"], "action": "queued"}))
    return JSONResponse(
        {"lead_id": message["lead_id"], "message": "Lead accepted and queued for enrichment"},
        status_code=202,
    )


@app.post("/leads")
async def post_leads(request: Request) -> JSONResponse:
    # Fails closed: an unset API_KEY rejects everything rather than opening the endpoint.
    if not API_KEY or not hmac.compare_digest(request.headers.get("x-api-key", ""), API_KEY):
        return JSONResponse({"error": "Forbidden"}, status_code=403)

    try:
        body = json.loads(await request.body() or b"{}")
    except json.JSONDecodeError:
        return JSONResponse({"error": "Invalid JSON in request body"}, status_code=400)

    errors, lead = validate_payload(body)
    if errors:
        return JSONResponse({"errors": errors}, status_code=400)

    try:
        return await run_in_threadpool(_queue_lead, lead)
    except Exception as exc:
        print(f"ERROR queueing lead: {type(exc).__name__}: {exc}")
        return JSONResponse({"error": "Internal server error"}, status_code=500)


# ── POST /hubspot/webhook ─────────────────────────────────────────────────────
#
# HubSpot gives the endpoint 5 seconds and cannot send an API key: the HMAC v3
# signature is the auth. It retries any failure for 24 hours, so every path below
# returns an explicit status instead of raising.

def _valid_signature(request: Request, raw_body: str) -> bool:
    """Fails closed on anything unexpected, including a missing client secret."""
    try:
        signature = request.headers.get("x-hubspot-signature-v3")
        timestamp = request.headers.get("x-hubspot-request-timestamp")

        if not signature or not timestamp:
            print("Rejecting webhook: missing signature or timestamp header")
            return False

        # Reject stale requests before spending a comparison on them.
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


def _resolve_and_queue(contact_ids: list[str]) -> JSONResponse:
    try:
        leads = [lead for lead in map(hs.to_lead, hs.get_contacts(contact_ids)) if lead]
        queued = hs.publish(leads)
    except Exception as exc:
        # An explicit 500 tells HubSpot to retry and says what broke.
        print(f"ERROR resolving contacts: {type(exc).__name__}: {exc}")
        return JSONResponse({"error": "Failed to resolve contacts"}, status_code=500)

    skipped = len(contact_ids) - len(leads)
    print(f"Webhook: {len(contact_ids)} contact(s), {queued} queued, {skipped} skipped")
    return JSONResponse({"queued": queued, "skipped": skipped})


@app.post("/hubspot/webhook")
async def hubspot_webhook(request: Request) -> JSONResponse:
    raw_body = (await request.body()).decode()

    if not _valid_signature(request, raw_body):
        return JSONResponse({"error": "Invalid signature"}, status_code=401)

    try:
        notifications = json.loads(raw_body)
    except json.JSONDecodeError:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    if not isinstance(notifications, list):
        notifications = [notifications]

    # HubSpot batches up to 100 events per delivery and can repeat an object across
    # them; dict keys collapse those to one lookup each.
    contact_ids = list({
        str(n["objectId"]): None
        for n in notifications
        if n.get("subscriptionType") in ACCEPTED_EVENTS and n.get("objectId")
    })

    if not contact_ids:
        return JSONResponse({"queued": 0, "message": "No actionable events"})

    return await run_in_threadpool(_resolve_and_queue, contact_ids)
