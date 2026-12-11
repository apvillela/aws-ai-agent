import json
import types

import pytest

import cnpj

ACME = "33000167000101"        # valid check digits (Petrobras, used only as a well-formed number)
AGENCY = "11222333000181"      # the classic valid example CNPJ
PAGSEGURO = "08561701000101"   # in cnpj_blocklist.json


class FakeResp:
    def __init__(self, status=200, body=None, html=None, url=""):
        self.status_code, self._body, self.url, self.encoding = status, body, url, "utf-8"
        self.text = html if html is not None else json.dumps(body or {})
        self.headers = {"content-type": "text/html" if html is not None else "application/json"}

    def iter_content(self, size):
        data = self.text.encode()
        return (data[i:i + size] for i in range(0, len(data), size))

    def json(self):
        return self._body

    def close(self):
        pass


def brasilapi(number, razao, fantasia="", cnae=2539001, email=None, socios=()):
    return {"cnpj": number, "razao_social": razao, "nome_fantasia": fantasia, "descricao_situacao_cadastral": "ATIVA",
            "data_inicio_atividade": "2012-01-01", "codigo_porte": 3, "porte": "EMPRESA DE PEQUENO PORTE",
            "capital_social": 250000, "cnae_fiscal": cnae, "cnae_fiscal_descricao": "x", "cnaes_secundarios": [],
            "natureza_juridica": "Sociedade Empresária Limitada", "uf": "SP", "municipio": "SAO PAULO",
            "identificador_matriz_filial": 1, "email": email, "opcao_pelo_mei": False,
            "qsa": [{"nome_socio": s} for s in socios]}


@pytest.fixture
def web(monkeypatch):
    """Route cnpj._get to canned responses: {url_prefix: FakeResp}."""
    routes: dict[str, FakeResp] = {}
    calls: list[str] = []

    def fake_get(url, **kwargs):
        calls.append(url)
        for prefix, resp in routes.items():
            if url.startswith(prefix):
                resp.url = resp.url or url
                return resp
        return FakeResp(404, {})

    monkeypatch.setattr(cnpj, "OFFLINE", False)
    monkeypatch.setattr(cnpj, "_get", fake_get)
    monkeypatch.setattr(cnpj, "_public_host", lambda url: "internal" not in url)
    return types.SimpleNamespace(routes=routes, calls=calls)


def test_check_digits_and_format():
    assert cnpj.valid(ACME) and cnpj.valid("33.000.167/0001-01")
    assert not cnpj.valid("33000167000102") and not cnpj.valid("11111111111111") and not cnpj.valid("123")
    assert cnpj.fmt(ACME) == "33.000.167/0001-01"


def test_domains():
    assert cnpj.registrable_domain("https://www.acme.com.br/contato") == "acme.com.br"
    assert cnpj.registrable_domain("mail.acme.com") == "acme.com"
    assert cnpj.registrable_domain("loja.forja.ind.br") == "forja.ind.br"
    assert cnpj.email_domain("Ana@Sub.Acme.com.br") == "acme.com.br"
    assert cnpj.is_personal("gmail.com") and not cnpj.is_personal("acme.com.br")


def test_extract_flags_third_party_by_what_comes_before():
    text = (f"© 2025 ACME LTDA - CNPJ {cnpj.fmt(ACME)} | Desenvolvido por Agência X - "
            f"CNPJ: {cnpj.fmt(AGENCY)} | protocolo 12345678901234")
    found = {c: third for c, _snippet, third in cnpj.extract_cnpjs(text)}
    assert found == {ACME: False, AGENCY: True}  # the 14-digit protocol fails the check digits


def test_name_matching():
    assert cnpj.name_matches("rdstation.com", "RD GESTAO E SISTEMAS S.A.", "RD STATION")
    assert not cnpj.name_matches("rdstation.com", "RD GESTAO E SISTEMAS S.A.")  # 2-letter prefix alone is too weak
    assert cnpj.name_matches("contaazul.com", "CONTAAZUL INSTITUICAO DE PAGAMENTO LTDA")
    assert cnpj.name_matches("agendor.com.br", "AGENDOR SERVICOS DE INTERNET LTDA")
    assert not cnpj.name_matches("agendor.com.br", "PAGSEGURO INTERNET INSTITUICAO DE PAGAMENTO S.A.")


