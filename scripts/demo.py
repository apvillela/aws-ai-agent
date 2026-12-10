"""
Demo without a HubSpot account (make demo): installs a test portal on the fake HubSpot,
sends real leads through the signed webhook, waits for the worker and writes an HTML report
with the ranking, the reason and the proof of each CNPJ.

    python scripts/demo.py data/demo/leads.csv demo/relatorio.html

Runs inside the compose network (API_URL, FAKE_URL); the companies' data is fetched live
from public sources (registro.br, their sites, BrasilAPI).
"""

import base64
import csv
import hashlib
import hmac
import html
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import cnpj  # noqa: E402
import db  # noqa: E402
import scoring  # noqa: E402

API = os.environ.get("API_URL", "http://api:8000")
FAKE = os.environ.get("FAKE_URL", "http://fake-hubspot:9090")
HUB = 4242
OWNERS = ["901", "902", "903"]  # three fictional sellers


def _internal(url: str, base: str) -> str:
    """The URLs HubSpot and our API hand out point at localhost; inside compose use the service."""
    p = urlparse(url)
    return f"{base}{p.path}" + (f"?{p.query}" if p.query else "")


def install() -> dict:
    requests.post(f"{FAKE}/_test/reset", timeout=10)
    start = requests.get(f"{API}/hubspot/install", allow_redirects=False, timeout=10)
    approve = requests.get(_internal(start.headers["location"], FAKE) + f"&hub_id={HUB}",
                           allow_redirects=False, timeout=10)
    back = requests.get(_internal(approve.headers["location"], API), timeout=30)
    back.raise_for_status()
    q = parse_qs(urlparse(approve.headers["location"]).query)
    assert q.get("code"), "fake HubSpot returned no authorization code"
    for _ in range(60):
        tenant = db.tenant_by_hub(HUB)
        if tenant:
            return tenant
        time.sleep(0.5)
    raise SystemExit("install did not create the tenant")


def send(leads: list[dict]) -> list[str]:
    contacts = [{"id": str(2000 + i), "email": lead["email"], "hubspot_owner_id": OWNERS[i % len(OWNERS)]}
                for i, lead in enumerate(leads)]
    requests.post(f"{FAKE}/_test/contacts/{HUB}", json=contacts, timeout=10).raise_for_status()
    url = os.environ["WEBHOOK_URL"]  # the URL HubSpot would have signed
    secret = os.environ["HUBSPOT_CLIENT_SECRET"].encode()
    ids = [c["id"] for c in contacts]
    for i in range(0, len(ids), 10):
        body = json.dumps([{"portalId": HUB, "objectId": int(cid), "subscriptionType": "contact.creation",
                            "occurredAt": int(time.time() * 1000)} for cid in ids[i:i + 10]])
        ts = str(int(time.time() * 1000))
        sig = base64.b64encode(hmac.new(secret, f"POST{url}{body}{ts}".encode(), hashlib.sha256).digest()).decode()
        r = requests.post(f"{API}/hubspot/webhook", data=body, timeout=30, headers={
            "x-hubspot-signature-v3": sig, "x-hubspot-request-timestamp": ts, "content-type": "application/json"})
        r.raise_for_status()
    return ids


LOGS_HINT = "make demo-logs"


def wait(tenant: dict, ids: list[str], timeout: int = 900) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = requests.get(f"{FAKE}/_test/state", timeout=10).json()["portals"][str(HUB)]
        done = sum(1 for cid in ids if state["contacts"][cid].get("sentinel_tier"))
        print(f"\r  {done}/{len(ids)} leads pontuados", end="", flush=True)
        if done == len(ids):
            print()
            return state
        jobs = db.conn().execute(
            "SELECT count(*) FILTER (WHERE status = 'dead') AS dead, "
            "count(*) FILTER (WHERE topic = 'enrich') AS queued, "
            "count(*) FILTER (WHERE status = 'pending') AS waiting "
            "FROM jobs WHERE tenant_id = %s", (tenant["id"],)).fetchone()
        if jobs["dead"]:
            raise SystemExit(f"\n{jobs['dead']} job(s) falharam de vez; veja `{LOGS_HINT}`")
        if jobs["queued"] < len(ids) and not jobs["waiting"] and done >= jobs["queued"]:
            raise SystemExit(f"\nsó {jobs['queued']} de {len(ids)} leads entraram na fila (cota?); veja `{LOGS_HINT}`")
        time.sleep(3)
    raise SystemExit(f"\nnem todos os leads foram pontuados em {timeout}s; veja `{LOGS_HINT}`")


# ── Report ────────────────────────────────────────────────────────────────────

