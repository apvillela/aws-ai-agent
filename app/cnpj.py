"""
Finds a lead's CNPJ from its e-mail domain, with proof, and reads the public Receita record.

Candidates come from three public places plus the lead itself:
  registro.br RDAP (registrant of a .br domain) · the company's own site (footer, privacy
  policy, terms, contact, about, JSON-LD) · an optional CNPJ the lead typed in a form.
Each candidate is checked against the Receita record (check digits, name vs domain, the
e-mail domain the company declared to the Receita, third-party context, CNAE) and only a
candidate with HIGH confidence is returned as the answer. Every piece of evidence keeps
the URL and the text snippet where it was found.

LGPD: the partner list (QSA) is read only to answer "is this lead a partner?" and is never
cached; Receita e-mail addresses are reduced to their domains before caching.
"""

import ipaddress
import json
import os
import re
import socket
import threading
import time
import unicodedata
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from html import unescape
from html.parser import HTMLParser
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests

UA = "Mozilla/5.0 (compatible; SentinelCNPJ/0.1)"
TIMEOUT = 10
MAX_PAGE_BYTES = 1_500_000
MAX_EXTRA_PAGES = 4
CACHE_TTL_DAYS = 30

# Seconds between requests to the same host. CNPJá open and ReceitaWS publish tight free
# limits (ReceitaWS answers X-RateLimit-Limit: 3 per minute).
MIN_INTERVAL = {"brasilapi.com.br": 0.6, "open.cnpja.com": 13.0, "receitaws.com.br": 21.0,
                "rdap.registro.br": 2.0}

PERSONAL_DOMAINS = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.com.br", "outlook.com", "outlook.com.br",
    "live.com", "msn.com", "yahoo.com", "yahoo.com.br", "ymail.com", "icloud.com", "me.com",
    "mac.com", "bol.com.br", "uol.com.br", "terra.com.br", "ig.com.br", "globo.com", "globomail.com",
    "r7.com", "zipmail.com.br", "protonmail.com", "proton.me", "aol.com", "gmx.com", "zoho.com",
    "yandex.com", "tutanota.com", "pm.me", "oi.com.br", "superig.com.br", "click21.com.br",
}

# Second-level suffixes under .br (and a few generic ones) that are not a brand.
BR_SECOND_LEVEL = {
    "com", "net", "org", "ind", "eng", "adv", "tec", "srv", "emp", "art", "eco", "log", "agr",
    "far", "imb", "inf", "med", "odo", "psi", "rec", "tur", "tv", "app", "dev", "edu", "gov",
    "blog", "coop", "seg", "esp", "etc", "fot", "jor", "lel", "mus", "not", "ntr", "ppg",
    "pro", "qsl", "radio", "sport", "taxi", "trd", "vet", "wiki", "bio", "cnt", "ong",
}

# Principal CNAE prefixes that usually mean "the company that built or charges for the
# site", not the site owner. Not a veto: such a candidate just needs corroboration.
THIRD_PARTY_CNAE = (
    "6201", "6202", "6203", "6204", "6209", "6311", "6319",     # software house, hosting, portals
    "7311", "7312", "7319",                                     # advertising agencies
    "6613", "6619", "6499", "6463", "8291",                     # card admin, payments, collection
)

# Root (8 digits) → who. Each one checked against the Receita (BrasilAPI) on 2026-12-10.
KNOWN_THIRD_PARTY_ROOTS: dict[str, str] = {}  # loaded from cnpj_blocklist.json next to this file

THIRD_PARTY_CONTEXT = re.compile(
    r"desenvolvid[oa]s? (?:por|pela|pelo)|criad[oa] (?:por|pela)|feito (?:por|pela)|site (?:por|by)|"
    r"powered by|ag[eê]ncia|intermedia[çc][aã]o|intermediad|processad[oa]s? (?:por|pela)|"
    r"pagamentos? (?:por|via|seguro|processad)|gateway|pagseguro|pag ?bank|mercado ?pago|"
    r"pagar\.me|hotmart|eduzz|kiwify|vindi|iugu|stone|cielo|getnet|paypal|nuvemshop|"
    r"tray|loja integrada|vtex|wix|shopify|ebanx|asaas|monetizze|braip|yampi",
    re.I,
)

