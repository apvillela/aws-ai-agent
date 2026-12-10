# Demo without a HubSpot account: compose + fake HubSpot + 30 real leads + HTML report.
#   make demo        (USE_LLM=true make demo to let the agent write the reasons, needs Gemini credit)
#   make demo-down

DEMO_KEY := $(shell openssl rand -base64 32 | tr '+/' '-_')
DEMO_API_PORT ?= 8800
DEMO_FAKE_PORT ?= 9900
DEMO_DB_PORT ?= 55433
USE_LLM ?= false
DEMO = COMPOSE_PROJECT_NAME=sentinel-demo API_PORT=$(DEMO_API_PORT) FAKE_PORT=$(DEMO_FAKE_PORT) \
	DB_PORT=$(DEMO_DB_PORT) TOKEN_ENCRYPTION_KEY=$(DEMO_KEY) USE_LLM=$(USE_LLM) \
	docker compose -f docker-compose.yml -f docker-compose.fake.yml

.PHONY: demo demo-down test

demo:
	@test -f .env || touch .env
	@$(DEMO) down -v --remove-orphans >/dev/null 2>&1 || true
	@echo "Subindo Postgres, API, worker e o HubSpot simulado..."
	@$(DEMO) up -d --build --wait db api fake-hubspot
	@$(DEMO) up -d worker
	@$(DEMO) run --rm -T --no-deps --user "$$(id -u):$$(id -g)" -v "$(CURDIR):/srv" \
		-e API_URL=http://api:8000 -e FAKE_URL=http://fake-hubspot:9090 \
		worker python scripts/demo.py data/demo/leads.csv demo/relatorio.html
	@xdg-open demo/relatorio.html >/dev/null 2>&1 || echo "Abra demo/relatorio.html no navegador."

demo-down:
	@$(DEMO) down -v --remove-orphans

test:
	docker compose run --rm -T -v "$(CURDIR):/srv" worker python -m pytest -q -p no:cacheprovider tests
