"""
End to end against the fake HubSpot: OAuth install → properties → signed webhook → score →
write-back → task for HOT leads → refresh → uninstall. Only the CNPJ lookups are offline.
"""

from urllib.parse import parse_qs, urlparse

import pytest
import requests
from fastapi.testclient import TestClient

import api
import db as dbm
import worker
from conftest import signed_webhook

HUB = 4242
CONTACTS = [
    {"id": "101", "email": "compras@plastisul-teste.com.br", "hubspot_owner_id": "77", "numemployees": "100-500"},
    {"id": "102", "email": "joao.silva@gmail.com", "firstname": "João"},
    {"id": "103", "email": "contato@baixada-teste.com.br", "company": "Baixada"},
    {"id": "104", "email": "diretoria@metalfix-teste.com.br"},
]


def drain():
    for _ in range(50):
        if not worker.drain():
            return
    raise AssertionError("queue never drained")


def install(client, fake_server, hub=HUB):
    start = client.get("/hubspot/install", follow_redirects=False)
    assert start.status_code == 302 and start.headers["location"].startswith(fake_server)
    # The "user" approves on HubSpot's page; the fake redirects back with a code.
    back = requests.get(start.headers["location"] + f"&hub_id={hub}", allow_redirects=False)
    q = parse_qs(urlparse(back.headers["location"]).query)
    done = client.get("/hubspot/oauth/callback", params={"code": q["code"][0], "state": q["state"][0]})
    assert done.status_code == 200 and "Sentinel instalado" in done.text
    return dbm.tenant_by_hub(hub)


@pytest.fixture
def portal(clean_db, fake_hs, fake_server):
    client = TestClient(api.app)
    tenant = install(client, fake_server)
    drain()  # install job: properties
    requests.post(f"{fake_server}/_test/contacts/{HUB}", json=[dict(c) for c in CONTACTS])
    return client, tenant


def fake_portal(fake_server, hub=HUB):
    return requests.get(f"{fake_server}/_test/state").json()["portals"][str(hub)]


def test_install_creates_tenant_and_properties(portal, fake_server):
    _client, tenant = portal
    assert tenant["status"] == "active" and tenant["access_token_enc"].startswith("gAAAA")  # Fernet
    state = fake_portal(fake_server)
    assert state["groups"] == ["sentinel"]
    assert set(state["properties"]) == {"sentinel_score", "sentinel_tier", "sentinel_motivo", "sentinel_cnpj",
                                        "sentinel_cnpj_fonte", "sentinel_scored_at"}


def test_forged_state_and_signature_are_rejected(portal):
    client, _ = portal
    assert client.get("/hubspot/oauth/callback", params={"code": "x", "state": "1.2.3"}).status_code == 400
    assert signed_webhook(client, [{"portalId": HUB, "objectId": 101, "subscriptionType": "contact.creation"}],
                          secret="wrong").status_code == 401


def test_webhook_to_crm_with_hot_task(portal, fake_server):
    client, tenant = portal
    events = [{"portalId": HUB, "objectId": 101, "subscriptionType": "contact.creation"},
              {"portalId": HUB, "objectId": 102, "subscriptionType": "contact.creation"},
              {"portalId": HUB, "objectId": 103, "subscriptionType": "object.creation", "objectTypeId": "0-1"},
              {"portalId": 999, "objectId": 1, "subscriptionType": "contact.creation"}]
    r = signed_webhook(client, events)
    assert r.status_code == 200
    mine = next(p for p in r.json()["portals"] if p["portal"] == str(HUB))
    assert mine["queued"] == 3
    assert signed_webhook(client, events).json()["portals"][0]["duplicates"] == 3  # redelivery costs nothing

    drain()
    contacts = fake_portal(fake_server)["contacts"]
    hot, personal, closed = contacts["101"], contacts["102"], contacts["103"]
    assert hot["sentinel_tier"] == "HOT" and hot["sentinel_cnpj"] == "23.456.789/0001-" + hot["sentinel_cnpj"][-2:]
    assert "registro.br" in hot["sentinel_cnpj_fonte"] and hot["sentinel_motivo"].startswith("Lead quente (")
    assert personal["sentinel_tier"] == "COLD" and "provedor gratuito" in personal["sentinel_motivo"]
    assert closed["sentinel_tier"] == "COLD" and "baixada na Receita" in closed["sentinel_motivo"]
    assert hot["sentinel_scored_at"].isdigit()

    tasks = fake_portal(fake_server)["tasks"]
    assert len(tasks) == 1
    task = tasks[0]
    assert task["properties"]["hubspot_owner_id"] == "77" and task["properties"]["hs_task_priority"] == "HIGH"
    assert task["associations"][0]["to"]["id"] == "101" and "Plastisul" in task["properties"]["hs_task_subject"]

    # A re-score rewrites the contact but never creates a second task.
    dbm.conn().execute("UPDATE leads SET score = score WHERE hubspot_contact_id = '101'")
    drain()
    assert len(fake_portal(fake_server)["tasks"]) == 1


