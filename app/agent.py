"""
Lead enrichment agent: Gemini with native function calling over three tools.

  identificar_empresa → cnpj.find(): CNPJ with proof + public Receita record
  comparar_icp        → RAG over the tenant's ICP documents (pgvector or lexical)
  calcular_score      → scoring.score(): the only source of the number and the tier

The model plans the calls and explains the result in pt-BR; every fact and the score come
from the tools, which take no arguments, so the model can't feed them invented values.

Cost guards: pinned model, MAX_ITERATIONS, and a per-tenant daily budget checked before
every call. When the budget is spent, the API fails (e.g. 402 without credits) or the
caller asks for `use_llm=False` (backtest), the same tools run in a fixed order and the
template reason is used: same score, no LLM.

Privacy: the model receives the e-mail domain and public company data, never the contact's
name or full e-mail. The partner check (QSA) runs locally.
"""

import json
import os
import re
import time
from typing import Any

import numpy as np

import cnpj
import scoring

# Pinned on purpose: an alias like "-latest" can be redirected to a pricier or different
# model without notice. A mismatch with response.model_version is logged.
CHAT_MODEL = os.environ.get("GEMINI_CHAT_MODEL", "gemini-2.5-flash-lite")
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIM = 1024
MAX_ITERATIONS = 4
MAX_OUTPUT_TOKENS = 300
# USD per 1M tokens (input, output). Re-check https://ai.google.dev/gemini-api/docs/pricing
PRICES = {"gemini-2.5-flash-lite": (0.10, 0.40), "gemini-3.5-flash-lite": (0.25, 1.50)}
RAG_BACKEND = os.environ.get("RAG_BACKEND", "lexical")  # "pgvector" once ICP embeddings exist
TOP_K = 3

SYSTEM_PROMPT = """\
Você é o Sentinel, um analista de pré-vendas B2B no Brasil. Para cada lead, use as ferramentas:
1. identificar_empresa: descobre o CNPJ pelo domínio do e-mail, com prova, e traz os dados públicos da Receita.
2. comparar_icp: compara a atividade da empresa com o perfil de cliente ideal (ICP) deste cliente.
3. calcular_score: calcula score e tier. Nunca invente o número; ele vem só desta ferramenta.
Se a empresa não foi identificada ou não está ATIVA, pode pular comparar_icp, mas sempre chame calcular_score.
Depois responda em português do Brasil, em no máximo 2 frases curtas, o que o vendedor precisa saber:
por que este lead merece (ou não) atenção agora. Use só fatos das ferramentas. Não repita o score nem o tier,
não cite o CNPJ (ele é anexado depois) e não use markdown."""

TOOL_DESCRIPTIONS = {
    "identificar_empresa": "Acha o CNPJ do lead pelo domínio do e-mail (registro.br, site, e-mail na Receita, "
                           "campo do formulário) e retorna os dados públicos da Receita e a prova.",
    "comparar_icp": "Busca os perfis do ICP do cliente mais parecidos com a atividade da empresa (RAG).",
    "calcular_score": "Calcula score 0-100, tier (HOT/WARM/COLD) e os fatores a favor e contra. Determinístico.",
}


class BudgetExceeded(Exception):
    pass


# Circuit breaker: after a billing or rate-limit error (402, 429, RESOURCE_EXHAUSTED) the
# worker stops calling Gemini for a while instead of paying a failed round-trip per lead.
LLM_PAUSE_SECONDS = 600
_llm_paused_until = 0.0


def _llm_paused() -> bool:
    return time.monotonic() < _llm_paused_until


def _pause_llm_if_exhausted(exc: Exception) -> None:
    global _llm_paused_until
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in (402, 429) or getattr(exc, "status", None) == "RESOURCE_EXHAUSTED":
        _llm_paused_until = time.monotonic() + LLM_PAUSE_SECONDS
        print(f"LLM paused for {LLM_PAUSE_SECONDS}s after HTTP {code}")


class MemoryBudget:
    """In-process budget for scripts (backtest, tests). The worker uses db.DbBudget."""

    def __init__(self, limit_usd: float = 0.05):
        self.limit, self.spent, self.calls = limit_usd, 0.0, 0

    def allows(self) -> bool:
        return self.spent < self.limit

    def record(self, input_tokens: int, output_tokens: int, cost: float) -> None:
        self.spent += cost
        self.calls += 1


def call_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES.get(model, max(PRICES.values()))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def _to_similarity(distance: float) -> float:
    """
    pgvector's `<=>` returns cosine *distance*; the score expects cosine *similarity*.
    Skipping this is silent and catastrophic: every value stays a well-formed float in
    [0, 1] and the ranking simply inverts. scripts/test_rag.py pins baselines to catch it.
    """
    return max(0.0, min(1.0 - distance, 1.0))


