"""
Offline backtest: score a CSV of old leads and compare with what really happened.

    python scripts/backtest.py leads.csv [--icp icp.json] [--out ranking.csv] [--offline] [--llm]
    python scripts/backtest.py --sintetico data/backtest/sintetico.csv   # builds a demo CSV + cache

CSV columns (header names are matched loosely, case-insensitive):
  e-mail (required): email | e-mail | contact_email
  resultado:         resultado | status | etapa | won | ganho  → ganho/won/closedwon/1/sim = won,
                     perdido/lost/closedlost/0/não = lost, anything else = open (left out of the summary)
  optional:          cnpj | empresa/company | funcionarios/numemployees | setor/industry

The outcome column is never shown to the scorer. Output: the ranking (CSV) and a summary
in pt-BR, headed by "X dos Y negócios ganhos seriam HOT". Without --llm no Gemini call is
made; the reason comes from the same deterministic template the worker falls back to.
"""

import argparse
import csv
import json
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import cnpj  # noqa: E402
import scoring  # noqa: E402
from agent import MemoryBudget, enrich_lead  # noqa: E402

DEFAULT_CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "cache", "cnpj_cache.json")
WON = {"ganho", "ganha", "won", "closedwon", "closed won", "1", "sim", "true", "fechado ganho", "venda"}
LOST = {"perdido", "perdida", "lost", "closedlost", "closed lost", "0", "nao", "não", "false", "fechado perdido"}
COLUMNS = {
    "email": ("email", "e-mail", "contact_email", "e_mail"),
    "resultado": ("resultado", "status", "etapa", "won", "ganho", "outcome", "deal_stage", "dealstage"),
    "cnpj": ("cnpj",),
    "empresa": ("empresa", "company", "company_name"),
    "funcionarios": ("funcionarios", "numemployees", "employees"),
    "setor": ("setor", "industry"),
}


def _col(header: list[str], key: str) -> str | None:
    lowered = {h.strip().lower(): h for h in header}
    return next((lowered[c] for c in COLUMNS[key] if c in lowered), None)


def outcome(value: str) -> str:
    v = (value or "").strip().lower()
    return "won" if v in WON else "lost" if v in LOST else "open"