def test_finished_jobs_and_leads_keep_no_contact_pii(portal):
    client, _ = portal
    signed_webhook(client, [{"portalId": HUB, "objectId": 102, "subscriptionType": "contact.creation"}])
    drain()
    payloads = dbm.conn().execute("SELECT payload::text AS p FROM jobs WHERE status = 'done'").fetchall()
    assert payloads and not any("joao.silva@" in r["p"] or "João" in r["p"] for r in payloads)
    row = dbm.conn().execute("SELECT contact_email, email_domain FROM leads").fetchone()
    assert row["contact_email"] is None and row["email_domain"] == "gmail.com"
    dbm.conn().execute("UPDATE jobs SET created_at = now() - interval '41 days'")
    assert dbm.purge_old_jobs() == len(payloads)


def test_poller_picks_up_missed_contacts_only_once(portal, fake_server):
    client, tenant = portal
    signed_webhook(client, [{"portalId": HUB, "objectId": 101, "subscriptionType": "contact.creation"}])
    dbm.conn().execute("UPDATE jobs SET status = 'dead' WHERE topic = 'enrich'")  # 101 failed for good
    worker.poll_hubspot()
    queued = dbm.conn().execute("SELECT payload->>'hubspot_contact_id' AS c FROM jobs WHERE topic = 'enrich' "
                                "AND status = 'pending' ORDER BY id").fetchall()
    assert [q["c"] for q in queued] == ["102", "103", "104"]  # 101 stays dead
    worker.poll_hubspot()
    assert dbm.conn().execute("SELECT count(*) AS n FROM jobs WHERE topic = 'enrich'").fetchone()["n"] == 4


def test_quota_also_holds_on_the_webhook(portal):
    client, tenant = portal
    dbm.conn().execute("UPDATE tenants SET daily_lead_quota = 1 WHERE id = %s", (tenant["id"],))
    r = signed_webhook(client, [{"portalId": HUB, "objectId": i, "subscriptionType": "contact.creation"}
                                for i in (101, 104)])
    assert r.status_code == 200 and r.json()["portals"][0]["over_quota"] == 1


def test_expired_token_is_refreshed(portal):
    _client, tenant = portal
    old = tenant["access_token_enc"]
    dbm.conn().execute("UPDATE tenants SET token_expires_at = now() - interval '1 minute' WHERE id = %s",
                       (tenant["id"],))
    import hubspot as hs
    assert len(hs.get_contacts(dbm.get_tenant(tenant["id"]), ["101"])) == 1
    assert dbm.get_tenant(tenant["id"])["access_token_enc"] != old


