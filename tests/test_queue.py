import hubspot as hs


def tenant(db, **changes):
    if changes:
        sets = ", ".join(f"{k} = %s" for k in changes)
        db.conn().execute(f"UPDATE tenants SET {sets} WHERE id = 1", list(changes.values()))
    return db.get_tenant(1)


def lead(i):
    return {"lead_id": f"L{i}", "dedup_key": f"1:{i}", "contact_email": f"a{i}@metalfix-teste.com.br"}


def jobs(db, topic="enrich"):
    return db.conn().execute("SELECT * FROM jobs WHERE topic = %s ORDER BY id", (topic,)).fetchall()


def test_same_key_enqueues_once_whatever_the_status(clean_db):
    db = clean_db
    assert db.enqueue_leads(tenant(db), [lead(1), lead(1)]) == {"queued": 1, "duplicates": 1, "over_quota": 0, "warning": None}
    db.ack([jobs(db)[0]["id"]])
    assert db.enqueue_leads(tenant(db), [lead(1)])["duplicates"] == 1
    db.conn().execute("UPDATE jobs SET status = 'dead'")
    assert db.enqueue_leads(tenant(db), [lead(1)])["queued"] == 0
    assert len(jobs(db)) == 1


def test_poller_never_requeues_a_dead_contact(clean_db):
    db = clean_db
    t = {**tenant(db), "hub_id": 99}
    contact = {"id": "7", "properties": {"email": "x@metalfix-teste.com.br"}}
    assert hs.publish(t, [hs.to_lead(contact, t)])["queued"] == 1
    db.conn().execute("UPDATE jobs SET status = 'dead', attempts = 3")
    for _ in range(3):  # three 15-minute polls
        assert hs.publish(t, [hs.to_lead(contact, t)]) ["queued"] == 0
    assert len(jobs(db)) == 1


def test_daily_quota_defers_the_rest(clean_db):
    db = clean_db
    out = db.enqueue_leads(tenant(db, daily_lead_quota=3), [lead(i) for i in range(5)])
    assert (out["queued"], out["over_quota"]) == (3, 2)


def test_monthly_quota_has_20_percent_tolerance_and_warns(clean_db):
    db = clean_db
    t = tenant(db, monthly_lead_quota=10)
    first = db.enqueue_leads(t, [lead(i) for i in range(9)])
    assert first["warning"] is None
    second = db.enqueue_leads(t, [lead(i) for i in range(9, 20)])
    assert (second["queued"], second["over_quota"]) == (3, 8)  # cap = 12
    assert "deferred" in second["warning"]
    assert db.get_tenant(1)["quota_warned_month"] is not None


def test_retry_backoff_then_dead_letter(clean_db):
    db = clean_db
    db.enqueue("enrich", [{"lead_id": "x"}])
    for attempt in range(1, 4):
        db.conn().execute("UPDATE jobs SET available_at = now()")
        job = db.claim("enrich")[0]
        assert job["attempts"] == attempt
        db.fail(job, "boom")
    row = jobs(db)[0]
    assert row["status"] == "dead" and row["last_error"] == "boom"
    assert db.claim("enrich") == []


def test_tokens_are_encrypted_at_rest(clean_db):
    db = clean_db
    t = db.install_tenant(5150, "portal 5150", "plain-access-token", "plain-refresh-token", 1800, {"x": 1},
                          [{"id": "pos-1", "texto": "indústria", "categoria": "positivo"}])
    raw = db.conn().execute("SELECT access_token_enc, refresh_token_enc FROM tenants WHERE id = %s", (t["id"],)).fetchone()
    assert "plain" not in raw["access_token_enc"] + raw["refresh_token_enc"]
    assert db.decrypt(raw["refresh_token_enc"]) == "plain-refresh-token"
    assert [d["id"] for d in db.icp_docs(t["id"])] == [f"t{t['id']}-pos-1"]


def test_parse_employees_ranges():
    assert hs.parse_employees("25-50") == 25
    assert hs.parse_employees("1000+") == 1000
    assert hs.parse_employees("120") == 120
    assert hs.parse_employees("") is None and hs.parse_employees("muitos") is None


def test_contact_without_company_field_is_still_a_lead():
    t = {"id": 3, "hub_id": 42, "icp": {}}
    out = hs.to_lead({"id": "5", "properties": {"email": "Ana@Metalfix-Teste.com.br", "numemployees": "25-50",
                                                 "hs_lead_status": "OPEN_DEAL", "cnpj": "12.345.678/0001-95"}}, t)
    assert out["contact_email"] == "ana@metalfix-teste.com.br" and out["company_name"] is None
    assert out["numemployees"] == 25 and out["cnpj"] == "12345678000195"
    assert "budget_signal" not in out  # hs_lead_status is a sales stage, not a budget
    assert hs.to_lead({"id": "6", "properties": {"email": "not-an-email"}}, t) is None
