# Noob Guide: como rodar o Sentinel do zero

Tudo roda na sua máquina com Docker. Externos: Gemini (opcional) e as fontes públicas de CNPJ
(registro.br, BrasilAPI, CNPJá, ReceitaWS) e o site de cada empresa.

## O que o projeto faz (em 30 segundos)

Chega um lead com e-mail `fulana@empresa.com.br`. O worker descobre o CNPJ da empresa pelo domínio
(registro.br, rodapé ou política de privacidade do site, e-mail cadastrado na Receita) e só aceita com
prova. Puxa os dados públicos da Receita (porte, CNAE, situação, idade, capital, MEI), compara com o
perfil de cliente ideal (ICP) e dá nota de 0 a 100, prioridade (HOT / WARM / COLD) e o motivo em
português. Se veio do HubSpot, grava tudo no contato e, se for HOT, cria uma tarefa para o vendedor.

## Passo 1: Configurar

```bash
cp .env.example .env
```

No `.env`: `API_KEY` (uma senha sua, protege o `POST /leads`). `GEMINI_API_KEY` é opcional: sem ela
(ou sem crédito) o motivo sai de um modelo fixo, com a mesma nota. Para o app HubSpot veja
`docs/hubspot-app.md`.

## Passo 2: Subir

```bash
docker compose up -d --build
```

`db` (Postgres + pgvector, roda `app/schema.sql` na primeira vez), `api` (porta 8000), `worker`.
Porta ocupada? `DB_PORT=55432 API_PORT=18000 docker compose up -d`.

## Passo 3: Mandar um lead

```bash
curl -X POST localhost:8000/leads -H "x-api-key: SUA_API_KEY" -H "Content-Type: application/json" \
  -d '{"contact_email":"contato@totvs.com"}'
docker compose logs -f worker      # "Saved lead ... tier=HOT score=97.0 cnpj=yes"
docker compose exec db psql -U sentinel -c "select email_domain, cnpj, cnpj_fonte, score, tier, summary from leads"
```

Campos opcionais: `cnpj`, `company_name`, `contact_name` (só para checar se é sócio; nunca vai para a
IA), `numemployees`, `industry`.

## Passo 4: Testes

```bash
docker compose run --rm -v "$PWD:/srv" worker python -m pytest -q tests   # offline, ~3 s
docker compose run --rm worker python scripts/test_agent.py                 # rede real, sem IA
```

## Backtest (planilha de leads antigos)

```bash
docker compose run --rm -v "$PWD:/srv" worker python scripts/backtest.py planilha.csv --icp icp.json
```

O CSV precisa de uma coluna de e-mail e uma de resultado (ganho/perdido). Sai um ranking
(`planilha_ranking.csv`) e o resumo "X dos Y negócios ganhos seriam HOT". Demonstração:
`data/backtest/sintetico.csv` (dados fictícios, com `--offline`).

## Como olhar a fila

```bash
docker compose exec db psql -U sentinel -c "select id, topic, tenant_id, status, attempts, last_error from jobs"
```

`pending` (esperando ou em retry), `done`, `dead` (falhou 3 vezes; tentar de novo:
`update jobs set status='pending', attempts=0, available_at=now() where status='dead';`).

## Problemas comuns

| Sintoma | Causa |
|---|---|
| `403` no `/leads` | `x-api-key` errado ou `API_KEY` vazio |
| `429 Lead quota exceeded` | passou da cota do tenant (`tenants.daily_lead_quota` / `monthly_lead_quota`) |
| `WARN: agent failed (... 402 ...)` | Gemini sem crédito: a nota sai igual, com motivo do modelo fixo; a IA pausa 10 min |
| Mudei `schema.sql` e nada mudou | `docker compose exec -T db psql -U sentinel < app/schema.sql` (é idempotente) |

## Desligar

```bash
docker compose down      # mantém os dados
docker compose down -v   # apaga o banco
```