def test_footer_with_matching_name_is_high_confidence(web):
    web.routes["https://acme.com.br/robots.txt"] = FakeResp(404, {})
    web.routes["https://acme.com.br/"] = FakeResp(html=f"<footer>ACME Indústria - CNPJ {cnpj.fmt(ACME)}</footer>")
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{ACME}"] = FakeResp(body=brasilapi(ACME, "ACME INDUSTRIA LTDA"))
    r = cnpj.find("compras@acme.com.br")
    assert r["cnpj"] == ACME and r["confianca"] == "alta" and r["fonte"] == "site_home"
    assert r["evidencias"][0]["url"] == "https://acme.com.br/" and "CNPJ" in r["evidencias"][0]["trecho"]
    assert "rodapé do site" in cnpj.proof_text(r)


def test_agency_cnpj_is_not_taken_for_the_lead(web):
    web.routes["https://acme.com.br/"] = FakeResp(html=f"<p>Desenvolvido por Agência X CNPJ {cnpj.fmt(AGENCY)}</p>")
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{AGENCY}"] = FakeResp(
        body=brasilapi(AGENCY, "AGENCIA X PUBLICIDADE LTDA", cnae=7311400))
    r = cnpj.find("compras@acme.com.br")
    assert r["cnpj"] is None
    assert r["candidatos"][0]["confianca"] == "baixa"


def test_known_gateway_is_rejected_even_in_a_clean_footer(web):
    web.routes["https://acme.com.br/"] = FakeResp(html=f"<footer>CNPJ {cnpj.fmt(PAGSEGURO)}</footer>")
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{PAGSEGURO}"] = FakeResp(
        body=brasilapi(PAGSEGURO, "PAGSEGURO INTERNET INSTITUICAO DE PAGAMENTO S.A.", cnae=6619399))
    r = cnpj.find("vendas@acme.com.br")
    assert r["cnpj"] is None and "terceiro conhecido" in r["candidatos"][0]["motivo"]


def test_personal_email_and_bad_declared_cnpj(web):
    assert cnpj.find("joao@gmail.com")["observacao"] == "e-mail pessoal e nenhum CNPJ válido informado"
    assert "inválidos" in cnpj.find("joao@gmail.com", declared_cnpj="33000167000102")["observacao"]
    assert web.calls == []  # nothing to look up


def test_uncorroborated_candidate_is_upgraded_by_receita_email(web):
    # Footer CNPJ whose name doesn't match the domain: medium until the Receita e-mail confirms it.
    web.routes["https://brandx.com.br/"] = FakeResp(html=f"<footer>CNPJ {cnpj.fmt(ACME)}</footer>")
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{ACME}"] = FakeResp(body=brasilapi(ACME, "HOLDING QWERTY LTDA"))
    web.routes[f"https://open.cnpja.com/office/{ACME}"] = FakeResp(
        body={"emails": [{"address": "fiscal@brandx.com.br", "domain": "brandx.com.br"}]})
    r = cnpj.find("ana@brandx.com.br")
    assert r["cnpj"] == ACME and r["fonte"] == "email_receita"


def test_registro_br_plus_site_agreeing_is_enough(web):
    web.routes["https://rdap.registro.br/domain/brandy.com.br"] = FakeResp(
        body={"entities": [{"roles": ["registrant"], "publicIds": [{"type": "cnpj", "identifier": cnpj.fmt(ACME)}]}]})
    web.routes["https://brandy.com.br/"] = FakeResp(html=f"<footer>CNPJ {cnpj.fmt(ACME)}</footer>")
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{ACME}"] = FakeResp(body=brasilapi(ACME, "HOLDING QWERTY LTDA"))
    r = cnpj.find("ana@brandy.com.br")
    assert r["cnpj"] == ACME and r["confianca"] == "alta"
    assert {e["fonte"] for e in r["evidencias"]} == {"registro_br", "site"}


def test_partner_check_never_caches_partner_names(web, tmp_path):
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{ACME}"] = FakeResp(
        body=brasilapi(ACME, "ACME INDUSTRIA LTDA", socios=["MARIA DA SILVA SOUZA"]))
    cache = cnpj.FileCache(str(tmp_path / "c.json"))
    cnpj.receita(ACME, cache)
    assert cnpj.lead_is_partner(ACME, "Maria Souza") is True
    assert cnpj.lead_is_partner(ACME, "João Souza") is False
    assert "MARIA" not in open(tmp_path / "c.json").read()


def test_offline_mode_uses_only_cache(file_cache, monkeypatch):
    monkeypatch.setattr(cnpj, "OFFLINE", True)
    r = cnpj.find("contato@metalfix-teste.com.br", cache=file_cache)
    assert r["confianca"] == "alta" and r["empresa"]["nome_fantasia"] == "METALFIX"
    assert cnpj.find("contato@nao-esta-no-cache.com.br", cache=file_cache)["cnpj"] is None


