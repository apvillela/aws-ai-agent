"""
One-time setup: create the four sentinel_* contact properties in HubSpot.

Idempotent — re-running skips properties that already exist (HubSpot answers 409).

Usage:
    export HUBSPOT_ACCESS_TOKEN=pat-na1-...
    python scripts/setup_hubspot_properties.py

The free tier allows 10 custom properties per object; this uses 4.
"""

import os
import sys

import requests

TOKEN = os.environ["HUBSPOT_ACCESS_TOKEN"]
GROUP = "contactinformation"
URL = "https://api.hubapi.com/crm/v3/properties/contacts"

PROPERTIES = [
    {
        "name": "sentinel_score",
        "label": "Sentinel Score",
        "type": "number",
        "fieldType": "number",
        "groupName": GROUP,
        "description": "Lead score (0-100) computed by the Sentinel AI pipeline.",
    },
    {
        "name": "sentinel_tier",
        "label": "Sentinel Tier",
        "type": "enumeration",
        "fieldType": "select",
        "groupName": GROUP,
        "description": "VIP (>=75), HOT (50-74) or COLD (<50).",
        "options": [
            {"label": "VIP", "value": "VIP", "displayOrder": 0},
            {"label": "HOT", "value": "HOT", "displayOrder": 1},
            {"label": "COLD", "value": "COLD", "displayOrder": 2},
        ],
    },
    {
        "name": "sentinel_summary",
        "label": "Sentinel Summary",
        "type": "string",
        "fieldType": "textarea",
        "groupName": GROUP,
        "description": "Why the agent assigned this score.",
    },
    {
        "name": "sentinel_scored_at",
        "label": "Sentinel Scored At",
        "type": "datetime",
        "fieldType": "date",
        "groupName": GROUP,
        "description": "When the Sentinel pipeline last scored this contact.",
    },
]


def main() -> None:
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    failed = False

    for prop in PROPERTIES:
        response = requests.post(URL, headers=headers, json=prop, timeout=15)
        if response.status_code in (200, 201):
            print(f"  created  {prop['name']}")
        elif response.status_code == 409:
            print(f"  exists   {prop['name']} — skipping")
        else:
            print(f"  FAILED   {prop['name']}: {response.status_code} {response.text[:200]}")
            failed = True

    if failed:
        sys.exit("\nSome properties could not be created.")
    print("\nAll four sentinel_* properties are in place.")


if __name__ == "__main__":
    main()