CNPJ_FORMATTED = re.compile(r"(?<![\d./-])(\d{2})\s?\.\s?(\d{3})\s?\.\s?(\d{3})\s?/\s?(\d{4})\s?-\s?(\d{2})(?!\d)")
CNPJ_NEAR_LABEL = re.compile(r"CNPJ(?:/MF)?\s*(?:n[º°o.]*)?\s*[:\-]?\s*(\d[\d.\s/-]{12,22}\d)", re.I)

PAGE_KINDS = [
    ("privacidade", re.compile(r"privacidade|privacy|lgpd|prote[cç][aã]o-?de-?dados|politica", re.I)),
    ("termos", re.compile(r"termos|terms|condi[cç][oõ]es", re.I)),
    ("contato", re.compile(r"contato|contact|fale-?conosco", re.I)),
    ("sobre", re.compile(r"sobre|quem-?somos|about|institucional|a-?empresa|nossa-?empresa", re.I)),
]
FALLBACK_PATHS = ["/politica-de-privacidade", "/privacidade"]

OFFLINE = os.environ.get("CNPJ_OFFLINE", "") == "1"  # cache only, no network (backtest, tests)

_session = requests.Session()
_session.headers["User-Agent"] = UA
_last_call: dict[str, float] = {}
_lock = threading.Lock()


# ── Small helpers ─────────────────────────────────────────────────────────────

def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def valid(cnpj: str | None) -> bool:
    d = digits(cnpj)
    if len(d) != 14 or d == d[0] * 14:
        return False

    def check_digit(base: str) -> str:
        weights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(base):]
        r = sum(int(a) * w for a, w in zip(base, weights)) % 11
        return "0" if r < 2 else str(11 - r)

    return d[12] == check_digit(d[:12]) and d[13] == check_digit(d[:13])


def fmt(cnpj: str) -> str:
    d = digits(cnpj)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else cnpj


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text.lower()).strip()


def registrable_domain(host: str) -> str:
    host = (host or "").lower().strip().rstrip(".")
    host = re.sub(r"^https?://", "", host).split("/")[0].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    parts = host.split(".")
    if len(parts) >= 3 and parts[-1] == "br" and parts[-2] in BR_SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def email_domain(email: str | None) -> str:
    email = (email or "").strip().lower()
    return registrable_domain(email.rsplit("@", 1)[1]) if "@" in email else ""


def is_personal(domain: str) -> bool:
    return registrable_domain(domain) in PERSONAL_DOMAINS


def domain_label(domain: str) -> str:
    """'contaazul.com.br' → 'contaazul'; 'grupo-abc.ind.br' → 'grupoabc'."""
    return registrable_domain(domain).split(".")[0].replace("-", "")


GENERIC_NAME_TOKENS = {
    "ltda", "limitada", "sa", "s", "a", "me", "epp", "eireli", "mei", "cia", "companhia",
    "comercio", "comercial", "servicos", "servico", "industria", "industrial", "industrias",
    "tecnologia", "tecnologias", "sistemas", "sistema", "solucoes", "informatica", "software",
    "softwares", "consultoria", "participacoes", "holding", "grupo", "brasil", "do", "da",
    "de", "dos", "das", "e", "em", "the", "inc", "digital", "group", "empreendimentos",
    "administracao", "importacao", "exportacao", "distribuidora", "representacoes", "gestao",
    "sociedade", "anonima", "unipessoal", "simples", "ltd", "corp", "intermediacoes",
    "negocios", "assessoria", "agencia", "marketing", "publicidade", "online", "internet",
    "seguros", "seguradora", "corretora", "saude", "clinica", "hospital", "transportes", "transporte",
    "logistica", "engenharia", "construcoes", "construtora", "incorporadora", "imoveis", "educacao",
    "ensino", "escola", "advogados", "advocacia", "contabilidade", "contabil", "auditoria", "industrial",
    "alimentos", "comunicacao", "design", "projetos", "solutions", "services", "technology", "consulting",
    "brasileira", "nacional", "nordeste", "sul", "norte", "centro", "oeste", "sudeste",
}