STAMP = {"HOT": "Ligar hoje", "WARM": "Qualificar", "COLD": "Não priorizar"}
SOURCE_SHORT = {"registro_br": "registro.br", "email_receita": "E-mail declarado na Receita",
                "campo_formulario": "Formulário", "home": "Rodapé do site", "privacidade": "Política de privacidade",
                "termos": "Termos de uso", "contato": "Página de contato", "sobre": "Página institucional"}

CSS = """
:root{--paper:#e9eee8;--sheet:#f7f9f5;--ink:#17261f;--ink-2:#4b5c53;--rule:#bfcbc2;--rule-2:#d6ded8;
--hot:#b4232c;--warm:#8f6200;--cold:#5b6b71;--link:#1d5a86;color-scheme:light}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font-family:"Archivo",ui-sans-serif,sans-serif;
font-size:16px;line-height:1.5;font-variant-numeric:tabular-nums}
.wrap{max-width:1040px;margin:0 auto;padding:40px 24px 64px}
header.top{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;
border-bottom:2px solid var(--ink);padding-bottom:10px}
.brand{font-weight:800;font-stretch:118%;font-size:1.05rem;letter-spacing:.01em}
.brand small{font-weight:500;font-stretch:100%;color:var(--ink-2);margin-left:10px;font-size:.9rem}
.when{color:var(--ink-2);font-size:.9rem}
h1{font-stretch:112%;font-weight:780;font-size:clamp(2rem,5.6vw,3.5rem);line-height:1.04;
letter-spacing:-.012em;margin:36px 0 14px;max-width:17ch}
.lede{max-width:64ch;color:var(--ink-2);font-size:1.06rem;margin:0 0 28px}
.tally{display:grid;grid-template-columns:repeat(6,1fr);border:1px solid var(--ink);background:var(--sheet);margin:0 0 40px}
.tally div{padding:10px 12px 12px;border-right:1px solid var(--rule)}
.tally div:last-child{border-right:0}
.tally dt{font-size:.8rem;color:var(--ink-2)}
.tally dd{margin:2px 0 0;font-stretch:80%;font-weight:720;font-size:1.9rem;line-height:1.1}
.tally .hot dd{color:var(--hot)}.tally .warm dd{color:var(--warm)}.tally .cold dd{color:var(--cold)}
ol.queue{list-style:none;margin:0;padding:0;display:grid;gap:14px}
.ficha{position:relative;display:grid;grid-template-columns:3.4rem 1fr 6.2rem;background:var(--sheet);
border:1px solid var(--rule);border-top:3px solid var(--ink)}
.ficha.cold{border-top-color:var(--rule)}
.rank{padding:16px 0 0 14px;font-stretch:75%;font-weight:700;font-size:1.5rem;color:var(--ink-2)}
.body{padding:14px 14px 16px 6px;min-width:0}
.name{font-weight:700;font-stretch:104%;font-size:1.22rem;line-height:1.2;margin:2px 7.5rem 10px 0}
.fields{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border:1px solid var(--rule-2);margin:0 0 12px}
.fields div{padding:6px 9px 7px;border-right:1px solid var(--rule-2);min-width:0}
.fields div:last-child{border-right:0}
.fields dt{font-size:.74rem;color:var(--ink-2)}
.fields dd{margin:1px 0 0;font-size:.92rem;font-weight:560;overflow-wrap:anywhere}
.fields dd.none{color:var(--ink-2);font-weight:400}
.why{margin:0 0 10px;max-width:70ch}
.proof{font-size:.88rem;color:var(--ink-2);margin:0}
.proof a{color:var(--link);text-underline-offset:2px}
.proof a:focus-visible{outline:2px solid var(--link);outline-offset:2px}
.nota{border-left:1px solid var(--rule-2);padding:14px 10px;text-align:center;display:flex;flex-direction:column;justify-content:flex-start}
.nota dt{font-size:.74rem;color:var(--ink-2)}
.nota dd{margin:0;font-stretch:72%;font-weight:760;font-size:2.6rem;line-height:1}
.nota dd small{display:block;font-size:.8rem;font-weight:500;font-stretch:100%;color:var(--ink-2);margin-top:4px}
.stamp{position:absolute;top:12px;right:7.4rem;padding:4px 10px 3px;border:3px double currentColor;
border-radius:4px;transform:rotate(-5deg);font-stretch:70%;font-weight:800;font-size:1rem;letter-spacing:.06em;
text-transform:uppercase;white-space:nowrap;opacity:.9;mix-blend-mode:multiply;
-webkit-mask-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='60'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/%3E%3CfeColorMatrix values='0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 -2.2 2.1'/%3E%3C/filter%3E%3Crect width='160' height='60' filter='url(%23n)'/%3E%3C/svg%3E");
mask-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='60'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/%3E%3CfeColorMatrix values='0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 -2.2 2.1'/%3E%3C/filter%3E%3Crect width='160' height='60' filter='url(%23n)'/%3E%3C/svg%3E")}
.stamp.hot{color:var(--hot)}.stamp.warm{color:var(--warm)}.stamp.cold{color:var(--cold);transform:rotate(-3deg)}
@media (prefers-reduced-motion:no-preference){
.stamp{animation:land .42s cubic-bezier(.2,.9,.3,1.2) both;animation-delay:calc(var(--i)*70ms + 250ms)}
@keyframes land{from{opacity:0;transform:rotate(-14deg) scale(1.6)}to{opacity:.9}}}
footer{margin-top:40px;padding-top:12px;border-top:1px solid var(--rule);color:var(--ink-2);font-size:.85rem;max-width:72ch}
@media (max-width:760px){.tally{grid-template-columns:repeat(3,1fr)}
.tally div:nth-child(3){border-right:0}.tally div:nth-child(-n+3){border-bottom:1px solid var(--rule)}}
@media (max-width:600px){.wrap{padding:22px 16px 48px}
h1{margin-top:24px}
.tally{grid-template-columns:repeat(2,1fr)}
.tally div{border-right:1px solid var(--rule)!important;border-bottom:1px solid var(--rule)}
.tally div:nth-child(2n){border-right:0!important}.tally div:nth-last-child(-n+2){border-bottom:0}
.ficha{grid-template-columns:auto 1fr auto;grid-template-rows:auto auto}
.rank{grid-column:1;grid-row:1;padding:12px 0 0 14px;font-size:1.25rem}
.nota{grid-column:3;grid-row:1;border-left:0;padding:10px 14px 0;flex-direction:row;align-items:baseline;gap:6px}
.nota dd{font-size:1.9rem}.nota dd small{display:inline;margin:0 0 0 3px}
.body{grid-column:1/-1;grid-row:2;padding:6px 14px 16px}
.name{margin:0 0 10px;font-size:1.1rem}
.stamp{left:3.2rem;right:auto;top:14px;font-size:.84rem}
.fields{grid-template-columns:1fr}
.fields div{border-right:0;border-bottom:1px solid var(--rule-2)}.fields div:last-child{border-bottom:0}}
"""


