"""
Test harness: a throwaway Postgres database, the fake HubSpot server on a local port, and
the CNPJ cascade running offline against a cache of fictional companies. No test touches
the network, HubSpot or Gemini.

    docker compose run --rm -v "$PWD:/srv" worker pytest -q
"""

import json
import os
import socket
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path[:0] = [os.path.join(ROOT, "app"), os.path.join(ROOT, "scripts")]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


FAKE_PORT = _free_port()
ADMIN_URL = os.environ.get("DATABASE_URL", "postgresql://sentinel:sentinel@localhost:5432/sentinel")
TEST_DB = "sentinel_test"

from cryptography.fernet import Fernet  # noqa: E402

os.environ.update({
    "DATABASE_URL": ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}",
    "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "HUBSPOT_API_BASE": f"http://127.0.0.1:{FAKE_PORT}",
    "HUBSPOT_AUTHORIZE_URL": f"http://127.0.0.1:{FAKE_PORT}/oauth/authorize",
    "HUBSPOT_CLIENT_ID": "fake-client-id",
    "HUBSPOT_CLIENT_SECRET": "fake-client-secret",
    "HUBSPOT_REDIRECT_URI": "http://testserver/hubspot/oauth/callback",
    "API_KEY": "test-key",
    "CNPJ_OFFLINE": "1",
    "USE_LLM": "false",
    "MAX_ATTEMPTS": "3",
})
os.environ.pop("GEMINI_API_KEY", None)  # never spend from tests

import psycopg  # noqa: E402
import pytest  # noqa: E402
import uvicorn  # noqa: E402

import cnpj  # noqa: E402
import fake_hubspot  # noqa: E402


def _make_cnpj(root: str) -> str:
    base = root + "0001"
    for _ in range(2):
        weights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(base):]
        r = sum(int(a) * w for a, w in zip(base, weights)) % 11
        base += "0" if r < 2 else str(11 - r)
    return base


def company(name: str, root: str, cnae: str = "2539001", desc: str = "Serviços de usinagem, tornearia e solda",
            porte: str = "EPP", situacao: str = "ATIVA", opened: str = "2010-05-01", capital: float = 600000.0,
            **extra) -> dict:
    number = _make_cnpj(root)
    return {"cnpj": number, "razao_social": f"{name.upper()} INDUSTRIA LTDA", "nome_fantasia": name.upper(),
            "situacao": situacao, "data_situacao": None if situacao == "ATIVA" else "2023-01-10",
            "data_abertura": opened, "porte": porte, "mei": porte == "MEI", "capital_social": capital,
            "cnae": cnae, "cnae_descricao": desc, "cnaes_secundarios": [], "natureza_juridica":
            "Sociedade Empresária Limitada", "uf": "RS", "municipio": "CAXIAS DO SUL", "matriz": True,
            "email_dominios": [], "fonte_dados": "teste", **extra}


# Fictional companies, each reachable through its domain via registro.br + site footer.
COMPANIES = {
    "metalfix-teste.com.br": company("Metalfix", "12345678"),
    "plastisul-teste.com.br": company("Plastisul", "23456789", cnae="2229399",
                                      desc="Fabricação de artefatos de material plástico para outros usos",
                                      porte="DEMAIS", capital=5_000_000.0),
    "baixada-teste.com.br": company("Baixada", "34567890", situacao="BAIXADA"),
    "lanches-teste.com.br": company("Lanches", "45678901", cnae="5611201", desc="Restaurantes e similares",
                                    porte="ME", capital=20000.0),
    "mei-teste.com.br": company("Mei", "56789012", porte="MEI", capital=5000.0),
}


def seed_cache(cache) -> None:
    for domain, record in COMPANIES.items():
        cache.set("rdap", domain, record["cnpj"])
        cache.set("site", domain, {"paginas": [f"https://{domain}/"], "achados": [
            {"cnpj": record["cnpj"], "url": f"https://{domain}/", "pagina": "home", "terceiro": False,
             "trecho": f"© 2025 {record['nome_fantasia']} - CNPJ {cnpj.fmt(record['cnpj'])}"}]})
        cache.set("receita", record["cnpj"], record)


@pytest.fixture
def file_cache(tmp_path):
    cache = cnpj.FileCache(str(tmp_path / "cache.json"))
    seed_cache(cache)
    return cache


# ── Database ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def database():
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        c.execute(open(os.path.join(ROOT, "app", "schema.sql")).read())
    yield
    import db
    if getattr(db._local, "conn", None) is not None:
        db._local.conn.close()
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture
def clean_db(database):
    import db
    db.conn().execute("TRUNCATE leads, jobs, llm_usage, cache, journal_state")
    db.conn().execute("DELETE FROM profiles")
    db.conn().execute("DELETE FROM tenants WHERE id <> 1")
    db.conn().execute("UPDATE tenants SET daily_lead_quota = 200, monthly_lead_quota = 1000, "
                      "quota_warned_month = NULL WHERE id = 1")
    seed_cache(db.DbCache())
    return db


# ── Fake HubSpot ──────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def fake_server():
    server = uvicorn.Server(uvicorn.Config(fake_hubspot.app, host="127.0.0.1", port=FAKE_PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{FAKE_PORT}"
    server.should_exit = True


@pytest.fixture
def fake_hs(fake_server):
    fake_hubspot.reset()
    return fake_hubspot


def signed_webhook(client, events: list[dict], secret: str = "fake-client-secret"):
    import base64
    import hashlib
    import hmac

    body = json.dumps(events)
    ts = str(int(time.time() * 1000))
    url = "http://testserver/hubspot/webhook"
    sig = base64.b64encode(hmac.new(secret.encode(), f"POST{url}{body}{ts}".encode(), hashlib.sha256).digest()).decode()
    return client.post("/hubspot/webhook", content=body, headers={
        "x-hubspot-signature-v3": sig, "x-hubspot-request-timestamp": ts, "content-type": "application/json"})
