"""
HubSpot side: OAuth per portal, contact → lead mapping, property setup, write-back, tasks.

Keeping the contact→lead mapping in exactly one place matters: the webhook and the
poller both produce leads for the same queue, and any divergence would show up as the
same contact scored differently depending on which path ingested it.

Every URL is built from HUBSPOT_API_BASE, so tests point it at scripts/fake_hubspot.py.
"""

import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import requests

import cnpj
import db

API_BASE = os.environ.get("HUBSPOT_API_BASE", "https://api.hubapi.com").rstrip("/")
AUTHORIZE_URL = os.environ.get("HUBSPOT_AUTHORIZE_URL", "https://app.hubspot.com/oauth/authorize")
API_VERSION = "2026-09"
TIMEOUT = 8
SCOPES = ["crm.objects.contacts.read", "crm.objects.contacts.write", "crm.schemas.contacts.write"]

CONTACT_PROPERTIES = ["email", "firstname", "lastname", "company", "website", "industry",
                      "numemployees", "hubspot_owner_id", "createdate"]
EMAIL_REGEX = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
SUMMARY_MAX = 65536  # HubSpot's limit for a multi-line text property

PROPERTY_GROUP = {"name": "sentinel", "label": "Sentinel", "displayOrder": -1}
PROPERTIES = [
    {"name": "sentinel_score", "label": "Sentinel: score", "type": "number", "fieldType": "number",
     "description": "Score 0-100 do lead, calculado pelo Sentinel com dados públicos da Receita e o seu ICP."},
    {"name": "sentinel_tier", "label": "Sentinel: prioridade", "type": "enumeration", "fieldType": "select",
     "description": "HOT: atacar agora. WARM: vale contato. COLD: fora do perfil ou sem empresa.",
     "options": [{"label": "HOT", "value": "HOT", "displayOrder": 0},
                 {"label": "WARM", "value": "WARM", "displayOrder": 1},
                 {"label": "COLD", "value": "COLD", "displayOrder": 2}]},
    {"name": "sentinel_motivo", "label": "Sentinel: motivo", "type": "string", "fieldType": "textarea",
     "description": "Por que o lead recebeu este score, em português."},
    {"name": "sentinel_cnpj", "label": "Sentinel: CNPJ", "type": "string", "fieldType": "text",
     "description": "CNPJ achado automaticamente (só com confiança alta)."},
    {"name": "sentinel_cnpj_fonte", "label": "Sentinel: prova do CNPJ", "type": "string", "fieldType": "textarea",
     "description": "Onde o CNPJ foi encontrado: registro.br, rodapé ou política de privacidade do site, "
                    "e-mail cadastrado na Receita ou formulário."},
    {"name": "sentinel_scored_at", "label": "Sentinel: pontuado em", "type": "datetime", "fieldType": "date",
     "description": "Quando o Sentinel pontuou este contato."},
]


class Uninstalled(Exception):
    """The portal revoked the app: refresh answered invalid_grant."""


def client_id() -> str:
    return os.environ["HUBSPOT_CLIENT_ID"]


def client_secret() -> str:
    return os.environ["HUBSPOT_CLIENT_SECRET"]


def redirect_uri() -> str:
    return os.environ["HUBSPOT_REDIRECT_URI"]


# ── OAuth ─────────────────────────────────────────────────────────────────────

def authorize_url(state: str) -> str:
    return f"{AUTHORIZE_URL}?" + urlencode({
        "client_id": client_id(), "redirect_uri": redirect_uri(), "scope": " ".join(SCOPES), "state": state,
    })


def _token_request(form: dict) -> dict:
    response = requests.post(
        f"{API_BASE}/oauth/{API_VERSION}/token",
        data={**form, "client_id": client_id(), "client_secret": client_secret()},
        timeout=TIMEOUT,
    )
    if response.status_code == 400 and response.json().get("error") == "invalid_grant":
        raise Uninstalled(response.json().get("error_description") or "invalid_grant")
    response.raise_for_status()
    return response.json()


def exchange_code(code: str) -> dict:
    """{access_token, refresh_token, expires_in, hub_id, ...}"""
    return _token_request({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()})