def test_ssrf_private_targets_and_redirects_are_not_fetched(web, monkeypatch):
    web.routes["https://acme.com.br/"] = FakeResp(302, {})
    web.routes["https://acme.com.br/"].headers["location"] = "http://internal.local/admin"
    assert cnpj._fetch_page("https://acme.com.br/") is None
    assert not any("internal" in c for c in web.calls)
    monkeypatch.undo()  # real resolver: loopback and link-local are refused
    assert not cnpj._public_host("http://127.0.0.1/") and not cnpj._public_host("http://169.254.169.254/")
    assert not cnpj._public_host("file:///etc/passwd")


def test_rdap_answer_without_ids_is_not_cached_as_negative(web, tmp_path):
    cache = cnpj.FileCache(str(tmp_path / "c.json"))
    web.routes["https://rdap.registro.br/domain/acme.com.br"] = FakeResp(body={"entities": [{"roles": ["registrant"]}]})
    assert cnpj.rdap_registrant("acme.com.br", cache) is None and cache.get("rdap", "acme.com.br") is None
    web.routes["https://rdap.registro.br/domain/acme.com.br"] = FakeResp(
        body={"entities": [{"roles": ["registrant"], "publicIds": [{"type": "cpf", "identifier": "***"}]}]})
    assert cnpj.rdap_registrant("acme.com.br", cache) is None and cache.get("rdap", "acme.com.br") == ""


def test_dns_is_pinned_to_the_checked_addresses(monkeypatch):
    calls = iter([[(2, 1, 6, "", ("93.184.216.34", 443))], [(2, 1, 6, "", ("127.0.0.1", 443))]])
    monkeypatch.setattr(cnpj, "_original_getaddrinfo", lambda *a, **k: next(calls))
    assert cnpj._public_host("https://rebind.example/")
    # requests resolves again inside the connection: it must get the pinned public address
    assert cnpj.socket.getaddrinfo("rebind.example", 443)[0][4][0] == "93.184.216.34"
    cnpj._pins.hosts.clear()
    assert not cnpj._is_public("64:ff9b::7f00:1")  # NAT64 wrapping 127.0.0.1


def test_slow_body_hits_the_deadline(monkeypatch):
    clock = iter(range(0, 100, 10))
    monkeypatch.setattr(cnpj.time, "monotonic", lambda: next(clock))
    r = FakeResp(html="x" * 100_000)
    assert cnpj._read(r, cnpj.MAX_PAGE_BYTES) is None


def test_typed_cnpj_needs_an_independent_source(web):
    # A consultant at silvaconsultoria.com.br types a client's CNPJ whose name contains "silva".
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{ACME}"] = FakeResp(body=brasilapi(ACME, "SILVA TRANSPORTES LTDA"))
    r = cnpj.find("ana@silvaconsultoria.com.br", declared_cnpj=ACME, check_receita_email=False)
    assert r["cnpj"] is None and r["confianca"] == "media"


def test_two_unrelated_strong_companies_is_ambiguous_but_a_group_is_not(web):
    web.routes["https://rdap.registro.br/domain/duoalfa.com.br"] = FakeResp(
        body={"entities": [{"roles": ["registrant"], "publicIds": [{"type": "cnpj", "identifier": cnpj.fmt(ACME)}]}]})
    web.routes["https://duoalfa.com.br/"] = FakeResp(html=f"<footer>CNPJ {cnpj.fmt(AGENCY)}</footer>")
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{ACME}"] = FakeResp(body=brasilapi(ACME, "DUO SERVICOS LTDA"))
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{AGENCY}"] = FakeResp(body=brasilapi(AGENCY, "ALFA BETA LTDA"))
    r = cnpj.find("x@duoalfa.com.br")
    assert r["cnpj"] is None and r["observacao"].startswith("ambíguo")
    # Same brand on both (a group's two companies): the stronger-ranked one is taken.
    web.routes[f"https://brasilapi.com.br/api/cnpj/v1/{AGENCY}"] = FakeResp(body=brasilapi(AGENCY, "DUO ALFA HOLDING S.A."))
    assert cnpj.find("y@duoalfa.com.br")["cnpj"] == ACME


def test_mei_cpf_is_stripped_from_the_name():
    record, _ = cnpj._from_brasilapi({**brasilapi(ACME, "MARIA SOUZA 12345678901"), "opcao_pelo_mei": True})
    assert record["razao_social"] == "MARIA SOUZA" and record["porte"] == "MEI"
