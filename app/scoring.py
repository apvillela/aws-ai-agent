"""
Deterministic lead score from public Receita data, compared with the customer's ICP.

The LLM never produces the number. This module computes score, tier and a pt-BR reason
from facts; the agent (agent.py) only decides which tools to call and may rewrite the
reason in its own words. The same function scores the live pipeline and the backtest.

Score (0–100)                         Gates (cap the score, force COLD)
  fit com o ICP (CNAE + RAG)  0–40      empresa não ATIVA na Receita        → ≤ 5
  porte                       0–20      e-mail pessoal sem CNPJ             → ≤ 15
  maturidade (idade)          0–15      MEI quando o ICP não aceita MEI     → ≤ 25
  capital social              0–15      CNAE principal excluído pelo ICP    → ≤ 25
  contato                     0–10      UF fora do ICP                      → ≤ 35
                                       CNPJ sem prova (sem dados da Receita) → abaixo de HOT
"""

import math
import re
from collections import Counter

from cnpj import age_years, fmt, norm

DEFAULT_ICP = {
    "nome": "ICP de exemplo: empresa B2B de serviços, tecnologia, indústria ou atacado",
    "cnae_alvo": {
        "62": "tecnologia da informação", "63": "serviços de informação", "69": "serviços jurídicos e contábeis",
        "70": "consultoria em gestão", "71": "engenharia e arquitetura", "73": "publicidade e pesquisa",
        "74": "serviços profissionais", "46": "comércio atacadista", "49": "transporte terrestre",
        "52": "armazenagem e logística", "10": "indústria de alimentos", "22": "indústria de plástico e borracha",
        "25": "indústria de produtos de metal", "28": "indústria de máquinas", "29": "indústria automotiva",
    },
    "cnae_excluir": {"47": "varejo", "56": "alimentação (bares e restaurantes)", "96": "serviços pessoais",
                     "94": "associações", "84": "administração pública"},
    "portes": {"DEMAIS": 1.0, "EPP": 1.0, "ME": 0.6, "MEI": 0.0},
    "idade_min_anos": 2,
    "capital_min": 50000,
    "ufs": [],
    "limiar_hot": 70,
    "limiar_warm": 40,
    "campo_cnpj": "cnpj",
    "perfis": [
        {"id": "pos-1", "categoria": "positivo",
         "texto": "Empresa B2B de software, tecnologia da informação, desenvolvimento de sistemas, "
                  "consultoria em TI, SaaS, processamento de dados e hospedagem."},
        {"id": "pos-2", "categoria": "positivo",
         "texto": "Indústria de transformação: fabricação de máquinas, equipamentos, peças, produtos de "
                  "metal, plástico, embalagens, alimentos e bebidas vendidos para outras empresas."},
        {"id": "pos-3", "categoria": "positivo",
         "texto": "Comércio atacadista e distribuidores que vendem para outras empresas: atacado de "
                  "máquinas, insumos, peças, materiais de construção, produtos químicos."},
        {"id": "pos-4", "categoria": "positivo",
         "texto": "Serviços profissionais para empresas: contabilidade, advocacia, consultoria em gestão, "
                  "engenharia, publicidade, marketing, pesquisa, recrutamento e treinamento corporativo."},
        {"id": "pos-5", "categoria": "positivo",
         "texto": "Logística e transporte de cargas, armazenagem, operadores logísticos e despacho aduaneiro."},
        {"id": "rf-1", "categoria": "red_flag",
         "texto": "Varejo para consumidor final: lojas, comércio varejista de roupas, calçados, alimentos, "
                  "mercearias, minimercados, farmácias, cosméticos e artigos do lar."},
        {"id": "rf-2", "categoria": "red_flag",
         "texto": "Serviços pessoais e de alimentação para consumidor final: bares, restaurantes, lanchonetes, "
                  "cabeleireiros, salões de beleza, manicure, estética e academias."},
        {"id": "rf-3", "categoria": "red_flag",
         "texto": "Microempreendedor individual sem estrutura, ambulante, atividades domésticas, "
                  "associações, igrejas e entidades sem fins lucrativos."},
    ],
}

