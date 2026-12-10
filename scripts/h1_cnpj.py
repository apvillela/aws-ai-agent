"""
H1: how often does the cascade find the right CNPJ from a company domain?

    python scripts/h1_cnpj.py data/h1/dominios.csv --out data/h1/resultado.csv
    python scripts/h1_cnpj.py --avaliar data/h1/conferencia.csv

Run mode writes one row per domain (CNPJ written only at high confidence, with the proof).
Evaluate mode reads the hand-checked file (column `veredito`: certo | errado | sem_resposta)
and prints coverage (acerto = right answers / all domains) and precision (right / written).
Public sources only, throttled per host, cached in data/cache/ (30 days, no partner data).
"""

import argparse
import csv
import json
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import cnpj  # noqa: E402

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "cache", "cnpj_cache.json")
FIELDS = ["dominio", "empresa", "porte_estimado", "cnpj", "confianca", "fonte", "razao_social",
          "nome_fantasia", "situacao", "prova", "observacao", "candidatos", "segundos"]


def run(path: str, out: str, cache_path: str = CACHE) -> None:
    cache = cnpj.FileCache(cache_path)
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    done = {}
    if os.path.exists(out):  # resumable: a rerun skips domains already answered
        done = {r["dominio"]: r for r in csv.DictReader(open(out, encoding="utf-8"))}
    results = []
    for i, row in enumerate(rows, 1):
        domain = row["dominio"].strip().lower()
        if domain in done:
            results.append(done[domain])
            continue
        start = time.time()
        try:
            r = cnpj.find(domain, cache=cache)
        except Exception as exc:
            r = {"cnpj": None, "confianca": None, "fonte": None, "empresa": None, "candidatos": [],
                 "observacao": f"erro: {type(exc).__name__}: {exc}"[:200], "evidencias": []}
        empresa = r.get("empresa") or {}
        results.append({
            "dominio": domain, "empresa": row.get("empresa", ""), "porte_estimado": row.get("porte_estimado", ""),
            "cnpj": cnpj.fmt(r["cnpj"]) if r["cnpj"] else "", "confianca": r["confianca"] or "",
            "fonte": r["fonte"] or "", "razao_social": empresa.get("razao_social", ""),
            "nome_fantasia": empresa.get("nome_fantasia", ""), "situacao": empresa.get("situacao", ""),
            "prova": cnpj.proof_text(r) if r.get("cnpj") else "", "observacao": r["observacao"],
            "candidatos": json.dumps([{k: c.get(k) for k in ("cnpj", "confianca", "fontes", "razao_social", "motivo")}
                                      for c in r["candidatos"]], ensure_ascii=False),
            "segundos": f"{time.time() - start:.1f}",
        })
        print(f"[{i:3}/{len(rows)}] {domain:32} {results[-1]['confianca'] or '-':5} {results[-1]['cnpj'] or '':18} "
              f"{results[-1]['razao_social'][:40]}", flush=True)
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(results)
    summarize(results)


def summarize(results: list[dict]) -> None:
    n = len(results)
    written = [r for r in results if r["cnpj"]]
    print(f"\n{n} domínios | CNPJ gravado (confiança alta): {len(written)} ({100 * len(written) / n:.0f}%)")
    print("confiança:", dict(Counter(r["confianca"] or "nenhum" for r in results)))
    print("fonte principal:", dict(Counter(r["fonte"] for r in written)))
    by_size = Counter(r["porte_estimado"] for r in results)
    hits = Counter(r["porte_estimado"] for r in written)
    print("cobertura por porte:", {k: f"{hits[k]}/{v}" for k, v in by_size.items()})
    secs = sorted(float(r["segundos"] or 0) for r in results)
    print(f"tempo por domínio: mediana {secs[len(secs) // 2]:.1f}s, p90 {secs[int(len(secs) * 0.9)]:.1f}s")


def evaluate(path: str) -> None:
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    n = len(rows)
    verdict = Counter(r["veredito"].strip() for r in rows)
    written = verdict["certo"] + verdict["errado"]
    print(f"{n} domínios conferidos: {dict(verdict)}")
    print(f"acerto (certo / todos): {verdict['certo']}/{n} = {100 * verdict['certo'] / n:.0f}%")
    if written:
        print(f"precisão (certo / gravados): {verdict['certo']}/{written} = {100 * verdict['certo'] / written:.1f}%")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--out", default="data/h1/resultado.csv")
    ap.add_argument("--avaliar")
    ap.add_argument("--cache", default=CACHE)
    args = ap.parse_args()
    if args.avaliar:
        evaluate(args.avaliar)
    else:
        run(args.csv, args.out, args.cache)
