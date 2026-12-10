"""The tool-calling loop against a scripted stand-in for the Gemini client."""

import types

import pytest
from google.genai import types as gt

import agent
import cnpj
import scoring

LEAD = {"contact_email": "compras@plastisul-teste.com.br", "contact_name": "Fulana de Tal"}


class FakeModels:
    def __init__(self, script, raise_with=None):
        self.script, self.raise_with, self.requests = list(script), raise_with, []

    def generate_content(self, model, contents, config):
        self.requests.append({"model": model, "contents": list(contents)})
        if self.raise_with:
            raise self.raise_with
        step = self.script.pop(0) if self.script else ["identificar_empresa"]
        usage = types.SimpleNamespace(prompt_token_count=900, candidates_token_count=60)
        if isinstance(step, list):
            calls = [gt.FunctionCall(name=name, args={}) for name in step]
            content = gt.Content(role="model", parts=[gt.Part(function_call=c) for c in calls])
            return types.SimpleNamespace(function_calls=calls, text=None, usage_metadata=usage,
                                         candidates=[types.SimpleNamespace(content=content)], model_version=model)
        return types.SimpleNamespace(function_calls=None, text=step, usage_metadata=usage, candidates=[],
                                     model_version=model)


def client(script, raise_with=None):
    return types.SimpleNamespace(models=FakeModels(script, raise_with))


@pytest.fixture(autouse=True)
def offline(monkeypatch, file_cache):
    monkeypatch.setattr(agent, "_llm_paused_until", 0.0)
    monkeypatch.setattr(cnpj, "OFFLINE", True)
    monkeypatch.setattr(cnpj, "lead_is_partner", lambda c, name: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    return file_cache


def baseline(file_cache):
    return agent.enrich_lead(LEAD, cache=file_cache, use_llm=False)


def test_agent_plans_tools_and_explains_but_never_sets_the_score(file_cache):
    c = client([["identificar_empresa"], ["comparar_icp", "calcular_score"],
                "HOT (99/100). Indústria de plástico ativa há 16 anos, dentro do ICP; vale ligar hoje."])
    budget = agent.MemoryBudget(1.0)
    out = agent.enrich_lead(LEAD, cache=file_cache, budget=budget, client=c)
    base = baseline(file_cache)
    assert out["llm_used"] and out["score"] == base["score"] and out["tier"] == base["tier"] == "HOT"
    assert out["tools_called"] == ["identificar_empresa", "comparar_icp", "calcular_score"]
    # the model's own "99/100" is stripped; tier, score and proof come from the tools
    assert out["summary"].startswith(f"Lead quente ({base['score']:.0f}/100). Indústria de plástico")
    assert "registro.br" in out["summary"]
    assert budget.calls == 3 and budget.spent == pytest.approx(3 * agent.call_cost(agent.CHAT_MODEL, 900, 60))
    assert c.models.requests[0]["model"] == "gemini-2.5-flash-lite"


def test_iteration_cap_falls_back_to_the_template(file_cache):
    c = client([["identificar_empresa"]] * 10)
    out = agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(1.0), client=c)
    assert len(c.models.requests) == agent.MAX_ITERATIONS
    assert not out["llm_used"] and out["summary"] == baseline(file_cache)["summary"]


def test_spent_budget_means_zero_calls(file_cache):
    c = client(["unused"])
    out = agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(0.0), client=c)
    assert c.models.requests == [] and not out["llm_used"] and out["tier"] == "HOT"


def test_api_error_still_scores_and_pauses_the_llm(file_cache, monkeypatch):
    monkeypatch.setattr(agent, "_llm_paused_until", 0.0)
    class ClientError(Exception):
        code, status = 402, "RESOURCE_EXHAUSTED"

    c = client([], raise_with=ClientError("prepayment credits are depleted"))
    out = agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(1.0), client=c)
    assert not out["llm_used"] and out["score"] == baseline(file_cache)["score"]
    agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(1.0), client=c)
    assert len(c.models.requests) == 1  # second lead didn't call Gemini at all
    monkeypatch.setattr(agent, "_llm_paused_until", 0.0)
    other = client([], raise_with=RuntimeError("timeout talking to 10.0.0.429:443"))
    agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(1.0), client=other)
    assert agent._llm_paused_until == 0.0  # digits in a message don't trip the breaker


def test_unknown_tool_is_refused(file_cache):
    c = client([["definir_score"], ["calcular_score"], "Empresa no perfil, pode priorizar o contato."])
    out = agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(1.0), client=c)
    reply = c.models.requests[1]["contents"][-1].parts[0].function_response.response
    assert "desconhecida" in reply["resultado"]["erro"]
    assert out["score"] == baseline(file_cache)["score"]


def test_model_never_sees_contact_name_or_full_email(file_cache):
    c = client([["identificar_empresa", "comparar_icp", "calcular_score"], "Lead dentro do perfil do ICP."])
    agent.enrich_lead(LEAD, cache=file_cache, budget=agent.MemoryBudget(1.0), client=c)
    sent = str([r["contents"] for r in c.models.requests])
    assert "plastisul-teste.com.br" in sent
    assert "compras@" not in sent and "Fulana" not in sent


def test_icp_comes_from_the_tenant(file_cache):
    icp = {**scoring.DEFAULT_ICP, "cnae_alvo": {}, "perfis": [
        {"id": "p", "categoria": "positivo", "texto": "escritórios de advocacia"},
        {"id": "r", "categoria": "red_flag", "texto": "fabricação de artefatos de material plástico"}]}
    out = agent.enrich_lead(LEAD, icp=icp, cache=file_cache, use_llm=False)
    assert out["tier"] != "HOT" and out["fatores"]["fit_icp"]["pontos"] == 0