# Similarity → points, per retriever. Lexical cosine and embedding cosine live on very
# different scales; each maps its own "clearly related" band onto 0–30 points.
RAG_CALIBRATION = {"lexical": (0.05, 0.30), "pgvector": (0.60, 0.20)}
RAG_MAX_POINTS = 30  # semantic match alone never earns the full 40 that an exact CNAE does


# ── Lexical retriever (works offline, no embeddings) ──────────────────────────

STOPWORDS = set("a o e de da do das dos em no na nos nas para por com sem que ou um uma uns umas "
                "ao aos as os se sua seu suas seus outro outra outros outras etc nao".split())


def _terms(text: str) -> list[str]:
    tokens = re.findall(r"[a-z]{3,}", norm(text))
    return [t[:6] for t in tokens if t not in STOPWORDS]  # 6-char prefix: a crude pt-BR stemmer


def lexical_search(query: str, docs: list[dict], k: int = 3) -> list[dict]:
    """TF-IDF cosine between the query and each ICP document."""
    doc_terms = [Counter(_terms(d["texto"])) for d in docs]
    q_terms = Counter(_terms(query))
    n = len(docs) + 1
    df = Counter(t for terms in doc_terms + [q_terms] for t in terms)
    idf = {t: math.log((n + 1) / (df[t] + 0.5)) for t in df}

    def vec(terms: Counter) -> dict:
        return {t: c * idf[t] for t, c in terms.items()}

    qv = vec(q_terms)
    qn = math.sqrt(sum(v * v for v in qv.values())) or 1.0
    scored = []
    for doc, terms in zip(docs, doc_terms):
        dv = vec(terms)
        dn = math.sqrt(sum(v * v for v in dv.values())) or 1.0
        sim = sum(qv[t] * dv.get(t, 0) for t in qv) / (qn * dn)
        scored.append({"id": doc["id"], "categoria": doc["categoria"], "texto": doc["texto"],
                       "similaridade": round(sim, 4)})
    return sorted(scored, key=lambda m: m["similaridade"], reverse=True)[:k]


def lead_query(empresa: dict | None, industry: str = "") -> str:
    """What the retriever compares with the ICP: the company's activity, in words."""
    parts = []
    if empresa:
        parts += [empresa.get("cnae_descricao") or "", empresa.get("natureza_juridica") or ""]
    if industry:
        parts.append(industry.replace("_", " "))
    return ". ".join(p for p in parts if p)


# ── Formatting ────────────────────────────────────────────────────────────────

def fmt_cnae(code: str) -> str:
    code = re.sub(r"\D", "", code or "")
    return f"{code[:4]}-{code[4]}/{code[5:]}" if len(code) == 7 else code


def fmt_money(value: float) -> str:
    if value >= 1_000_000_000:
        return f"R$ {value / 1_000_000_000:.1f} bi".replace(".", ",")
    if value >= 1_000_000:
        return f"R$ {value / 1_000_000:.1f} mi".replace(".", ",")
    if value >= 1_000:
        return f"R$ {value / 1_000:.0f} mil"
    return f"R$ {value:.0f}"


PORTE_LABEL = {"MEI": "MEI", "ME": "microempresa", "EPP": "empresa de pequeno porte", "DEMAIS": "porte Demais"}
SOURCE_LABEL = {"email_receita": "e-mail cadastrado na Receita", "registro_br": "titular do domínio no registro.br",
                "campo_formulario": "CNPJ informado no formulário", "site_home": "rodapé do site",
                "site_privacidade": "política de privacidade do site", "site_termos": "termos de uso do site",
                "site_contato": "página de contato do site", "site_sobre": "página institucional do site"}


def employees_to_porte(n: int | None) -> str | None:
    if not n:
        return None
    return "DEMAIS" if n >= 100 else ("EPP" if n >= 10 else "ME")


def _prefix_match(code: str, table: dict) -> tuple[str, str] | None:
    for prefix in sorted(table, key=len, reverse=True):
        if code.startswith(re.sub(r"\D", "", prefix)):
            return prefix, table[prefix]
    return None


# ── The score ─────────────────────────────────────────────────────────────────