def access_token(tenant: dict) -> str:
    """A valid access token for the tenant, refreshed when it is about to expire."""
    if not tenant.get("refresh_token_enc"):
        raise RuntimeError(f"tenant {tenant['id']} has no HubSpot tokens")
    def fresh(t: dict) -> bool:
        expires = t.get("token_expires_at")
        return bool(expires and expires > datetime.now(timezone.utc) + timedelta(seconds=30))

    if fresh(tenant):
        return db.decrypt(tenant["access_token_enc"])
    # The api and the worker can both find the token expired; one refreshes, the other
    # waits on the lock and then reuses the new token.
    db.conn().execute("SELECT pg_advisory_lock(hashtext('sentinel-refresh'), %s::int)", (tenant["id"],))
    try:
        tenant.update(db.get_tenant(tenant["id"]) or {})
        if fresh(tenant):
            return db.decrypt(tenant["access_token_enc"])
        if not tenant.get("refresh_token_enc"):
            raise Uninstalled("tenant has no refresh token")
        refresh = db.decrypt(tenant["refresh_token_enc"])
        tokens = _token_request({"grant_type": "refresh_token", "refresh_token": refresh})
        db.save_tokens(tenant["id"], tokens["access_token"], tokens.get("refresh_token") or refresh,
                       int(tokens.get("expires_in", 1800)))
        tenant.update(db.get_tenant(tenant["id"]) or {})
        return tokens["access_token"]
    finally:
        db.conn().execute("SELECT pg_advisory_unlock(hashtext('sentinel-refresh'), %s::int)", (tenant["id"],))


def _request(tenant: dict, method: str, path: str, **kwargs) -> requests.Response:
    """Authenticated call; retries once on HubSpot's 429 (100 requests / 10 s per app)."""
    for attempt in range(2):
        response = requests.request(
            method, f"{API_BASE}{path}", timeout=TIMEOUT,
            headers={"Authorization": f"Bearer {access_token(tenant)}", "Content-Type": "application/json"},
            **kwargs,
        )
        if response.status_code == 429 and attempt == 0:
            try:
                wait = float(response.headers.get("Retry-After", "2"))
            except ValueError:  # an HTTP-date instead of seconds
                wait = 2.0
            time.sleep(min(max(wait, 0.0), 10.0))
            continue
        return response
    return response


def disconnect(tenant: dict) -> None:
    """User asked to disconnect from our side: tell HubSpot, then delete the portal's data."""
    response = _request(tenant, "DELETE", f"/appinstalls/{API_VERSION}/external-install")
    if response.status_code not in (200, 204, 404):
        response.raise_for_status()
    db.uninstall_tenant(tenant["id"])


# ── App lifecycle: uninstall through the webhooks journal ─────────────────────
#
# HubSpot doesn't push an uninstall webhook. It writes an APP_LIFECYCLE_EVENT (type
# 4-1916193) to the app's webhooks journal, read with an app-level client_credentials token.
# The subscription is created per portal at install; the worker reads the journal on a
# schedule. Token-refresh failure (invalid_grant) stays as the fallback signal.

UNINSTALL_EVENT = "4-1916193"
JOURNAL_SCOPES = ("developer.webhooks_journal.read developer.webhooks_journal.subscriptions.read "
                  "developer.webhooks_journal.subscriptions.write")
MAX_JOURNAL_FILES = 50
JOURNAL_DEADLINE = 20.0  # seconds per read, so the worker loop isn't stalled
_app_token: dict = {"value": None, "expires": 0.0}