def run(path: str, icp: dict, out: str, cache_path: str, use_llm: bool, offline: bool) -> dict:
    cnpj.OFFLINE = offline
    cache = cnpj.FileCache(cache_path)
    reader = csv.DictReader(open(path, encoding="utf-8-sig"))
    header = reader.fieldnames or []
    col = {k: _col(header, k) for k in COLUMNS}
    if not col["email"]:
        sys.exit(f"CSV precisa de uma coluna de e-mail; colunas encontradas: {header}")
    budget = MemoryBudget(0.05)
    rows = []
    for i, row in enumerate(reader, 1):
        lead = {
            "contact_email": row[col["email"]],
            "cnpj": row.get(col["cnpj"] or "") or None,
            "numemployees": int(row[col["funcionarios"]]) if col["funcionarios"] and (row[col["funcionarios"]] or "").isdigit() else None,
            "industry": row.get(col["setor"] or "") or None,
        }
        r = enrich_lead(lead, icp, icp.get("perfis", []), cache=cache, budget=budget, use_llm=use_llm)
        empresa = r["empresa"] or {}
        rows.append({
            "linha": i, "dominio": r["email_domain"],
            "empresa": empresa.get("nome_fantasia") or empresa.get("razao_social") or row.get(col["empresa"] or "", ""),
            "cnpj": cnpj.fmt(r["cnpj"]) if r["cnpj"] else "", "fonte_cnpj": r["cnpj_fonte"] or "",
            "score": r["score"], "tier": r["tier"], "motivo": r["summary"],
            "resultado_real": outcome(row.get(col["resultado"] or "", "")),
        })
        print(f"  [{i}] {r['email_domain']:32} {r['tier']:4} {r['score']:5.1f}", file=sys.stderr, flush=True)

    rows.sort(key=lambda x: x["score"], reverse=True)
    for pos, r in enumerate(rows, 1):
        r["posicao"] = pos
    fields = ["posicao", "score", "tier", "resultado_real", "empresa", "dominio", "cnpj", "fonte_cnpj", "motivo", "linha"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows({k: r[k] for k in fields} for r in rows)
    summary = summarize(rows)
    if use_llm:
        summary["llm"] = {"chamadas": budget.calls, "custo_usd": round(budget.spent, 5)}
    return summary


def summarize(rows: list[dict]) -> dict:
    closed = [r for r in rows if r["resultado_real"] in ("won", "lost")]
    won = [r for r in closed if r["resultado_real"] == "won"]
    by_tier = {t: [r for r in closed if r["tier"] == t] for t in ("HOT", "WARM", "COLD")}
    hot_won = [r for r in won if r["tier"] == "HOT"]
    base_rate = len(won) / len(closed) if closed else 0

    # Pairwise agreement (AUC): of every (won, lost) pair, how often the won lead scored higher.
    lost = [r for r in closed if r["resultado_real"] == "lost"]
    pairs = len(won) * len(lost)
    agree = sum(1.0 if w["score"] > l["score"] else 0.5 if w["score"] == l["score"] else 0.0
                for w in won for l in lost)

    print(f"\nBacktest Sentinel: {len(rows)} leads ({len(won)} ganhos, {len(closed) - len(won)} perdidos, "
          f"{len(rows) - len(closed)} em aberto, fora da conta)")
    if won:
        print(f"{len(hot_won)} dos {len(won)} negócios ganhos seriam HOT ({100 * len(hot_won) / len(won):.0f}%).")
    if not closed:  # no outcome column: just the ranking's shape
        print("Sem resultados fechados; distribuição:",
              ", ".join(f"{t} {sum(r['tier'] == t for r in rows)}" for t in ("HOT", "WARM", "COLD")))
    for tier, items in (by_tier.items() if closed else []):
        wins = sum(r["resultado_real"] == "won" for r in items)
        rate = wins / len(items) if items else 0
        lift = f", {rate / base_rate:.1f}x a média".replace(".", ",") if base_rate and items else ""
        print(f"  {tier:4}: {len(items):3} leads, {wins:3} ganhos (taxa de ganho {100 * rate:.0f}%{lift})")
    if pairs:
        print(f"Concordância par a par (ganho acima de perdido): {100 * agree / pairs:.0f}%")
    found = sum(bool(r["cnpj"]) for r in rows)
    personal = sum(cnpj.is_personal(r["dominio"]) for r in rows if r["dominio"])
    print(f"CNPJ achado com prova: {found}/{len(rows)}; e-mail pessoal: {personal}")
    missed = [r for r in won if r["tier"] != "HOT"]
    if missed:
        print("Ganhos que não seriam HOT:")
        for r in missed[:10]:
            print(f"  - {r['empresa'] or r['dominio']}: {r['motivo'][:140]}")
    return {"leads": len(rows), "ganhos": len(won), "ganhos_hot": len(hot_won),
            "concordancia": round(agree / pairs, 3) if pairs else None,
            "hot": len(by_tier["HOT"]), "hot_ganhos": sum(r["resultado_real"] == "won" for r in by_tier["HOT"]),
            "cnpj_achado": found}


# ── Synthetic demo data ───────────────────────────────────────────────────────

def _make_cnpj(rng: random.Random) -> str:
    base = f"{rng.randint(10_000_000, 99_999_999)}0001"
    for _ in range(2):
        weights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(base):]
        r = sum(int(a) * w for a, w in zip(base, weights)) % 11
        base += "0" if r < 2 else str(11 - r)
    return base