def pgvector_search(query: str, tenant_id: int, k: int = TOP_K) -> list[dict]:
    from google import genai
    from google.genai import types

    import db

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    result = client.models.embed_content(
        model=EMBEDDING_MODEL, contents=query,
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=EMBEDDING_DIM),
    )
    vector = np.array(result.embeddings[0].values, dtype=np.float32)
    rows = db.conn().execute(
        "SELECT id, text, category, embedding <=> %s AS distance FROM profiles "
        "WHERE tenant_id = %s AND embedding IS NOT NULL ORDER BY distance LIMIT %s",
        (vector, tenant_id, k),
    ).fetchall()
    categories = {"positive": "positivo", "sector": "positivo"}
    return [{"id": r["id"], "categoria": categories.get(r["category"], r["category"]), "texto": r["text"],
             "similaridade": round(_to_similarity(r["distance"]), 4)} for r in rows]


# ── One run = one lead ────────────────────────────────────────────────────────

class Run:
    """Tool state for one lead. Each tool runs once; later calls return the same answer."""

    def __init__(self, lead: dict, icp: dict, icp_docs: list[dict], tenant_id: int = 1,
                 cache=None, hot_threshold: int | None = None, rag_backend: str = RAG_BACKEND):
        self.lead, self.icp, self.docs, self.tenant_id = lead, icp, icp_docs, tenant_id
        self.cache = cache or cnpj.NoCache()
        self.hot_threshold = hot_threshold
        self.backend = rag_backend
        self.found: dict | None = None
        self.partner: bool | None = None
        self.matches: list[dict] | None = None
        self.result: dict | None = None
        self.calls: list[str] = []

    @property
    def empresa(self) -> dict | None:
        return (self.found or {}).get("empresa")

    def identificar_empresa(self) -> dict:
        self.calls.append("identificar_empresa")
        if self.found is None:
            self.found = cnpj.find(self.lead.get("contact_email", ""), self.lead.get("cnpj"), cache=self.cache)
            if self.empresa and self.lead.get("contact_name"):
                self.partner = cnpj.lead_is_partner(self.found["cnpj"], self.lead["contact_name"])
        e = self.empresa or {}
        # Only labels and public registry fields reach the model: no URLs or page snippets
        # (attacker-controlled text) and, for an MEI, not the razão social (the owner's name).
        fields = ["nome_fantasia", "situacao", "porte", "cnae", "cnae_descricao", "data_abertura",
                  "capital_social", "uf", "municipio"] + ([] if e.get("mei") else ["razao_social"])
        return {
            "dominio": self.found["dominio"],
            "email_pessoal": cnpj.is_personal(self.found["dominio"]) if self.found["dominio"] else True,
            "empresa_identificada": bool(self.empresa),
            "confianca": self.found["confianca"],
            "fontes_da_prova": sorted({ev["fonte"] for ev in self.found.get("evidencias") or []}),
            "empresa": {k: e.get(k) for k in fields} if e else None,
            "contato_e_socio": self.partner,
        }

    def comparar_icp(self) -> dict:
        self.calls.append("comparar_icp")
        query = scoring.lead_query(self.empresa, self.lead.get("industry") or "")
        if self.matches is None:
            if not query:
                self.matches = []
            elif self.backend == "pgvector":
                self.matches = pgvector_search(query, self.tenant_id)
            else:
                self.matches = scoring.lexical_search(query, self.docs)
        return {"consulta": query, "icp": self.icp.get("nome", ""),
                "resultados": [{**m, "texto": m["texto"][:160]} for m in self.matches]}

    def calcular_score(self) -> dict:
        self.calls.append("calcular_score")
        if self.found is None:
            self.identificar_empresa()
        if self.matches is None:
            self.comparar_icp()
        if self.result is None:
            ctx = {
                "email_domain": self.found["dominio"],
                "personal": not self.found["dominio"] or cnpj.is_personal(self.found["dominio"]),
                "cnpj": self.found,
                "lead_is_partner": self.partner,
                "numemployees": self.lead.get("numemployees"),
                "industry": self.lead.get("industry"),
            }
            self.result = scoring.score(self.empresa, ctx, self.icp, self.matches or [],
                                        backend=self.backend, hot_threshold=self.hot_threshold)
        r = self.result
        return {"score": r["score"], "tier": r["tier"], "a_favor": r["positivos"], "contra": r["negativos"]}

    def output(self, llm_text: str | None = None) -> dict[str, Any]:
        if self.result is None:
            self.calcular_score()
        r, found, top = self.result, self.found, (self.matches or [None])[0]
        motivo = r["motivo"]
        if llm_text:
            sources = scoring.proof_sources(found) if found.get("cnpj") else []
            proof = f" CNPJ {cnpj.fmt(found['cnpj'])} confirmado {scoring._join(sources)}." if sources else ""
            motivo = f"{scoring.headline(r['tier'], r['score'])} {llm_text.strip()}{proof}"
        return {
            "score": r["score"],
            "tier": r["tier"],
            "summary": motivo[:1000],
            "fatores": r["fatores"],
            "cnpj": found.get("cnpj"),
            "cnpj_fonte": found.get("fonte"),
            "cnpj_prova": cnpj.proof_text(found),
            "cnpj_evidencias": found.get("evidencias") or None,
            "cnpj_confianca": found.get("confianca"),
            "empresa": found.get("empresa"),
            "email_domain": found.get("dominio"),
            "rag_similarity": top["similaridade"] if top else None,
            "rag_context_snippet": top["texto"][:200] if top else None,
            "llm_used": bool(llm_text),
            "tools_called": self.calls,
        }