def app_token() -> str:
    if _app_token["value"] and time.monotonic() < _app_token["expires"]:
        return _app_token["value"]
    response = requests.post(
        f"{API_BASE}/oauth/{API_VERSION}/token",
        data={"grant_type": "client_credentials", "client_id": client_id(), "client_secret": client_secret(),
              "scope": JOURNAL_SCOPES},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    body = response.json()
    _app_token.update(value=body["access_token"],
                      expires=time.monotonic() + max(60, int(body.get("expires_in", 1800)) - 60))
    return _app_token["value"]


def _app_request(method: str, path: str, **kwargs) -> requests.Response:
    for attempt in range(2):
        response = requests.request(method, f"{API_BASE}{path}", timeout=TIMEOUT,
                                    headers={"Authorization": f"Bearer {app_token()}"}, **kwargs)
        if response.status_code == 401 and attempt == 0:
            _app_token["value"] = None  # expired early: fetch a new one once
            continue
        return response
    return response


def ensure_uninstall_subscription(hub_id: int) -> bool:
    """Subscribe this portal's uninstall event to the journal. True if it was created now."""
    subs, after = [], None
    for _ in range(20):
        response = _app_request("GET", f"/webhooks-journal/subscriptions/{API_VERSION}",
                                params={"after": after} if after else None)
        response.raise_for_status()
        body = response.json()
        subs.extend(body.get("results", []))
        after = (body.get("paging") or {}).get("next", {}).get("after")
        if not after:
            break
    for sub in subs:
        if (sub.get("subscriptionType") == "APP_LIFECYCLE_EVENT" and str(sub.get("eventTypeId")) == UNINSTALL_EVENT
                and str(sub.get("portalId")) in (str(hub_id), "None")):
            return False
    response = _app_request("POST", f"/webhooks-journal/subscriptions/{API_VERSION}", json={
        "subscriptionType": "APP_LIFECYCLE_EVENT", "eventTypeId": UNINSTALL_EVENT, "portalId": int(hub_id),
        "properties": [],
    })
    response.raise_for_status()
    return True


def journal_files(offset: str | None):
    """
    Yield (events, offset) per journal file after `offset` (from the earliest one when
    None), oldest first. Each response points to a short-lived file URL; the caller saves
    the offset after handling each file, so a crash resumes where it stopped.
    """
    current, restarted = offset, False
    deadline = time.monotonic() + JOURNAL_DEADLINE
    for _ in range(MAX_JOURNAL_FILES):
        if time.monotonic() > deadline:
            return
        path = (f"/webhooks-journal/journal/{API_VERSION}/offset/{current}/next" if current
                else f"/webhooks-journal/journal/{API_VERSION}/earliest")
        response = _app_request("GET", path)
        if response.status_code == 404 and current and not restarted:
            # The saved offset aged out (HubSpot keeps 3 days): start again from the oldest
            # entry still kept. Re-applying an uninstall is harmless (installed_at guard).
            print(f"Journal offset {current} expired; restarting from the earliest entry")
            current, restarted = None, True
            continue
        if response.status_code in (204, 404):
            return
        response.raise_for_status()
        pointer = response.json()
        if not pointer.get("url"):
            return
        if restarted and offset and pointer.get("currentOffset") == offset:
            return  # the "expired" 404 was just the end of the journal: nothing new to replay
        file = requests.get(pointer["url"], timeout=TIMEOUT)
        file.raise_for_status()
        body = file.json()
        current = pointer.get("currentOffset") or body.get("offset")
        if not current or current == offset:
            return
        yield body.get("journalEvents") or [], current


def is_uninstall(event: dict) -> bool:
    return str(event.get("eventTypeId")) == UNINSTALL_EVENT or "UNINSTALL" in str(event.get("action", "")).upper()


# ── Setup on install ──────────────────────────────────────────────────────────

def ensure_properties(tenant: dict) -> list[str]:
    """Create the sentinel group and properties. Idempotent: 409 means it already exists."""
    created = []
    response = _request(tenant, "POST", f"/crm/properties/{API_VERSION}/contacts/groups", json=PROPERTY_GROUP)
    if response.status_code not in (200, 201, 409):
        response.raise_for_status()
    for prop in PROPERTIES:
        response = _request(tenant, "POST", f"/crm/properties/{API_VERSION}/contacts",
                            json={**prop, "groupName": PROPERTY_GROUP["name"]})
        if response.status_code in (200, 201):
            created.append(prop["name"])
        elif response.status_code != 409:
            response.raise_for_status()
    return created


# ── Reading contacts ──────────────────────────────────────────────────────────

def _properties(tenant: dict) -> list[str]:
    field = (tenant.get("icp") or {}).get("campo_cnpj") or "cnpj"
    return CONTACT_PROPERTIES + [field]


def get_contacts(tenant: dict, contact_ids: list[str]) -> list[dict]:
    """Up to 100 contacts in one call."""
    if not contact_ids:
        return []
    response = _request(tenant, "POST", f"/crm/objects/{API_VERSION}/contacts/batch/read", json={
        "properties": _properties(tenant), "inputs": [{"id": str(cid)} for cid in contact_ids],
    })
    response.raise_for_status()
    return response.json().get("results", [])


def search_unscored(tenant: dict, limit: int = 100, max_pages: int = 10) -> list[dict]:
    """
    Contacts that have never been scored. The `sentinel_score NOT_HAS_PROPERTY` filter is
    what makes the poller immune to the write-back feedback loop.
    """
    contacts, after = [], None
    for _ in range(max_pages):
        payload: dict[str, Any] = {
            "filterGroups": [{"filters": [{"propertyName": "sentinel_score", "operator": "NOT_HAS_PROPERTY"}]}],
            "properties": _properties(tenant), "limit": limit,
            "sorts": [{"propertyName": "createdate", "direction": "DESCENDING"}],
        }
        if after:
            payload["after"] = after
        response = _request(tenant, "POST", f"/crm/objects/{API_VERSION}/contacts/search", json=payload)
        response.raise_for_status()
        body = response.json()
        contacts.extend(body.get("results", []))
        after = body.get("paging", {}).get("next", {}).get("after")
        if not after:
            break
    return contacts


# ── Mapping ───────────────────────────────────────────────────────────────────

def parse_employees(value: Any) -> int | None:
    """
    HubSpot's numemployees is an enumeration of ranges ("1-5", "25-50", "1000+"), though
    portals can hold plain numbers too. A range maps to its lower bound.
    """
    text = str(value or "").strip().replace(".", "")
    match = re.match(r"^(\d+)\s*(?:-\s*\d+|\+)?$", text)
    return min(int(match.group(1)), 10_000_000) if match else None


def to_lead(contact: dict, tenant: dict) -> dict | None:
    """
    Map a HubSpot contact onto a queue payload. The company is identified by the e-mail
    domain, never by the free-text `company` field, so contacts without a company filled
    in are scored too. Only contacts without a usable e-mail are skipped.
    """
    props = contact.get("properties") or {}
    contact_id = str(contact.get("id", "")).strip()
    email = (props.get("email") or "").strip().lower()
    if not contact_id or not EMAIL_REGEX.match(email):
        return None
    field = (tenant.get("icp") or {}).get("campo_cnpj") or "cnpj"
    name = " ".join(p for p in (props.get("firstname"), props.get("lastname")) if p).strip()
    return {
        # Deterministic id: a redelivered webhook overwrites the same leads row.
        "lead_id": f"hs-{tenant['hub_id']}-{contact_id}",
        "dedup_key": f"{tenant['id']}:{contact_id}",
        "hubspot_contact_id": contact_id,
        "owner_id": props.get("hubspot_owner_id") or None,
        "company_name": (props.get("company") or "").strip() or None,
        "industry": (props.get("industry") or "").strip().lower() or None,
        "numemployees": parse_employees(props.get("numemployees")),
        "contact_email": email,
        "contact_name": name or None,  # used locally for the partner check, never sent to the LLM
        "cnpj": cnpj.digits(props.get(field)) or None,
        "source": "hubspot",
        "received_at": datetime.now(timezone.utc).isoformat(),
    }


def publish(tenant: dict, leads: list[dict]) -> dict:
    """Quota and dedup live in db.enqueue_leads, shared with the API and the poller."""
    return db.enqueue_leads(tenant, leads)


# ── Writing back ──────────────────────────────────────────────────────────────

def update_contacts(tenant: dict, updates: list[dict]) -> None:
    """`updates` items look like {"id": "123", "properties": {...}}; 100 per call."""
    for i in range(0, len(updates), 100):
        response = _request(tenant, "POST", f"/crm/objects/{API_VERSION}/contacts/batch/update",
                            json={"inputs": updates[i:i + 100]})
        response.raise_for_status()


def create_task(tenant: dict, contact_id: str, owner_id: str | None, subject: str, body: str) -> str:
    """A task in the owner's queue, due now, associated with the contact (type 204)."""
    properties = {
        "hs_timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hs_task_subject": subject[:250],
        "hs_task_body": body[:5000],
        "hs_task_status": "NOT_STARTED",
        "hs_task_priority": "HIGH",
        "hs_task_type": "CALL",
    }
    if owner_id:
        properties["hubspot_owner_id"] = str(owner_id)
    response = _request(tenant, "POST", f"/crm/objects/{API_VERSION}/tasks", json={
        "properties": properties,
        "associations": [{"to": {"id": str(contact_id)},
                          "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 204}]}],
    })
    response.raise_for_status()
    return str(response.json().get("id"))