def synthetic(path: str, n: int = 80, seed: int = 7) -> None:
    """
    A realistic-looking CSV for a fictional customer that sells maintenance software to
    industry, plus a cache holding fictional Receita, registro.br and site data, so the
    backtest runs offline. Outcomes come from a hidden, noisy rule (industry fit, size,
    age, plus luck); it demonstrates the tool and proves nothing about real accuracy.
    """
    rng = random.Random(seed)
    in_icp = [("2539001", "Serviços de usinagem, tornearia e solda"),
              ("2822402", "Fabricação de máquinas, equipamentos e aparelhos para transporte e elevação de cargas"),
              ("2512800", "Fabricação de esquadrias de metal"),
              ("2229399", "Fabricação de artefatos de material plástico para outros usos"),
              ("3314710", "Manutenção e reparação de máquinas e equipamentos para uso geral"),
              ("4661300", "Comércio atacadista de máquinas, aparelhos e equipamentos para uso agropecuário"),
              ("7112000", "Serviços de engenharia")]
    off_icp = [("4781400", "Comércio varejista de artigos do vestuário e acessórios"),
               ("5611201", "Restaurantes e similares"),
               ("9602501", "Cabeleireiros, manicure e pedicure"),
               ("6911701", "Serviços advocatícios"),
               ("8599604", "Treinamento em desenvolvimento profissional e gerencial"),
               ("6201501", "Desenvolvimento de programas de computador sob encomenda")]
    words_a = ["Metal", "Usin", "Tecno", "Indu", "Forja", "Plast", "Mecan", "Agro", "Fort", "Prime",
               "Vale", "Serra", "Nova", "Delta", "Alfa", "Sul", "Norte", "Real"]
    words_b = ["fix", "pro", "max", "tec", "flex", "bras", "nort", "line", "mec", "forte", "sul", "lar"]
    cache = cnpj.FileCache(path.replace(".csv", "_cache.json"))
    rows, used = [], set()
    for i in range(n):
        kind = rng.choices(["personal", "mei", "closed", "company"], [0.22, 0.08, 0.05, 0.65])[0]
        name = rng.choice(words_a) + rng.choice(words_b)
        while name in used:
            name = rng.choice(words_a) + rng.choice(words_b) + str(rng.randint(2, 99))
        used.add(name)
        domain = f"{name.lower()}-sint.com.br"
        fit = rng.random() < 0.55
        code, desc = rng.choice(in_icp if fit else off_icp)
        porte = rng.choices(["ME", "EPP", "DEMAIS"], [0.4, 0.35, 0.25])[0]
        age = rng.uniform(0.4, 30)
        p_win = 0.03
        if kind == "personal":
            email = f"{name.lower()}{rng.randint(1, 99)}@{rng.choice(['gmail.com', 'hotmail.com', 'outlook.com'])}"
        else:
            email = f"{rng.choice(['compras', 'contato', 'manutencao', 'diretoria', 'engenharia'])}@{domain}"
            number = _make_cnpj(rng)
            record = {
                "cnpj": number, "razao_social": f"{name.upper()} {'INDUSTRIA' if fit else 'SERVICOS'} LTDA",
                "nome_fantasia": name.upper(), "situacao": "ATIVA", "data_situacao": None,
                "data_abertura": f"{2026 - int(age)}-03-01", "porte": porte, "mei": False,
                "capital_social": round(rng.lognormvariate(11.5, 1.3), 2), "cnae": code, "cnae_descricao": desc,
                "cnaes_secundarios": [], "natureza_juridica": "Sociedade Empresária Limitada", "uf": rng.choice(["SP", "RS", "SC", "PR", "MG"]),
                "municipio": "", "matriz": True, "email_dominios": [], "fonte_dados": "sintetico",
            }
            if kind == "mei":
                record.update(porte="MEI", mei=True, capital_social=5000.0, natureza_juridica="Empresário (Individual)")
            if kind == "closed":
                record.update(situacao=rng.choice(["BAIXADA", "INAPTA"]), data_situacao="2024-06-30")
            cache.set("receita", number, record)
            findable = rng.random() < 0.88
            cache.set("rdap", domain, number if findable else "")
            cache.set("site", domain, {"paginas": [f"https://{domain}/"], "achados": [
                {"cnpj": number, "url": f"https://{domain}/", "pagina": "home", "terceiro": False,
                 "trecho": f"© 2025 {name} - CNPJ {cnpj.fmt(number)}"}] if findable and rng.random() < 0.7 else []})
            if kind == "company":
                p_win = 0.05 + (0.30 if fit else 0) + (0.10 if porte != "ME" else 0) + (0.05 if age >= 3 else 0)
        status = rng.choices(["won", "lost", "open"], [p_win, 1 - p_win - 0.12, 0.12])[0] if p_win < 0.88 else "won"
        rows.append({"email": email, "empresa": name if kind != "personal" else "",
                     "resultado": {"won": "ganho", "lost": "perdido", "open": "em andamento"}[status]})
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["email", "empresa", "resultado"])
        w.writeheader()
        w.writerows(rows)
    icp = {**scoring.DEFAULT_ICP,
           "nome": "Exemplo: software de manutenção para indústria",
           "cnae_alvo": {"22": "indústria de plástico", "25": "indústria de produtos de metal",
                         "28": "indústria de máquinas", "33": "manutenção industrial",
                         "4661": "atacado de máquinas", "7112": "engenharia"},
           "portes": {"DEMAIS": 1.0, "EPP": 1.0, "ME": 0.5, "MEI": 0.0}}
    with open(path.replace(".csv", "_icp.json"), "w", encoding="utf-8") as f:
        json.dump(icp, f, ensure_ascii=False, indent=1)
    print(f"{len(rows)} leads em {path}; cache e ICP ao lado. Outcomes: {dict(Counter(r['resultado'] for r in rows))}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--icp", help="ICP em JSON (padrão: ICP de exemplo)")
    ap.add_argument("--out", help="ranking de saída (padrão: <csv>_ranking.csv)")
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--offline", action="store_true", help="só cache, sem rede")
    ap.add_argument("--llm", action="store_true", help="motivo escrito pelo agente (gasta Gemini)")
    ap.add_argument("--sintetico", help="gera um CSV sintético de demonstração neste caminho")
    args = ap.parse_args()
    if args.sintetico:
        synthetic(args.sintetico)
        sys.exit(0)
    if not args.csv:
        ap.error("informe o CSV")
    icp = json.load(open(args.icp, encoding="utf-8")) if args.icp else scoring.DEFAULT_ICP
    run(args.csv, icp, args.out or args.csv.replace(".csv", "_ranking.csv"), args.cache, args.llm, args.offline)
