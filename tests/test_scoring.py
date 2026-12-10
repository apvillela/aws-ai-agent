import scoring
from conftest import COMPANIES

ICP = scoring.DEFAULT_ICP


def run(domain_or_none, personal=False, **ctx):
    empresa = COMPANIES.get(domain_or_none) if domain_or_none else None
    found = {"cnpj": empresa["cnpj"], "fonte": "registro_br"} if empresa else None
    query = scoring.lead_query(empresa, ctx.get("industry", ""))
    matches = scoring.lexical_search(query, ICP["perfis"]) if query else []
    return scoring.score(empresa, {"email_domain": "gmail.com" if personal else (domain_or_none or "acme.com.br"),
                                   "personal": personal, "cnpj": found, **ctx}, ICP, matches)


def test_fit_company_is_hot_with_reason_and_proof():
    r = run("plastisul-teste.com.br", lead_is_partner=True)
    assert r["tier"] == "HOT" and r["score"] >= 70
    assert r["motivo"].startswith("HOT (") and "CNPJ 23.456.789/0001" in r["motivo"]
    assert "registro.br" in r["motivo"] and "sócio" in r["motivo"]


def test_gates_force_cold():
    assert run("baixada-teste.com.br")["score"] <= 5
    assert "BAIXADA" in run("baixada-teste.com.br")["motivo"]
    mei = run("mei-teste.com.br")
    assert mei["tier"] == "COLD" and "MEI" in mei["motivo"]
    food = run("lanches-teste.com.br")
    assert food["tier"] == "COLD" and food["score"] <= 25
    personal = run(None, personal=True)
    assert personal["tier"] == "COLD" and "e-mail pessoal" in personal["motivo"].lower()


def test_unproven_cnpj_can_never_be_hot():
    r = run(None, numemployees=250, industry="industrial machinery")
    assert r["tier"] != "HOT" and r["score"] < 70
    assert "CNPJ não confirmado" in r["motivo"]


def test_lexical_rag_finds_the_right_profile():
    top = scoring.lexical_search("Fabricação de esquadrias de metal", ICP["perfis"])[0]
    assert top["id"] == "pos-2"
    assert scoring.lexical_search("Restaurantes e similares", ICP["perfis"])[0]["categoria"] == "red_flag"


def test_formatting():
    assert scoring.fmt_cnae("6201501") == "6201-5/01"
    assert scoring.fmt_money(2_962_600_000) == "R$ 3,0 bi" and scoring.fmt_money(2_500_000) == "R$ 2,5 mi" and scoring.fmt_money(150_000) == "R$ 150 mil"
    assert scoring.employees_to_porte(250) == "DEMAIS" and scoring.employees_to_porte(None) is None
