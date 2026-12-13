"""
HubSpot webhook receiver.

HubSpot gives the endpoint 5 seconds before it counts the delivery as failed, so this
does the minimum: verify the signature, resolve the contacts in one batch call, and
hand them to SQS. All scoring happens downstream.

Authentication IS the signature — HubSpot cannot send an API Gateway key, so this
route is deliberately declared without ApiKeyRequired.
"""

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

import hubspot_client as hs

# Optional override for custom domains or a proxy in front of API Gateway. Left unset,
# the URL is derived from the request context below.
WEBHOOK_URL_OVERRIDE = os.environ.get("WEBHOOK_URL", "")
MAX_SIGNATURE_AGE = 300  # 5 minutes, per HubSpot's replay window

# Only creation events are subscribed. Subscribing to contact.propertyChange would let
# sentinel-crm-sync's own write-back re-trigger enrichment in an endless loop.
ACCEPTED_EVENTS = {"contact.creation"}


def _json(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _request_url(event: dict) -> str:
    """
    Rebuild the URL HubSpot signed.

    Taken from requestContext, which API Gateway populates itself — deriving it from
    an env var instead would make this function reference the API in the template and
    the API already references this function, which CloudFormation rejects as circular.
    """
    if WEBHOOK_URL_OVERRIDE:
        return WEBHOOK_URL_OVERRIDE
    ctx = event.get("requestContext") or {}
    return f"https://{ctx.get('domainName', '')}{ctx.get('path', '')}"


def _valid_signature(event: dict, raw_body: str) -> bool:
    """
    Fails closed on anything unexpected.

    An unhandled exception here would surface as a 502, which HubSpot treats as a
    delivery failure and retries for 24 hours — so a missing SSM parameter or a
    malformed header must come back as a clean rejection instead.
    """
    try:
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        signature = headers.get("x-hubspot-signature-v3")
        timestamp = headers.get("x-hubspot-request-timestamp")

        if not signature or not timestamp:
            print("Rejecting webhook: missing signature or timestamp header")
            return False

        # Reject stale requests before spending a comparison on them.
        if (time.time() * 1000) - int(timestamp) > MAX_SIGNATURE_AGE * 1000:
            print("Rejecting webhook: timestamp outside the replay window")
            return False

        method = (event.get("requestContext") or {}).get("httpMethod", "POST")
        message = f"{method}{_request_url(event)}{raw_body}{timestamp}"
        expected = base64.b64encode(
            hmac.new(hs.client_secret().encode(), message.encode(), hashlib.sha256).digest()
        ).decode()

        return hmac.compare_digest(expected, signature)
    except Exception as exc:
        print(f"Rejecting webhook: signature check failed — {type(exc).__name__}: {exc}")
        return False


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    raw_body = event.get("body") or ""

    if not _valid_signature(event, raw_body):
        return _json(401, {"error": "Invalid signature"})

    try:
        notifications = json.loads(raw_body)
    except json.JSONDecodeError:
        return _json(400, {"error": "Invalid JSON"})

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
        return _json(200, {"queued": 0, "message": "No actionable events"})

    try:
        leads = [lead for lead in map(hs.to_lead, hs.get_contacts(contact_ids)) if lead]
        queued = hs.publish(leads)
    except Exception as exc:
        # An explicit 500 tells HubSpot to retry; letting it raise yields a 502 that
        # says nothing about what broke.
        print(f"ERROR resolving contacts: {type(exc).__name__}: {exc}")
        return _json(500, {"error": "Failed to resolve contacts"})

    skipped = len(contact_ids) - len(leads)
    print(f"Webhook: {len(contact_ids)} contact(s), {queued} queued, {skipped} skipped")

    return _json(200, {"queued": queued, "skipped": skipped})
