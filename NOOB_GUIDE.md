# Noob Guide: Como rodar o Projeto Sentinel do zero (branch `postgres`)

Nesta branch não tem nuvem nenhuma: tudo roda na sua máquina com Docker. Só o Gemini (a IA) é externo.

## O que o projeto faz (em 30 segundos)

Você manda um lead (empresa, setor, tamanho, orçamento, e-mail). Ele cai numa fila no Postgres, um
worker pega, a IA compara o lead com 18 perfis de cliente ideal (busca vetorial com pgvector), um
cálculo fixo dá a nota de 0 a 100 e a classificação (VIP / HOT / COLD), e o resultado vai pra tabela
`leads`. Se o lead veio do HubSpot, a nota é escrita de volta no contato.

## Pré-requisitos

1. **Docker** com Compose (`docker compose version` tem que funcionar)
2. **Chave do Gemini**: https://aistudio.google.com/apikey (grátis)

## Passo 1: Configurar

```bash
git checkout postgres
cp .env.example .env
```

Abra o `.env` e preencha:
- `GEMINI_API_KEY` = a chave do Gemini
- `API_KEY` = qualquer senha que você inventar (é o que protege o `POST /leads`)

## Passo 2: Subir tudo

```bash
docker compose up -d --build
```

Isso sobe 3 containers:
- `db`: Postgres com pgvector. Na primeira vez ele roda `app/schema.sql` e cria as tabelas.
- `api`: recebe os leads em `http://localhost:8000`
- `worker`: processa a fila

> Erro de "port already in use"? Use outras portas: `DB_PORT=55432 API_PORT=18000 docker compose up -d`

## Passo 3: Popular os vetores (uma vez só)

```bash
docker compose run --rm worker python scripts/seed_vectors.py
docker compose run --rm worker python scripts/test_rag.py
```

O segundo comando tem que terminar com `All RAG tests PASSED`.

## Passo 4: Mandar um lead

```bash
curl -X POST localhost:8000/leads \
  -H "Content-Type: application/json" -H "x-api-key: SUA_API_KEY" \
  -d '{"company_name":"FinCore","sector":"fintech","company_size":200,"budget_signal":"high","contact_email":"cto@fincore.io"}'
```

Resposta esperada: `202` com um `lead_id`. Acompanhe o worker:

```bash
docker compose logs -f worker
```

Depois de uns 10–20s aparece `Saved lead ... tier=VIP`. Pra ver no banco:

```bash
docker compose exec db psql -U sentinel -c "select company_name, score, tier from leads"
```

## Como olhar a fila

```bash
docker compose exec db psql -U sentinel -c "select id, topic, status, attempts, last_error from jobs"
```

- `pending`: esperando ou em retry
- `done`: processado
- `dead`: falhou 3 vezes (é a "DLQ"). Pra tentar de novo:
  `update jobs set status='pending', attempts=0, available_at=now() where status='dead';`

## Problemas comuns

| Sintoma | Causa |
|---|---|
| `403 Forbidden` no `/leads` | header `x-api-key` errado ou `API_KEY` vazio no `.env` |
| `429 Daily quota exceeded` | passou de `DAILY_LEAD_QUOTA` leads em 24h |
| `No similar profiles found` | faltou o Passo 3 |
| Mudei `schema.sql` e nada mudou | ele só roda com o banco vazio: `docker compose down -v` e suba de novo |
| `KeyError: 'GEMINI_API_KEY'` no worker | `.env` sem a chave; depois de corrigir, `docker compose up -d` |

## Desligar

```bash
docker compose down      # para tudo, mantém os dados
docker compose down -v   # para tudo e apaga o banco
```