def _proof_html(row: dict) -> str:
    if not row["cnpj"]:
        return '<p class="proof">Nenhuma fonte independente confirmou um CNPJ para este domínio.</p>'
    links, seen = [], set()
    for e in row["cnpj_evidencias"] or []:
        key = e.get("pagina") if e.get("fonte") == "site" else e.get("fonte")
        label = SOURCE_SHORT.get(key or "", key or "")
        if label in seen:
            continue
        seen.add(label)
        url = e.get("url") or ""
        links.append(f'<a href="{html.escape(url)}" rel="noopener noreferrer">{html.escape(label)}</a>'
                     if urlparse(url).scheme in ("http", "https") else html.escape(label))
    return f'<p class="proof">Prova do CNPJ: {", ".join(links) or html.escape(row["cnpj_fonte"] or "")}.</p>'


def _ficha(i: int, row: dict) -> str:
    tier = row["tier"]
    empresa = row["empresa"] or {}
    name = scoring.company_name(empresa) if empresa else (row["email_domain"] or "Lead sem empresa")
    why = row["summary"] or ""
    head = scoring.headline(tier, float(row["score"]))
    why = why[len(head):].strip() if why.startswith(head) else why
    activity = empresa.get("cnae_descricao") or ""
    cnpj_cell = (f"<dd>{html.escape(cnpj.fmt(row['cnpj']))}</dd>" if row["cnpj"]
                 else '<dd class="none">Não confirmado</dd>')
    return f"""
<li class="ficha {tier.lower()}">
  <div class="rank" aria-label="Posição {i}">{i}</div>
  <div class="body">
    <h2 class="name">{html.escape(name)}</h2>
    <span class="stamp {tier.lower()}" style="--i:{i}">{STAMP[tier]}</span>
    <dl class="fields">
      <div><dt>Domínio do e-mail</dt><dd>{html.escape(row["email_domain"] or "")}</dd></div>
      <div><dt>CNPJ</dt>{cnpj_cell}</div>
      <div><dt>Atividade na Receita</dt><dd{' class="none"' if not activity else ''}>{html.escape(activity or "Sem dados da Receita")}</dd></div>
    </dl>
    <p class="why">{html.escape(why)}</p>
    {_proof_html(row)}
  </div>
  <dl class="nota"><dt>Nota</dt><dd>{float(row["score"]):.0f}<small>de 100</small></dd></dl>
</li>"""