def score(empresa: dict | None, ctx: dict, icp: dict, matches: list[dict],
          backend: str = "lexical", hot_threshold: int | None = None) -> dict:
    """
    empresa: Receita record (cnpj.receita) or None when no CNPJ was proven.
    ctx: email_domain, personal (bool), cnpj (find() result or None), lead_is_partner,
         numemployees, industry.
    matches: retriever output (top-k ICP documents with similaridade).
    """
    hot = hot_threshold or icp.get("limiar_hot", 70)
    warm = icp.get("limiar_warm", 40)
    fatores: dict[str, dict] = {}
    good: list[str] = []
    bad: list[str] = []
    caps: list[tuple[int, str]] = []

    # Fit with the ICP: exact CNAE rule first, semantic match second.
    cnae = (empresa or {}).get("cnae", "")
    pos = next((m for m in matches if m["categoria"] == "positivo"), None)
    red = next((m for m in matches if m["categoria"] == "red_flag"), None)
    lo, span = RAG_CALIBRATION.get(backend, RAG_CALIBRATION["lexical"])
    rag_points = RAG_MAX_POINTS * max(0.0, min(1.0, ((pos or {}).get("similaridade", 0) - lo) / span)) if pos else 0.0
    red_dominates = bool(red and (not pos or red["similaridade"] > pos["similaridade"])
                         and red["similaridade"] >= lo + span / 3)

    fit, fit_why = 0.0, "atividade sem relação clara com o ICP"
    main_hit = _prefix_match(cnae, icp.get("cnae_alvo", {})) if cnae else None
    side_hit = next((h for c in (empresa or {}).get("cnaes_secundarios", [])
                     if (h := _prefix_match(c, icp.get("cnae_alvo", {})))), None)
    excluded = _prefix_match(cnae, icp.get("cnae_excluir", {})) if cnae else None
    if main_hit:
        fit, fit_why = 40.0, f"atividade principal no ICP ({main_hit[1]})"
    elif side_hit:
        fit, fit_why = 25.0, f"atividade secundária no ICP ({side_hit[1]})"
    if not red_dominates and rag_points > fit:
        fit, fit_why = rag_points, f"atividade parecida com o perfil do ICP: \"{(pos or {}).get('texto', '')[:70]}…\""
    if red_dominates and not main_hit:
        fit, fit_why = 0.0, f"atividade parecida com perfil fora do ICP: \"{(red or {}).get('texto', '')[:70]}…\""
    fatores["fit_icp"] = {"pontos": round(fit, 1), "max": 40, "motivo": fit_why,
                          "rag": {"backend": backend, "positivo": pos and pos["similaridade"],
                                  "red_flag": red and red["similaridade"]}}
    if matches or main_hit or side_hit:  # nothing to compare (no company, no industry): say nothing
        (good if fit >= 25 else bad).append(fit_why)

    # Porte: from the Receita, or a HubSpot headcount range when no CNPJ was proven.
    porte = (empresa or {}).get("porte") or employees_to_porte(ctx.get("numemployees"))
    porte_pts = 20 * float(icp.get("portes", {}).get(porte, 0.5 if porte is None else 0))
    porte_why = (PORTE_LABEL.get(porte, porte) + ("" if empresa else " (pelo nº de funcionários no HubSpot)")) \
        if porte else "porte desconhecido"
    fatores["porte"] = {"pontos": round(porte_pts, 1), "max": 20, "motivo": porte_why}
    if porte and porte != "MEI":  # MEI is reported once, by its gate
        (good if porte_pts >= 12 else bad).append(porte_why)

    # Age and capital only exist with a Receita record.
    age = age_years((empresa or {}).get("data_abertura"))
    min_age = icp.get("idade_min_anos", 2)
    age_pts = 0 if age is None else (15 if age >= 2 * min_age else 10 if age >= min_age else 4 if age >= 1 else 0)
    age_why = f"empresa com {age:.0f} anos" if age and age >= 1 else ("empresa aberta há menos de 1 ano" if age is not None else "")
    fatores["maturidade"] = {"pontos": age_pts, "max": 15, "motivo": age_why or "idade desconhecida"}
    if age_why:
        (good if age_pts >= 10 else bad).append(age_why)

    capital = float((empresa or {}).get("capital_social") or 0)
    cap_min = float(icp.get("capital_min", 50000))
    cap_pts = 15 if capital >= 10 * cap_min else 10 if capital >= cap_min else 4 if capital >= cap_min / 5 else 0
    cap_why = f"capital social {fmt_money(capital)}" if empresa and capital else ""
    fatores["capital"] = {"pontos": cap_pts, "max": 15, "motivo": cap_why or "capital desconhecido"}
    if cap_why:
        (good if cap_pts >= 10 else bad).append(cap_why)

    # Contact quality.
    contact_pts, contact_why = 0, []
    if not ctx.get("personal") and ctx.get("email_domain"):
        contact_pts += 4
    if empresa:
        contact_pts += 3  # the company behind the contact is proven
    if ctx.get("lead_is_partner"):
        contact_pts += 3
        contact_why.append("o contato é sócio da empresa")
    fatores["contato"] = {"pontos": contact_pts, "max": 10,
                          "motivo": "; ".join(contact_why) or ("e-mail corporativo" if contact_pts else "e-mail pessoal")}
    good[:0] = contact_why  # talking to an owner is the strongest buying signal: say it first

    total = fit + porte_pts + age_pts + cap_pts + contact_pts

    # Gates.
    situacao = (empresa or {}).get("situacao", "")
    if empresa and situacao and situacao != "ATIVA":
        caps.append((5, f"empresa {situacao} na Receita" + (f" desde {empresa['data_situacao']}" if empresa.get("data_situacao") else "")))
    if ctx.get("personal") and not empresa:
        caps.append((15, f"e-mail pessoal ({ctx.get('email_domain') or 'sem domínio'}) e nenhum CNPJ informado: provável pessoa física"))
    if porte == "MEI" and not icp.get("portes", {}).get("MEI"):
        caps.append((25, "é MEI, fora do ICP"))
    if excluded and not main_hit:
        caps.append((25, f"atividade principal excluída do ICP ({excluded[1]})"))
    ufs = icp.get("ufs") or []
    if empresa and ufs and empresa.get("uf") not in ufs:
        caps.append((35, f"UF {empresa.get('uf')} fora da região atendida"))
    if not empresa and not ctx.get("personal"):
        caps.append((hot - 1, "CNPJ não confirmado com segurança: score parcial, sem dados da Receita"))

    for cap, why in caps:
        if total > cap:
            total = cap
        bad.insert(0, why)

    total = round(max(0.0, min(100.0, total)), 1)
    tier = "HOT" if total >= hot else ("WARM" if total >= warm else "COLD")
    if any(cap < warm for cap, _ in caps):
        tier = "COLD"

    return {"score": total, "tier": tier, "fatores": fatores, "positivos": good, "negativos": bad,
            "motivo": reason(total, tier, empresa, ctx, good, bad)}


def reason(total: float, tier: str, empresa: dict | None, ctx: dict, good: list[str], bad: list[str]) -> str:
    """Short pt-BR explanation, facts only, strongest first."""
    head = f"{tier} ({total:.0f}/100)."
    if tier == "COLD" and bad:
        body = " ".join(s[0].upper() + s[1:] + "." for s in bad[:2])
    elif tier == "HOT":
        body = "; ".join(good[:4])
        body = body[0].upper() + body[1:] + "." if body else ""
    else:
        body = ("A favor: " + "; ".join(good[:3]) + ". " if good else "") + \
               ("Contra: " + "; ".join(bad[:2]) + "." if bad else "")
    proof = ""
    found = ctx.get("cnpj") or {}
    if empresa and found.get("cnpj"):
        name = empresa.get("nome_fantasia") or empresa.get("razao_social", "")
        proof = f" CNPJ {fmt(found['cnpj'])} ({name.title()}) pelo {SOURCE_LABEL.get(str(found.get('fonte')), str(found.get('fonte')))}."
        cnae = empresa.get("cnae")
        if cnae:
            proof += f" CNAE {fmt_cnae(cnae)}: {empresa.get('cnae_descricao', '')}."
    return f"{head} {body}{proof}".strip()
