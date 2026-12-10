# App HubSpot (formato de projetos) — passo a passo

Fonte dos detalhes da plataforma: `docs/hubspot-plataforma-pesquisa.md` (links para developers.hubspot.com, lidos em 2026-12-10).

## O que já está pronto e testado sem conta

| Peça | Onde | Verificado como |
|---|---|---|
| Projeto `2026.09`, OAuth, `distribution: marketplace` | `hubspot-app/` | JSON válido; **não** subido (precisa de conta) |
| Instalação OAuth (state assinado, troca de código, `hub_id` da resposta) | `app/api.py` `/hubspot/install`, `/hubspot/oauth/callback` | `tests/test_hubspot_flow.py` + compose com servidor falso |
| Tokens criptografados (Fernet), refresh automático (30 min) | `app/db.py`, `app/hubspot.py:access_token` | teste: nada em texto puro no banco; refresh troca o token |
| Propriedades `sentinel_*` + grupo criados na instalação | `hubspot.ensure_properties` (job `install`) | 6 propriedades no servidor falso |
| Webhook único para todos os portais (`portalId`), HMAC v3 | `/hubspot/webhook` | assinatura forjada → 401; `contact.creation` e `object.creation` 0-1 |
| Desinstalação → apaga dados do portal | 1º: evento `APP_LIFECYCLE_EVENT` 4-1916193 no journal de webhooks (assinatura criada por portal na instalação, token `client_credentials`, leitura a cada 60 s com offset salvo em `journal_state`); reserva: `invalid_grant` no refresh; pelo nosso lado: `POST /hubspot/disconnect` → `DELETE /appinstalls/2026-09/external-install` | testes do journal (inclui evento antigo que não derruba reinstalação), revogação e desconexão |
| `contact.privacyDeletion` → apaga o lead | webhook | teste |
| Tarefa para o dono quando HOT (assoc. 204, uma por contato) | job `hot_task` | teste + compose |
| Multi-tenant: `tenants`, `tenant_id`, ICP e cota por cliente | `app/schema.sql` | testes de cota diária e mensal (+20%) |

## Rodar o fluxo inteiro localmente (sem conta)

Caminho curto: `make demo` (sobe tudo em portas próprias, instala o portal 4242, envia os 30 leads de
`data/demo/leads.csv` pelo webhook assinado e abre `demo/relatorio.html`; `make demo-down` desliga).
Passo a passo manual:

```bash
export TOKEN_ENCRYPTION_KEY=$(docker compose run --rm -T --no-deps worker python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
docker compose -f docker-compose.yml -f docker-compose.fake.yml up -d --build
# 1. instalar: abra http://localhost:8000/hubspot/install (o "HubSpot" falso devolve um código para o portal 4242)
# 2. criar contatos no portal falso:
curl -X POST localhost:9090/_test/contacts/4242 -H 'content-type: application/json' \
  -d '[{"id":"1","email":"contato@totvs.com","hubspot_owner_id":"9"},{"id":"2","email":"ana@gmail.com"}]'
# 3. o poller (1 min neste modo) pontua; ver resultado e tarefas:
curl -s localhost:9090/_test/state | python -m json.tool
docker compose -f docker-compose.yml -f docker-compose.fake.yml logs -f worker
```

## Quando houver conta de desenvolvedor (BLOQUEIO: só o Alexandre)

```bash
npm install -g @hubspot/cli@latest && hs --version   # >= 8.19
hs account auth                                       # chave pessoal de acesso da conta de desenvolvedor
cd hubspot-app
# trocar SENTINEL_PUBLIC_HOST e SUPPORT_EMAIL em src/app/app-hsmeta.json e src/app/webhooks/webhooks-hsmeta.json
hs project validate
hs project upload                                     # faz deploy automático em projetos novos
hs project open                                       # aba Auth: copiar client id e secret
```

`.env` do servidor:

```
HUBSPOT_CLIENT_ID=...            # aba Auth
HUBSPOT_CLIENT_SECRET=...        # aba Auth (também assina os webhooks)
HUBSPOT_REDIRECT_URI=https://SENTINEL_PUBLIC_HOST/hubspot/oauth/callback
TOKEN_ENCRYPTION_KEY=...         # gerar uma vez; perder = reinstalar todos os portais
WEBHOOK_URL=https://SENTINEL_PUBLIC_HOST/hubspot/webhook   # se houver proxy na frente
HUBSPOT_POLL_ENABLED=true
```

Instalar num portal de teste: `hs test-account create` (ou Development > Testing), depois abrir
`https://SENTINEL_PUBLIC_HOST/hubspot/install`. Fora de contas de teste: Distribution > Begin publishing > aceitar a AUP
(limite de 25 instalações até listar; listagem pede ≥3 instalações ativas sem vínculo entre si).
Logs: `hs app logs --type oauth-authorization` e `hs app logs --type webhooks --tail`.

## Não confirmado / pendente

- Prazo exigido para apagar dados após desinstalar (está no contrato de parceiro, não na doc técnica).
- Journal de webhooks: a doc não mostra o JSON do evento de desinstalação (só o de instalação) nem diz se a assinatura de ciclo de vida é por portal ou do app inteiro; o código cria por portal e reconhece o evento por `eventTypeId` 4-1916193 ou `action` contendo UNINSTALL. Validar com `hs app logs` no primeiro teste real. Os escopos `developer.webhooks_journal.*` podem precisar ser habilitados no app.
- Limite de propriedades customizadas por plano (usamos 6; checar com `GET /crm/limits/2026-09/custom-properties`).
- 409 em propriedade duplicada é suposição (o código também aceita 200/201).
- Logo do app (obrigatório para listar) não existe ainda.