def _clean_llm_text(text: str) -> str | None:
    text = re.sub(r"[*_`#]", "", text or "").strip()
    text = re.sub(r"^(HOT|WARM|COLD|lead (quente|morno|frio))\s*(\(\d+(/100)?\))?[.:\s-]*", "", text, flags=re.I)
    return text[:500] if len(text) >= 20 else None


def run_agent(run: Run, budget, client=None) -> str | None:
    """The tool-calling loop. Returns the model's explanation, or None if it gave none."""
    from google.genai import types

    if client is None:
        from google import genai
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    tools = {"identificar_empresa": run.identificar_empresa, "comparar_icp": run.comparar_icp,
             "calcular_score": run.calcular_score}
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=name, description=desc) for name, desc in TOOL_DESCRIPTIONS.items()
        ])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    domain = cnpj.email_domain(run.lead.get("contact_email", "")) or "(sem e-mail)"
    prompt = f"Novo lead. Domínio do e-mail: {domain}. CNPJ informado: {'sim' if run.lead.get('cnpj') else 'não'}."
    contents: list = [types.Content(role="user", parts=[types.Part.from_text(text=prompt)])]

    for _ in range(MAX_ITERATIONS):
        if not budget.allows():
            raise BudgetExceeded("daily LLM budget reached")
        response = client.models.generate_content(model=CHAT_MODEL, contents=contents, config=config)
        usage = response.usage_metadata
        tokens_in = getattr(usage, "prompt_token_count", 0) or 0
        tokens_out = getattr(usage, "candidates_token_count", 0) or 0
        budget.record(tokens_in, tokens_out, call_cost(CHAT_MODEL, tokens_in, tokens_out))
        served = getattr(response, "model_version", None)
        if served and not str(served).startswith(CHAT_MODEL):
            print(f"WARN: asked for {CHAT_MODEL}, served by {served}")

        calls = response.function_calls or []
        if not calls:
            return _clean_llm_text(response.text or "")
        contents.append(response.candidates[0].content)
        parts = []
        for call in calls:
            fn = tools.get(call.name)
            result = fn() if fn else {"erro": f"ferramenta desconhecida: {call.name}"}
            parts.append(types.Part.from_function_response(name=call.name, response={"resultado": result}))
        contents.append(types.Content(role="user", parts=parts))
    return None  # iteration cap hit: the deterministic reason is used


def enrich_lead(lead: dict, icp: dict | None = None, icp_docs: list[dict] | None = None,
                tenant_id: int = 1, cache=None, budget=None, use_llm: bool = True,
                hot_threshold: int | None = None, client=None, rag_backend: str = RAG_BACKEND) -> dict:
    """
    lead: contact_email (required), optional cnpj, contact_name, numemployees, industry.
    Returns score, tier, summary (pt-BR reason), CNPJ and proof, Receita data, factors.
    """
    icp = icp or scoring.DEFAULT_ICP
    run = Run(lead, icp, icp_docs if icp_docs is not None else icp.get("perfis", []), tenant_id,
              cache, hot_threshold, rag_backend)
    text = None
    if use_llm and os.environ.get("GEMINI_API_KEY") and not _llm_paused():
        try:
            text = run_agent(run, budget or MemoryBudget(), client)
        except BudgetExceeded:
            print(f"LLM budget reached for tenant {tenant_id}: deterministic reason")
        except Exception as exc:  # 402 without credits, 429, 5xx, network: the score must still come out
            print(f"WARN: agent failed ({type(exc).__name__}: {str(exc)[:160]}); deterministic reason")
            _pause_llm_if_exhausted(exc)
    if run.result is None:  # deterministic path: same tools, fixed order
        run.identificar_empresa()
        run.comparar_icp()
        run.calcular_score()
    return run.output(text)


if __name__ == "__main__":
    import sys
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = enrich_lead({"contact_email": args[0], "cnpj": args[1] if len(args) > 1 else None},
                      use_llm="--llm" in sys.argv)
    print(json.dumps({k: v for k, v in out.items() if k != "empresa"}, ensure_ascii=False, indent=2))
