"""
Scheduled reconciliation between HubSpot and the enrichment pipeline.

Covers three gaps the webhook alone leaves open: contacts that already existed before
the integration was switched on, deliveries HubSpot gave up retrying, and portals where
webhooks are unavailable (private-app webhooks are UI-configured and have historically
been gated on free accounts). If webhooks never work, this path alone keeps the
integration functional — only the latency changes.
"""

from typing import Any

import hubspot_client as hs


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    contacts = hs.search_unscored()
    leads = [lead for lead in map(hs.to_lead, contacts) if lead]
    queued = hs.publish(leads)

    print(
        f"Poll: {len(contacts)} unscored contact(s), "
        f"{queued} queued, {len(contacts) - len(leads)} unmappable"
    )
    return {"scanned": len(contacts), "queued": queued}
