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
    m = r["motivo"]
    assert m.startswith("Lead quente (") and m.endswith("Ligue hoje.")
    assert "Plastisul é uma empresa de porte Demais (nem ME, nem EPP), ativa há" in m
    assert "capital social de R$ 5,0 mi" in m and "(CNAE 2229-3/99)" in m and "perfil de cliente ideal" in m
    assert "CNPJ 23.456.789/0001-" in m and "registro.br" in m and "sócio da empresa" in m


def test_gates_force_cold():
    assert run("baixada-teste.com.br")["score"] <= 5
    assert "baixada na Receita desde 10/01/2023" in run("baixada-teste.com.br")["motivo"]
    mei = run("mei-teste.com.br")
    assert mei["tier"] == "COLD" and "MEI" in mei["motivo"]
    food = run("lanches-teste.com.br")
    assert food["tier"] == "COLD" and food["score"] <= 25
    personal = run(None, personal=True)
    assert personal["tier"] == "COLD" and "provedor gratuito" in personal["motivo"]


def test_unproven_cnpj_can_never_be_hot():
    r = run(None, numemployees=250, industry="industrial machinery")
    assert r["tier"] != "HOT" and r["score"] < 70
    assert "Não confirmamos o CNPJ de acme.com.br" in r["motivo"] and r["motivo"].endswith("confirmar a empresa.")


def test_lexical_rag_finds_the_right_profile():
    top = scoring.lexical_search("Fabricação de esquadrias de metal", ICP["perfis"])[0]
    assert top["id"] == "pos-2"
    assert scoring.lexical_search("Restaurantes e similares", ICP["perfis"])[0]["categoria"] == "red_flag"


def test_formatting():
    assert scoring.fmt_cnae("6201501") == "6201-5/01"
    assert scoring.fmt_money(2_962_600_000) == "R$ 3,0 bi" and scoring.fmt_money(2_500_000) == "R$ 2,5 mi" and scoring.fmt_money(150_000) == "R$ 150 mil"
    assert scoring.employees_to_porte(250) == "DEMAIS" and scoring.employees_to_porte(None) is None


def test_company_name_is_readable():
    assert scoring.company_name({"razao_social": "AGENDOR SERVICOS DE INTERNET LTDA"}) == "Agendor Servicos de Internet Ltda"
    assert scoring.company_name({"razao_social": "X LTDA", "nome_fantasia": "********"}) == "X Ltda"
    assert scoring.company_name({"nome_fantasia": "TOTVS S.A."}) == "Totvs S.A."
    assert scoring.company_name({"razao_social": "SLIM 3D TECNOLOGIA"}) == "Slim 3D Tecnologia"


def test_closed_cnpj_on_a_live_domain_asks_to_confirm():
    empresa = COMPANIES["baixada-teste.com.br"]
    found = {"cnpj": empresa["cnpj"], "fonte": "site_home", "evidencias": [{"fonte": "site", "pagina": "home"}]}
    r = scoring.score(empresa, {"email_domain": "baixada-teste.com.br", "personal": False, "cnpj": found}, ICP, [])
    assert r["tier"] == "COLD" and r["score"] <= 30
    assert "domínio segue ativo" in r["motivo"] and r["motivo"].endswith("Confirme o CNPJ antes de descartar.")


def test_excluded_activity_is_explained_even_without_icp_documents():
    empresa = COMPANIES["lanches-teste.com.br"]
    found = {"cnpj": empresa["cnpj"], "fonte": "registro_br"}
    r = scoring.score(empresa, {"email_domain": "lanches-teste.com.br", "personal": False, "cnpj": found}, ICP, [])
    assert r["tier"] == "COLD" and "está fora do seu perfil (alimentação" in r["motivo"]


def test_inapta_is_not_told_to_discard():
    empresa = {**COMPANIES["metalfix-teste.com.br"], "situacao": "INAPTA", "data_situacao": "2024-02-01"}
    r = scoring.score(empresa, {"email_domain": "x.com.br", "personal": False,
                                "cnpj": {"cnpj": empresa["cnpj"], "fonte": "campo_formulario"}}, ICP, [])
    assert "precisa regularizar" in r["motivo"] and not r["motivo"].endswith("Descarte.")
