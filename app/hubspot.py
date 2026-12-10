"""
Shared HubSpot helpers for the webhook route, the poller and the CRM sync job.

Keeping the contact→lead mapping in exactly one place matters: the webhook and the
poller both produce leads for the same enrichment queue, and any divergence between them
would show up as leads scored differently depending on which path ingested them.
"""

import os
import re
from typing import Any

import requests

import db

HUBSPOT_API   = "https://api.hubapi.com"
TIMEOUT       = 8

# Read off the contact. All are standard HubSpot properties — the free tier allows
# only 10 custom properties total and the four sentinel_* outputs already use four.
CONTACT_PROPERTIES = ["company", "industry", "email", "numemployees", "hs_lead_status"]

EMAIL_REGEX = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

# hs_lead_status is the closest standard signal to "budget"; mapping it beats burning
# another custom property slot. Anything unrecognised scores 0 budget points.
BUDGET_BY_LEAD_STATUS = {
    "OPEN_DEAL": "high",
    "CONNECTED": "high",
    "IN_PROGRESS": "medium",
    "OPEN": "medium",
    "NEW": "low",
    "ATTEMPTED_TO_CONTACT": "low",
}

def access_token() -> str:
    return os.environ["HUBSPOT_ACCESS_TOKEN"]


def client_secret() -> str:
    return os.environ["HUBSPOT_CLIENT_SECRET"]


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token()}",
        "Content-Type": "application/json",
    }


# ── Reading contacts ──────────────────────────────────────────────────────────

def get_contacts(contact_ids: list[str]) -> list[dict]:
    """Fetch up to 100 contacts in a single call."""
    if not contact_ids:
        return []
    response = requests.post(
        f"{HUBSPOT_API}/crm/v3/objects/contacts/batch/read",
        headers=_headers(),
        json={
            "properties": CONTACT_PROPERTIES,
            "inputs": [{"id": str(cid)} for cid in contact_ids],
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return response.json().get("results", [])


def search_unscored(limit: int = 100) -> list[dict]:
    """
    Contacts that have never been scored.

    The `sentinel_score HAS_NO_VALUE` filter is also what makes the poller immune to
    the write-back feedback loop: once a contact is scored it can never match again.
    """
    contacts, after = [], None
    while True:
        payload: dict[str, Any] = {
            "filterGroups": [{"filters": [
                {"propertyName": "sentinel_score", "operator": "NOT_HAS_PROPERTY"},
            ]}],
            "properties": CONTACT_PROPERTIES,
            "limit": limit,
        }
        if after:
            payload["after"] = after
        response = requests.post(
            f"{HUBSPOT_API}/crm/v3/objects/contacts/search",
            headers=_headers(), json=payload, timeout=TIMEOUT,
        )
        response.raise_for_status()
        body = response.json()
        contacts.extend(body.get("results", []))
        after = body.get("paging", {}).get("next", {}).get("after")
        if not after:
            return contacts


# ── Mapping ───────────────────────────────────────────────────────────────────

def to_lead(contact: dict) -> dict | None:
    """
    Map a HubSpot contact onto the lead payload the AI Lambda expects.

    Returns None when the contact cannot be scored meaningfully, so callers can skip
    it instead of pushing garbage onto the queue.
    """
    props = contact.get("properties") or {}
    contact_id = str(contact.get("id", "")).strip()
    email = (props.get("email") or "").strip().lower()
    company = (props.get("company") or "").strip()

    # Identity and company are the two things scoring cannot be faked without.
    if not contact_id or not EMAIL_REGEX.match(email) or not company:
        return None

    try:
        # Unknown headcount scores 0 size points rather than guessing a number.
        company_size = max(0, int(float(props.get("numemployees") or 0)))
    except (TypeError, ValueError):
        company_size = 0

    return {
        # Deterministic id: a redelivered webhook overwrites the same leads row
        # instead of creating a duplicate lead.
        "lead_id": f"hs-{contact_id}",
        "hubspot_contact_id": contact_id,
        "company_name": company,
        "sector": (props.get("industry") or "unknown").strip().lower(),
        "company_size": company_size,
        "budget_signal": BUDGET_BY_LEAD_STATUS.get(props.get("hs_lead_status") or "", "unknown"),
        "contact_email": email,
        "source": "hubspot",
    }


# ── Publishing to the enrichment queue ────────────────────────────────────────

def publish(leads: list[dict]) -> int:
    return db.enqueue("enrich", leads)


# ── Writing scores back ───────────────────────────────────────────────────────

def update_contacts(updates: list[dict]) -> None:
    """
    Write sentinel_* properties back, up to 100 contacts per call.

    `updates` items look like {"id": "123", "properties": {...}}.
    """
    if not updates:
        return
    for i in range(0, len(updates), 100):
        response = requests.post(
            f"{HUBSPOT_API}/crm/v3/objects/contacts/batch/update",
            headers=_headers(),
            json={"inputs": updates[i:i + 100]},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