def test_uninstall_in_hubspot_deletes_the_portal_data(portal, fake_server):
    client, tenant = portal
    signed_webhook(client, [{"portalId": HUB, "objectId": 101, "subscriptionType": "contact.creation"}])
    drain()
    requests.post(f"{fake_server}/_test/revoke/{HUB}")
    dbm.conn().execute("UPDATE tenants SET token_expires_at = now() - interval '1 minute' WHERE id = %s",
                       (tenant["id"],))
    worker.poll_hubspot()  # refresh → invalid_grant → treated as uninstall
    t = dbm.get_tenant(tenant["id"])
    assert t["status"] == "uninstalled" and t["refresh_token_enc"] is None and t["icp"] == {}
    for table in ("leads", "profiles"):
        assert dbm.conn().execute(f"SELECT count(*) AS n FROM {table} WHERE tenant_id = %s",
                                  (tenant["id"],)).fetchone()["n"] == 0
    # Finished jobs survive with no payload: quotas and dedup can't be reset by reinstalling.
    left = dbm.conn().execute("SELECT status, payload FROM jobs WHERE tenant_id = %s", (tenant["id"],)).fetchall()
    assert left and all(j["status"] != "pending" and j["payload"] == {} for j in left)
    # Reinstalling works and starts clean.
    assert install(client, fake_server)["status"] == "active"


def test_job_in_flight_cannot_resurrect_an_uninstalled_tenant(portal):
    _client, tenant = portal
    dbm.uninstall_tenant(tenant["id"])
    dbm.upsert_lead({"lead_id": "hs-4242-9", "tenant_id": tenant["id"], "hubspot_contact_id": "9",
                     "score": 90, "tier": "HOT", "status": "enriched"})
    assert dbm.conn().execute("SELECT count(*) AS n FROM leads").fetchone()["n"] == 0
    assert dbm.conn().execute("SELECT count(*) AS n FROM jobs WHERE tenant_id = %s AND status = 'pending'",
                              (tenant["id"],)).fetchone()["n"] == 0


def test_disconnect_from_our_side(portal, fake_server):
    client, tenant = portal
    assert client.post("/hubspot/disconnect", json={"hub_id": HUB}).status_code == 403
    r = client.post("/hubspot/disconnect", json={"hub_id": HUB}, headers={"x-api-key": "test-key"})
    assert r.status_code == 200
    assert HUB not in requests.get(f"{fake_server}/_test/state").json()["installed"]
    assert dbm.get_tenant(tenant["id"])["status"] == "uninstalled"


def test_privacy_deletion_forgets_the_contact(portal):
    client, _ = portal
    signed_webhook(client, [{"portalId": HUB, "objectId": 104, "subscriptionType": "contact.creation"}])
    drain()
    r = signed_webhook(client, [{"portalId": HUB, "objectId": 104, "subscriptionType": "contact.privacyDeletion"}])
    assert r.json()["portals"][0]["forgotten"] == 1
    assert dbm.conn().execute("SELECT count(*) AS n FROM leads WHERE hubspot_contact_id = '104'").fetchone()["n"] == 0


def test_demo_endpoint(clean_db):
    client = TestClient(api.app)
    assert client.post("/leads", json={"contact_email": "a@b.com"}).status_code == 403
    h = {"x-api-key": "test-key"}
    assert client.post("/leads", json={"contact_email": "nope"}, headers=h).status_code == 400
    assert client.post("/leads", json={"contact_email": "a@b.com", "cnpj": "11.111.111/1111-11"}, headers=h).status_code == 400
    ok = client.post("/leads", json={"contact_email": "compras@metalfix-teste.com.br"}, headers=h)
    assert ok.status_code == 202
    drain()
    row = dbm.conn().execute("SELECT tier, cnpj, cnpj_fonte FROM leads").fetchone()
    assert row["tier"] in ("HOT", "WARM") and row["cnpj_fonte"] in ("site_home", "registro_br")
    dbm.conn().execute("UPDATE tenants SET daily_lead_quota = 1 WHERE id = 1")
    assert client.post("/leads", json={"contact_email": "x@metalfix-teste.com.br"}, headers=h).status_code == 429