def _core_tokens(name: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", norm(name))
    return [t for t in tokens if t not in GENERIC_NAME_TOKENS]


def name_matches(domain: str, *names: str | None) -> bool:
    """Does the company name (razão social or fantasia) look like the domain's brand?"""
    label = domain_label(domain)
    if len(label) < 2:
        return False
    for name in names:
        core = _core_tokens(name or "")
        if not core:
            continue
        compact = "".join(core)
        if label == compact:
            return True
        if len(label) >= 4 and label in compact:
            return True
        if len(compact) >= 4 and compact in label:
            return True
        if any(len(t) >= 4 and t in label for t in core):
            return True
        if len(core[0]) >= 2 and label.startswith(core[0]) and len(core[0]) / len(label) >= 0.25:
            return True
        if SequenceMatcher(None, label, compact).ratio() >= 0.8:
            return True
    return False


def _load_blocklist() -> None:
    path = os.path.join(os.path.dirname(__file__), "cnpj_blocklist.json")
    if os.path.exists(path):
        with open(path) as f:
            KNOWN_THIRD_PARTY_ROOTS.update(json.load(f))


_load_blocklist()


# ── HTTP with per-host throttling ─────────────────────────────────────────────

def _get(url: str, **kwargs) -> requests.Response:
    if OFFLINE:
        raise requests.ConnectionError(f"offline mode: {url} not in cache")
    host = urlparse(url).hostname or ""
    wait = MIN_INTERVAL.get(host, 0)
    if wait:
        with _lock:
            delta = time.monotonic() - _last_call.get(host, 0)
            if delta < wait:
                time.sleep(wait - delta)
            _last_call[host] = time.monotonic()
    kwargs.setdefault("timeout", TIMEOUT)
    return _session.get(url, **kwargs)


# ── Cache (file for scripts, Postgres for the worker) ─────────────────────────

class FileCache:
    def __init__(self, path: str):
        self.path = path
        self.data: dict = {}
        if os.path.exists(path):
            with open(path) as f:
                self.data = json.load(f)

    def get(self, ns: str, key: str, ttl_days: int = CACHE_TTL_DAYS):
        hit = self.data.get(f"{ns}:{key}")
        if not hit:
            return None
        age = time.time() - hit["t"]
        return hit["v"] if age < ttl_days * 86400 else None

    def set(self, ns: str, key: str, value) -> None:
        self.data[f"{ns}:{key}"] = {"t": time.time(), "v": value}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(tmp, self.path)


class NoCache:
    def get(self, ns, key, ttl_days=CACHE_TTL_DAYS):
        return None

    def set(self, ns, key, value):
        pass


# ── Receita record ────────────────────────────────────────────────────────────

PORTE_BY_CODE = {1: "ME", 3: "EPP", 5: "DEMAIS"}
PORTE_BY_TEXT = {"MICRO EMPRESA": "ME", "EMPRESA DE PEQUENO PORTE": "EPP", "DEMAIS": "DEMAIS",
                 "ME": "ME", "EPP": "EPP"}


def _strip_cpf(name: str) -> str:
    """An MEI's razão social is the owner's name followed by their CPF: drop the CPF."""
    return re.sub(r"\s*\b\d{11}\b", "", name or "").strip()


def _from_brasilapi(d: dict) -> tuple[dict, list[str]]:
    porte = PORTE_BY_CODE.get(d.get("codigo_porte") or 0) or PORTE_BY_TEXT.get((d.get("porte") or "").upper())
    mei = bool(d.get("opcao_pelo_mei")) and not d.get("data_exclusao_do_mei")
    email = d.get("email") or ""
    return {
        "cnpj": digits(d.get("cnpj")),
        "razao_social": _strip_cpf(d.get("razao_social") or ""),
        "nome_fantasia": d.get("nome_fantasia") or "",
        "situacao": (d.get("descricao_situacao_cadastral") or "").upper(),
        "data_situacao": d.get("data_situacao_cadastral"),
        "data_abertura": d.get("data_inicio_atividade"),
        "porte": "MEI" if mei else porte,
        "mei": mei,
        "capital_social": float(d.get("capital_social") or 0),
        "cnae": str(d.get("cnae_fiscal") or "").zfill(7) if d.get("cnae_fiscal") else "",
        "cnae_descricao": d.get("cnae_fiscal_descricao") or "",
        "cnaes_secundarios": [str(c.get("codigo")).zfill(7) for c in d.get("cnaes_secundarios") or []
                              if c.get("codigo")],
        "natureza_juridica": d.get("natureza_juridica") or "",
        "uf": d.get("uf") or "",
        "municipio": d.get("municipio") or "",
        "matriz": d.get("identificador_matriz_filial") == 1,
        "email_dominios": [email_domain(email)] if "@" in email else [],
        "fonte_dados": "brasilapi",
    }, [s.get("nome_socio") or "" for s in d.get("qsa") or []]


def _from_receitaws(d: dict) -> tuple[dict, list[str]]:
    abertura = d.get("abertura") or ""
    try:
        abertura = datetime.strptime(abertura, "%d/%m/%Y").date().isoformat()
    except ValueError:
        abertura = None
    main = (d.get("atividade_principal") or [{}])[0]
    mei = bool((d.get("simei") or {}).get("optante"))
    email = d.get("email") or ""
    return {
        "cnpj": digits(d.get("cnpj")),
        "razao_social": _strip_cpf(d.get("nome") or ""),
        "nome_fantasia": d.get("fantasia") or "",
        "situacao": (d.get("situacao") or "").upper(),
        "data_situacao": d.get("data_situacao"),
        "data_abertura": abertura,
        "porte": "MEI" if mei else PORTE_BY_TEXT.get((d.get("porte") or "").upper()),
        "mei": mei,
        "capital_social": float(d.get("capital_social") or 0),
        "cnae": digits(main.get("code")),
        "cnae_descricao": main.get("text") or "",
        "cnaes_secundarios": [digits(a.get("code")) for a in d.get("atividades_secundarias") or []
                              if digits(a.get("code"))],
        "natureza_juridica": d.get("natureza_juridica") or "",
        "uf": d.get("uf") or "",
        "municipio": d.get("municipio") or "",
        "matriz": (d.get("tipo") or "").upper() == "MATRIZ",
        "email_dominios": [email_domain(email)] if "@" in email else [],
        "fonte_dados": "receitaws",
    }, [s.get("nome") or "" for s in d.get("qsa") or []]


class LookupError_(Exception):
    pass


def _fetch_receita(cnpj: str) -> tuple[dict | None, list[str]]:
    """BrasilAPI first (fast, generous); ReceitaWS when it is down or rate-limits."""
    d = digits(cnpj)
    try:
        r = _get(f"https://brasilapi.com.br/api/cnpj/v1/{d}")
        if r.status_code == 200:
            return _from_brasilapi(r.json())
        if r.status_code in (400, 404):
            return None, []
    except requests.RequestException:
        pass
    try:
        r = _get(f"https://receitaws.com.br/v1/cnpj/{d}")
        if r.status_code == 200:
            body = r.json()
            if body.get("status") == "ERROR":
                return None, []
            return _from_receitaws(body)
    except requests.RequestException:
        pass
    raise LookupError_(f"no Receita source answered for {d}")


def receita(cnpj: str, cache=None) -> dict | None:
    """Receita record for a CNPJ (cached 30 days, without partners). None if it doesn't exist."""
    cache = cache or NoCache()
    d = digits(cnpj)
    hit = cache.get("receita", d)
    if hit is not None:
        return hit or None
    record, _partners = _fetch_receita(d)
    cache.set("receita", d, record or {})
    return record


def receita_email_domains(cnpj: str, cache=None) -> list[str]:
    """
    Domains of the e-mail the company declared to the Receita. BrasilAPI often omits it,
    so this asks CNPJá open, then ReceitaWS. Only the domain is kept.
    """
    cache = cache or NoCache()
    d = digits(cnpj)
    hit = cache.get("receita_email", d)
    if hit is not None:
        return hit
    domains: list[str] | None = None
    try:
        r = _get(f"https://open.cnpja.com/office/{d}")
        if r.status_code == 200:
            domains = sorted({registrable_domain(e.get("domain") or email_domain(e.get("address")))
                              for e in r.json().get("emails") or [] if e.get("address") or e.get("domain")})
        elif r.status_code == 404:
            domains = []
    except requests.RequestException:
        pass
    if domains is None:
        try:
            r = _get(f"https://receitaws.com.br/v1/cnpj/{d}")
            if r.status_code == 200 and r.json().get("status") != "ERROR":
                email = r.json().get("email") or ""
                domains = [email_domain(email)] if "@" in email else []
        except requests.RequestException:
            pass
    if domains is None:
        return []  # nobody answered: don't cache a guess
    cache.set("receita_email", d, domains)
    return domains


def lead_is_partner(cnpj: str, person_name: str | None) -> bool | None:
    """
    Fresh read of the QSA to answer one yes/no question. The partner list is never stored
    (LGPD data minimisation). None when there is no name or the source fails.
    """
    tokens = [t for t in norm(person_name or "").split() if len(t) > 1]
    if len(tokens) < 2:
        return None
    try:
        _record, partners = _fetch_receita(cnpj)
    except LookupError_:
        return None
    first, last = tokens[0], tokens[-1]
    for partner in partners:
        p = norm(partner).split()
        if p and p[0] == first and last in p[1:]:
            return True
    return False


# ── Candidate sources ─────────────────────────────────────────────────────────

def rdap_registrant(domain: str, cache=None) -> str | None:
    """CNPJ of the registrant of a .br domain, from registro.br's public RDAP."""
    cache = cache or NoCache()
    domain = registrable_domain(domain)
    if not domain.endswith(".br"):
        return None
    hit = cache.get("rdap", domain)
    if hit is not None:
        return hit or None
    try:
        r = _get(f"https://rdap.registro.br/domain/{domain}")
    except requests.RequestException:
        return None
    found = ""
    if r.status_code == 200:
        registrant_ids = [pid for entity in r.json().get("entities") or []
                          if "registrant" in (entity.get("roles") or [])
                          for pid in entity.get("publicIds") or []]
        if not registrant_ids:
            # Seen under load: a 200 with the registrant's ids left out. Unknown, not "no CNPJ".
            return None
        for pid in registrant_ids:
            if pid.get("type") == "cnpj" and valid(pid.get("identifier")):
                found = digits(pid["identifier"])
    elif r.status_code != 404:
        return None  # rate-limited or down: don't cache
    cache.set("rdap", domain, found)
    return found or None


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip = 0
        self._ld = False
        self._href: str | None = None
        self._anchor: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "svg"):
            if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
                self._ld = True
            else:
                self._skip += 1
        elif tag == "a" and a.get("href"):
            self._href, self._anchor = a["href"], []
        elif tag in ("br", "p", "div", "li", "footer", "section", "td", "span"):
            self.text.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            if self._ld:
                self._ld = False
            elif self._skip:
                self._skip -= 1
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._anchor)))
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        self.text.append(data)
        if self._href is not None:
            self._anchor.append(data)