def render(tenant: dict, state: dict, elapsed: float, out: str) -> None:
    rows = db.conn().execute(
        "SELECT email_domain, cnpj, cnpj_fonte, cnpj_evidencias, empresa, score, tier, summary FROM leads "
        "WHERE tenant_id = %s ORDER BY score DESC, email_domain", (tenant["id"],)).fetchall()
    n = len(rows)
    count = {t: sum(r["tier"] == t for r in rows) for t in ("HOT", "WARM", "COLD")}
    # Only CNPJs found from the domain count as "found by Sentinel"; a typed one was given.
    proven = sum(bool(r["cnpj"]) and r["cnpj_fonte"] != "campo_formulario" for r in rows)
    personal = sum(cnpj.is_personal(r["email_domain"] or "") for r in rows)
    tasks = len(state.get("tasks", []))
    hot = count["HOT"]
    title = (f"Ligue hoje para {hot} destes {n} leads." if hot else f"Nenhum destes {n} leads pede ligação hoje.")
    task_note = (f"{tasks} tarefas já estão na fila dos vendedores no HubSpot." if tasks >= hot
                 else f"{tasks} de {hot} tarefas já foram criadas no HubSpot; as demais estão a caminho.")
    lede = (f"O Sentinel achou o CNPJ de {proven} empresas pelo domínio do e-mail, com prova, e leu os dados "
            f"públicos da Receita. Cada ficha diz por que o lead está nesta posição. {task_note}")
    tally = [("hot", "Quentes", count["HOT"]), ("warm", "Mornos", count["WARM"]), ("cold", "Frios", count["COLD"]),
             ("", "CNPJ com prova", f"{proven}/{n}"), ("", "E-mail pessoal", personal), ("", "Tarefas criadas", tasks)]
    tally_html = "".join(f'<div class="{c}"><dt>{label}</dt><dd>{value}</dd></div>' for c, label, value in tally)
    when = datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y, %H:%M")  # Brasília, no DST
    page = f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sentinel: fila de prioridades</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..800&display=swap" rel="stylesheet">
<style>{CSS}</style></head>
<body><div class="wrap">
<header class="top"><div class="brand">Sentinel<small>Portal de teste {HUB}</small></div>
<div class="when">{when}, {n} leads{f" em {elapsed:.0f} s" if elapsed else ""}</div></header>
<h1>{html.escape(title)}</h1>
<p class="lede">{html.escape(lede)}</p>
<dl class="tally">{tally_html}</dl>
<ol class="queue">{"".join(_ficha(i, r) for i, r in enumerate(rows, 1))}</ol>
<footer>Demonstração com o HubSpot simulado: os contatos são fictícios, as empresas e os dados da Receita são reais e
públicos. A nota sai de regras fixas sobre os dados da Receita e o perfil de cliente ideal; nenhuma IA inventa números.</footer>
</div></body></html>"""
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Relatório: {out}  ({count['HOT']} quentes, {count['WARM']} mornos, {count['COLD']} frios, "
          f"CNPJ com prova {proven}/{n}, {tasks} tarefas)")


def main() -> None:
    leads_csv, out = sys.argv[1], sys.argv[2]
    if "--so-relatorio" in sys.argv:  # re-render from what the running demo already scored
        state = requests.get(f"{FAKE}/_test/state", timeout=10).json()["portals"][str(HUB)]
        render(db.tenant_by_hub(HUB), state, 0, out)
        return
    leads = [r for r in csv.DictReader(open(leads_csv, encoding="utf-8")) if r.get("email")][:30]
    print(f"Instalando o Sentinel no portal de teste {HUB}...")
    tenant = install()
    started = time.time()
    print(f"Enviando {len(leads)} leads pelo webhook assinado...")
    ids = send(leads)
    state = wait(tenant, ids)
    hot = db.conn().execute("SELECT count(*) AS n FROM leads WHERE tenant_id = %s AND tier = 'HOT'",
                            (tenant["id"],)).fetchone()["n"]
    for _ in range(20):  # tasks are created right after the write-back
        if len(state.get("tasks", [])) >= hot:
            break
        time.sleep(1)
        state = requests.get(f"{FAKE}/_test/state", timeout=10).json()["portals"][str(HUB)]
    render(tenant, state, time.time() - started, out)


if __name__ == "__main__":
    main()