def test_one_bad_portal_or_contact_does_not_poison_the_others(portal, fake_server):
    client, tenant = portal
    other = install(client, fake_server, hub=5151)
    worker.drain()
    requests.post(f"{fake_server}/_test/contacts/5151", json=[{"id": "301", "email": "contato@metalfix-teste.com.br"}])
    for hub, cid in ((HUB, 101), (HUB, 104), (5151, 301)):
        signed_webhook(client, [{"portalId": hub, "objectId": cid, "subscriptionType": "contact.creation"}])
    for _ in range(3):  # enrich only; the syncs run together below
        for job in dbm.claim("enrich", limit=1):
            worker._run(job, worker.enrich)
    # Contact 104 is deleted in HubSpot before the sync; portal 5151 revokes the app.
    import fake_hubspot
    fake_hubspot.state["portals"][HUB]["contacts"].pop("104")
    requests.post(f"{fake_server}/_test/revoke/5151")
    dbm.conn().execute("UPDATE tenants SET token_expires_at = now() - interval '1 minute' WHERE id = %s", (other["id"],))
    drain()
    assert dbm.get_tenant(other["id"])["status"] == "uninstalled"
    assert dbm.get_tenant(tenant["id"])["status"] == "active"
    assert fake_portal(fake_server)["contacts"]["101"]["sentinel_tier"] == "HOT"
    failed = dbm.conn().execute("SELECT payload->>'hubspot_contact_id' AS c FROM jobs WHERE topic = 'crm_sync' "
                                "AND status = 'pending' AND last_error IS NOT NULL").fetchall()
    assert [f["c"] for f in failed] == ["104"]


def test_xss_and_bad_input_on_public_endpoints(clean_db):
    client = TestClient(api.app)
    r = client.get("/hubspot/oauth/callback", params={"error": "<img src=x onerror=alert(1)>"})
    assert r.status_code == 400 and "<img" not in r.text
    assert client.post("/leads", headers={"x-api-key": "chave-ç".encode("latin-1")}, json={}).status_code == 403
    assert client.get("/hubspot/oauth/callback", params={"code": "x", "state": "1.2.ç"}).status_code == 400
    h = {"x-api-key": "test-key"}
    assert client.post("/hubspot/disconnect", content=b"not json", headers=h).status_code == 400
    assert client.post("/leads", json={"contact_email": "a@b.com", "numemployees": 10**12}, headers=h).status_code == 400


def test_uninstall_event_from_the_journal(portal, fake_server):
    client, tenant = portal
    subs = requests.get(f"{fake_server}/_test/state").json()["subscriptions"]
    assert [(s["eventTypeId"], s["portalId"]) for s in subs] == [("4-1916193", HUB)]  # created by the install job
    signed_webhook(client, [{"portalId": HUB, "objectId": 101, "subscriptionType": "contact.creation"}])
    drain()
    assert requests.post(f"{fake_server}/_test/uninstall/{HUB}").json()["journal"]
    # The access token is still fresh, so the refresh fallback would not notice yet.
    assert worker.read_lifecycle_journal() == 1
    t = dbm.get_tenant(tenant["id"])
    assert t["status"] == "uninstalled" and t["refresh_token_enc"] is None
    assert dbm.conn().execute("SELECT count(*) AS n FROM leads").fetchone()["n"] == 0
    offset = dbm.journal_offset()
    assert offset and worker.read_lifecycle_journal() == 0 and dbm.journal_offset() == offset  # nothing re-applied


def test_old_uninstall_event_does_not_remove_a_reinstalled_portal(portal, fake_server):
    client, _ = portal
    requests.post(f"{fake_server}/_test/uninstall/{HUB}")
    reinstalled = install(client, fake_server)  # before the worker read the journal
    assert worker.read_lifecycle_journal() == 0
    assert dbm.get_tenant(reinstalled["id"])["status"] == "active"


def test_expired_journal_offset_restarts_from_the_earliest(portal, fake_server):
    client, tenant = portal
    dbm.save_journal_offset("00000000-0000-0000-0000-000000000000")  # aged out on HubSpot's side
    requests.post(f"{fake_server}/_test/uninstall/{HUB}")
    assert worker.read_lifecycle_journal() == 1
    assert dbm.get_tenant(tenant["id"])["status"] == "uninstalled"


def test_journal_tolerates_odd_timestamps():
    assert worker._occurred_at(1765350000000).year == 2025
    assert worker._occurred_at("2026-12-10T05:00:00").tzinfo is not None
    assert worker._occurred_at("ontem") is None