def parse_html(html: str) -> tuple[str, list[tuple[str, str]]]:
    parser = _PageParser()
    try:
        parser.feed(html)
    except Exception:
        pass
    text = re.sub(r"\s+", " ", unescape(" ".join(parser.text)))
    return text, parser.links


def extract_cnpjs(text: str) -> list[tuple[str, str, bool]]:
    """[(cnpj, snippet, third_party_context)] for every valid CNPJ in the text."""
    found: dict[str, tuple[str, str, bool]] = {}
    spans = [(m.start(), m.end(), "".join(m.groups())) for m in CNPJ_FORMATTED.finditer(text)]
    spans += [(m.start(1), m.end(1), digits(m.group(1))) for m in CNPJ_NEAR_LABEL.finditer(text)]
    for start, end, d in spans:
        if len(d) != 14 or not valid(d):
            continue
        before = text[max(0, start - 70):start]
        snippet = text[max(0, start - 70):end + 30].strip()
        third_party = bool(THIRD_PARTY_CONTEXT.search(before))
        if d not in found or (found[d][2] and not third_party):
            found[d] = (d, snippet, third_party)
    return list(found.values())


# ── Fetching untrusted sites (SSRF guard) ─────────────────────────────────────
# The domain comes from whoever filled in a form, so it may resolve to a private address,
# redirect there, or rebind DNS between our check and the connection. Every hop is resolved
# once, checked, and the connection is pinned to exactly those addresses. Reads have a
# wall-clock deadline and a size cap so a trickling or huge response can't stall the worker.

