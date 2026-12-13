"""
Writes enrichment results back to HubSpot.

Second consumer of the same DynamoDB stream that feeds BigQuery, so a scored lead
reaches the CRM and the warehouse independently — a HubSpot outage cannot block
analytics, and vice versa.
"""

from decimal import Decimal
from typing import Any

import hubspot_client as hs

# Four of the free tier's ten custom property slots.
SCORE_PROPERTY   = "sentinel_score"
TIER_PROPERTY    = "sentinel_tier"
SUMMARY_PROPERTY = "sentinel_summary"
SCORED_AT_PROPERTY = "sentinel_scored_at"

SUMMARY_MAX = 65536


def _number(value: dict) -> str | None:
    raw = value.get("N")
    return str(Decimal(raw)) if raw is not None else None


def _build_update(item: dict) -> dict | None:
    """Map a DynamoDB NewImage onto a HubSpot batch-update entry."""
    contact_id = (item.get("hubspot_contact_id") or {}).get("S")
    if not contact_id or (item.get("status") or {}).get("S") != "enriched":
        return None

    properties = {
        SCORE_PROPERTY: _number(item.get("score") or {}),
        TIER_PROPERTY: (item.get("tier") or {}).get("S"),
        SUMMARY_PROPERTY: ((item.get("summary") or {}).get("S") or "")[:SUMMARY_MAX],
        SCORED_AT_PROPERTY: (item.get("processed_at") or {}).get("S"),
    }
    return {
        "id": contact_id,
        "properties": {k: v for k, v in properties.items() if v is not None},
    }


def handler(event: dict[str, Any], context: Any) -> None:
    updates = {}

    for record in event.get("Records", []):
        if record.get("eventName") not in ("INSERT", "MODIFY"):
            continue
        image = record.get("dynamodb", {}).get("NewImage")
        if not image:
            continue
        update = _build_update(image)
        if update:
            # Later records win: a batch can contain several revisions of one contact.
            updates[update["id"]] = update

    if not updates:
        print("No enriched HubSpot-sourced records in this batch — nothing to sync.")
        return

    hs.update_contacts(list(updates.values()))
    print(f"Synced {len(updates)} contact(s) back to HubSpot")