MAX_REDIRECTS = 5
PAGE_DEADLINE = 15.0          # seconds per page, whole response
MAX_ROBOTS_BYTES = 200_000
NAT64 = ipaddress.ip_network("64:ff9b::/96")

_original_getaddrinfo = socket.getaddrinfo
_pins = threading.local()


def _pinned_getaddrinfo(host, *args, **kwargs):
    pinned = getattr(_pins, "hosts", {}).get(host)
    return pinned if pinned is not None else _original_getaddrinfo(host, *args, **kwargs)


socket.getaddrinfo = _pinned_getaddrinfo


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not (ip.version == 6 and ip in NAT64)


def _public_host(url: str) -> bool:
    """Resolve once; if every address is public, pin the host to them for the request."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        infos = _original_getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except (socket.gaierror, UnicodeError):
        return False
    if not infos or not all(_is_public(info[4][0]) for info in infos):
        return False
    if not hasattr(_pins, "hosts"):
        _pins.hosts = {}
    _pins.hosts[parsed.hostname] = infos
    return True


def _get_site(url: str, **kwargs) -> requests.Response | None:
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if not _public_host(url):
                return None
            r = _get(url, allow_redirects=False, **kwargs)
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                r.close()
                url = urljoin(url, r.headers["location"])
                continue
            return r
        return None
    finally:
        getattr(_pins, "hosts", {}).clear()


def _read(r: requests.Response, limit: int) -> bytes | None:
    """Body up to `limit` bytes, or None if the deadline passes first."""
    deadline = time.monotonic() + PAGE_DEADLINE
    chunks, size = [], 0
    for chunk in r.iter_content(16_384):
        chunks.append(chunk)
        size += len(chunk)
        if size >= limit:
            break
        if time.monotonic() > deadline:
            r.close()
            return None
    r.close()
    return b"".join(chunks)[:limit]


def _robots(base: str):
    rp = robotparser.RobotFileParser()
    try:
        r = _get_site(urljoin(base, "/robots.txt"), timeout=6, stream=True)
        body = _read(r, MAX_ROBOTS_BYTES) if r is not None and r.status_code == 200 else None
        rp.parse(body.decode("utf-8", errors="replace").splitlines() if body else [])
    except requests.RequestException:
        rp.parse([])
    return rp


def _fetch_page(url: str) -> tuple[str, str] | None:
    """(final_url, html) or None."""
    try:
        r = _get_site(url, stream=True)
        if r is None or r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
            return None
        body = _read(r, MAX_PAGE_BYTES)
        if body is None:
            return None
        return r.url, body.decode(r.encoding or "utf-8", errors="replace")
    except Exception:
        return None


def site_candidates(domain: str, cache=None) -> dict:
    """
    {"paginas": [urls fetched], "achados": [{"cnpj", "url", "pagina", "trecho", "terceiro"}]}
    Home first (footer lives there), then up to MAX_EXTRA_PAGES of privacy/terms/contact/about.
    """
    cache = cache or NoCache()
    domain = registrable_domain(domain)
    hit = cache.get("site", domain)
    if hit is not None:
        return hit

    home = None
    for base in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        home = _fetch_page(base)
        if home:
            break
    result = {"paginas": [], "achados": []}
    if not home:
        return result  # may be a blip: not cached, the next lead from this domain tries again

    home_url, html = home
    robots = _robots(home_url)
    pages = [(home_url, "home", html)]
    text, links = parse_html(html)

    picked: list[tuple[str, str]] = []
    seen = {home_url.rstrip("/")}
    for kind, pattern in PAGE_KINDS:
        for href, anchor in links:
            url = urljoin(home_url, href).split("#")[0]
            if not url.startswith("http") or registrable_domain(urlparse(url).hostname or "") != domain:
                continue
            if url.rstrip("/") in seen or not (pattern.search(href) or pattern.search(anchor)):
                continue
            seen.add(url.rstrip("/"))
            picked.append((url, kind))
            break
    if not any(kind == "privacidade" for _, kind in picked):
        picked += [(urljoin(home_url, p), "privacidade") for p in FALLBACK_PATHS]

    home_hits = extract_cnpjs(text)
    for url, kind in picked[:MAX_EXTRA_PAGES]:
        if home_hits and len({h[0][:8] for h in home_hits}) == 1 and not home_hits[0][2]:
            break  # one clean CNPJ already in the footer; don't crawl further
        if not robots.can_fetch(UA, url):
            continue
        page = _fetch_page(url)
        if page:
            pages.append((page[0], kind, page[1]))

    for url, kind, page_html in pages:
        result["paginas"].append(url)
        page_text = text if kind == "home" else parse_html(page_html)[0]
        for d, snippet, third_party in extract_cnpjs(page_text):
            result["achados"].append({"cnpj": d, "url": url, "pagina": kind,
                                      "trecho": snippet[:200], "terceiro": third_party})
    cache.set("site", domain, result)
    return result


# ── The cascade ───────────────────────────────────────────────────────────────

CONFIDENCE_ORDER = {"alta": 3, "media": 2, "baixa": 1}
SOURCE_ORDER = ["email_receita", "site", "registro_br", "campo_formulario"]


def find(email_or_domain: str, declared_cnpj: str | None = None, cache=None,
         check_receita_email: bool = True) -> dict:
    """
    The CNPJ of the lead's company, with the evidence. `cnpj` is set only when confidence
    is "alta"; weaker candidates are still listed so a human can see why they were rejected.
    """
    cache = cache or NoCache()
    raw = (email_or_domain or "").strip().lower()
    domain = email_domain(raw) if "@" in raw else registrable_domain(raw)
    result = {"dominio": domain, "cnpj": None, "confianca": None, "fonte": None,
              "evidencias": [], "empresa": None, "candidatos": [], "observacao": ""}

    personal = not domain or is_personal(domain)
    declared = digits(declared_cnpj) if declared_cnpj else ""
    invalid_note = ""
    if declared and not valid(declared):
        invalid_note = f"CNPJ informado {declared_cnpj!r} tem dígitos verificadores inválidos; "
        declared = ""
    if personal and not declared:
        result["observacao"] = invalid_note + "e-mail pessoal e nenhum CNPJ válido informado"
        return result

    evidence: dict[str, list[dict]] = {}

    def add(cnpj: str, source: str, url: str = "", snippet: str = "", third_party: bool = False):
        evidence.setdefault(cnpj, []).append({"fonte": source, "url": url, "trecho": snippet,
                                              "terceiro": third_party})

    if declared:
        add(declared, "campo_formulario")
    if not personal:
        registrant = rdap_registrant(domain, cache)
        if registrant:
            add(registrant, "registro_br", f"https://rdap.registro.br/domain/{domain}")
        for hit in site_candidates(domain, cache)["achados"]:
            add(hit["cnpj"], "site", hit["url"], hit["trecho"], hit["terceiro"])
            evidence[hit["cnpj"]][-1]["pagina"] = hit["pagina"]

    # Receita lookups are capped; registro.br and the typed CNPJ come first, then the site in
    # page order. Each candidate is graded on its own, so the cap can cost recall, not precision.
    candidates = list(evidence)[:6]
    roots = {c[:8] for c in candidates}

    for cnpj in candidates:
        ev = evidence[cnpj]
        sources = {e["fonte"] for e in ev}
        clean_site = any(e["fonte"] == "site" and not e["terceiro"] for e in ev)
        only_third_party_site = "site" in sources and not clean_site
        try:
            record = receita(cnpj, cache)
        except LookupError_:
            result["candidatos"].append({"cnpj": cnpj, "confianca": "baixa",
                                         "motivo": "Receita indisponível", "fontes": sorted(sources)})
            continue
        if not record:
            result["candidatos"].append({"cnpj": cnpj, "confianca": "baixa",
                                         "motivo": "não existe na Receita", "fontes": sorted(sources)})
            continue

        name_ok = not personal and name_matches(domain, record["razao_social"], record["nome_fantasia"])
        suspicious_cnae = record["cnae"][:4] in THIRD_PARTY_CNAE
        blocked = KNOWN_THIRD_PARTY_ROOTS.get(cnpj[:8])
        same_root_agree = ("registro_br" in sources and clean_site) or any(
            other != cnpj and other[:8] == cnpj[:8] for other in candidates)
        email_ok = bool(not personal and domain in (record.get("email_dominios") or []))

        def grade() -> tuple[str, str]:
            if blocked and not (email_ok or name_ok):
                return "baixa", f"CNPJ de terceiro conhecido ({blocked})"
            if email_ok:
                return "alta", "e-mail cadastrado na Receita é do mesmo domínio"
            if only_third_party_site and "registro_br" not in sources and "campo_formulario" not in sources:
                return "baixa", "aparece no site como agência/gateway/plataforma"
            if name_ok and (clean_site or "registro_br" in sources):
                return "alta", "nome na Receita corresponde ao domínio"
            # The lead controls both the domain and the typed CNPJ, so a name match is not
            # independent: only registro.br or the company's own site can confirm it.
            if "campo_formulario" in sources and (clean_site or "registro_br" in sources):
                return "alta", "CNPJ informado confirmado por fonte independente"
            if same_root_agree and not suspicious_cnae:
                return "alta", "registro.br e site apontam a mesma empresa"
            if (clean_site or "registro_br" in sources or "campo_formulario" in sources) and len(roots) == 1:
                why = "CNAE típico de agência/plataforma" if suspicious_cnae else "nome não corresponde ao domínio"
                return "media", f"fonte única sem corroboração ({why})"
            return "baixa", "vários CNPJs diferentes, nenhum corroborado"

        confidence, why = grade()
        if confidence == "media" and check_receita_email and not personal:
            record["email_dominios"] = sorted(set(record.get("email_dominios") or [])
                                              | set(receita_email_domains(cnpj, cache)))
            email_ok = domain in record["email_dominios"]
            if email_ok:
                confidence, why = "alta", "e-mail cadastrado na Receita é do mesmo domínio"
        if email_ok:
            ev.insert(0, {"fonte": "email_receita", "url": "", "trecho": f"e-mail @{domain} na Receita",
                          "terceiro": False})

        result["candidatos"].append({"cnpj": cnpj, "confianca": confidence, "motivo": why,
                                     "fontes": sorted({e["fonte"] for e in ev}),
                                     "razao_social": record["razao_social"], "_record": record,
                                     "_evidence": ev})

    ranked = sorted(
        result["candidatos"],
        key=lambda c: (CONFIDENCE_ORDER[c["confianca"]], len(c["fontes"]),
                       bool(c.get("_record", {}).get("matriz"))),
        reverse=True,
    )
    # Group sites often show several of the group's companies; the one with more independent
    # evidence wins. Two different companies with equally strong proof is genuinely ambiguous.
    strong = [c for c in ranked if c["confianca"] == "alta"]

    def brand(c: dict) -> set:
        rec = c.get("_record") or {}
        return set(_core_tokens(rec.get("razao_social", ""))) | set(_core_tokens(rec.get("nome_fantasia", "")))

    tie = len(strong) > 1 and strong[0]["cnpj"][:8] != strong[1]["cnpj"][:8] and \
        len(strong[0]["fontes"]) == len(strong[1]["fontes"]) and not (brand(strong[0]) & brand(strong[1]))
    if tie:
        result["confianca"] = "media"
        result["observacao"] = "ambíguo: duas empresas diferentes com a mesma força de prova"
    elif ranked and ranked[0]["confianca"] == "alta":
        best = ranked[0]
        ev = best["_evidence"]
        primary = next(s for s in SOURCE_ORDER if s in best["fontes"])
        site_ev = next((e for e in ev if e["fonte"] == "site" and not e["terceiro"]), None)
        result.update({
            "cnpj": best["cnpj"],
            "confianca": "alta",
            "fonte": f"site_{site_ev['pagina']}" if primary == "site" and site_ev else primary,
            "evidencias": [{k: v for k, v in e.items() if k != "terceiro"} for e in ev],
            "empresa": best["_record"],
            "observacao": best["motivo"],
        })
    elif ranked:
        result["confianca"] = ranked[0]["confianca"]
        result["observacao"] = f"melhor candidato {fmt(ranked[0]['cnpj'])}: {ranked[0]['motivo']}"
    else:
        result["observacao"] = "nenhum CNPJ encontrado no registro.br nem no site"
    for c in result["candidatos"]:
        c.pop("_record", None)
        c.pop("_evidence", None)
    return result


def proof_text(result: dict) -> str:
    """One line in pt-BR saying where the CNPJ came from, for the CRM."""
    if not result.get("cnpj"):
        return ""
    labels = {"email_receita": "e-mail cadastrado na Receita", "registro_br": "titular do domínio no registro.br",
              "campo_formulario": "informado no formulário", "site_home": "rodapé do site",
              "site_privacidade": "política de privacidade do site", "site_termos": "termos de uso do site",
              "site_contato": "página de contato do site", "site_sobre": "página institucional do site"}
    sources = []
    for e in result["evidencias"]:
        key = f"site_{e.get('pagina')}" if e["fonte"] == "site" else e["fonte"]
        label = labels.get(key, key)
        if e.get("url") and e["fonte"] == "site":
            label += f" ({e['url']})"
        if label not in sources:
            sources.append(label)
    return f"CNPJ {fmt(result['cnpj'])} confirmado por: " + "; ".join(sources[:3])


def age_years(opened: str | None, today: date | None = None) -> float | None:
    if not opened:
        return None
    try:
        start = date.fromisoformat(opened[:10])
    except ValueError:
        return None
    today = today or datetime.now(timezone.utc).date()
    return round((today - start).days / 365.25, 1)
