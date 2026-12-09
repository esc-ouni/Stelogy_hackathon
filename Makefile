# RH Flow — local Compose workflow
COMPOSE ?= docker compose
# Keep Compose resources grouped under the repository name.
COMPOSE_PROJECT_NAME ?= $(shell printf "%s" "$(notdir $(CURDIR))" | tr A-Z a-z | tr -cd "a-z0-9_-" | sed "s/^[-_]*//")
DC = $(COMPOSE) --env-file Extra/.env -p $(COMPOSE_PROJECT_NAME) -f Extra/Compose.yaml -f Extra/Compose.dev.yaml
PROD_COMPOSE_PROJECT_NAME ?= $(COMPOSE_PROJECT_NAME)-prod
PROD_STACK = env -u VITE_CLERK_PUBLISHABLE_KEY -u NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY -u CLERK_SECRET_KEY -u CLERK_ISSUER $(COMPOSE) -p $(PROD_COMPOSE_PROJECT_NAME) -f Extra/Compose.yaml -f Extra/Compose.prod.yaml
PROD_DC = $(PROD_STACK) --env-file Extra/production/.env
SHOWCASE_DC = env -u VITE_CLERK_PUBLISHABLE_KEY -u CLERK_SECRET_KEY -u CLERK_ISSUER $(COMPOSE) --env-file Extra/showcase/.env -p rhflow-showcase -f Extra/Compose.yaml -f Extra/Compose.showcase.yaml
RH_FLOW_WEB_PORT ?= 8080

.DEFAULT_GOAL := up

.PHONY: prod-up prod-logs prod-stop prod-down prod-clean demo-accounts showcase-up showcase-accounts showcase-stop

.PHONY: help up stop down restart re recreate build rebuild logs logs-ai logs-be logs-fe 	status monitor shell-be shell-fe check clean

# Help
help:
	@printf '%s\n' \
		'RH Flow — available targets' \
		'  make / make up    Build and start RH Flow and AI services' \
		'  make demo-accounts  Create or display local test logins for the platform roles' \
		'  make showcase-up   Start an isolated development stack for your VPS' \
		'  make showcase-accounts  Create or display the VPS showcase logins' \
		'  make showcase-stop Stop the VPS showcase and preserve its test data' \
		'  make prod-up      Build and start RH Flow with Caddy HTTPS' \
		'  make prod-logs    Show production logs (optionally set SERVICE=backend)' \
		'  make prod-stop    Stop production containers (optionally set SERVICE=caddy)' \
		'  make prod-down    Remove production containers and networks' \
		'  make prod-clean   Remove production containers, networks, and locally built images' \
		'  make stop         Stop containers' \
		'  make down         Remove containers and preserve SQLite data' \
		'  make restart      Restart existing containers' \
		'  make re           Recreate containers and preserve SQLite data' \
		'  make recreate     Build and force-recreate containers' \
		'  make build        Build images' \
		'  make rebuild      Build images without cache' \
		'  make logs         Follow logs (optionally set SERVICE=backend)' \
		'  make logs-ai      Show the most recent saved AI generation events' \
		'  make logs-be      Follow backend logs' \
		'  make logs-fe      Follow frontend logs' \
		'  make status       Show container status' \
		'  make monitor      Check the backend health endpoint' \
		'  make shell-be     Open a shell in the backend container' \
		'  make shell-fe     Open a shell in the frontend container' \
		'  make check        Build images and run backend checks' \
		'  make clean        Remove containers and local images, preserving SQLite data'

# Lifecycle
up:
	$(DC) up --build -d
	@printf '%s\n' 'RH Flow  http://localhost:$(RH_FLOW_WEB_PORT)'

prod-up:
	$(PROD_DC) build
	$(PROD_DC) run --rm --no-deps -T backend python -m app.security
	$(PROD_DC) up -d

prod-logs:
	$(PROD_DC) logs --tail=100 $(SERVICE)

prod-stop:
	$(PROD_STACK) stop $(SERVICE)

prod-down:
	$(PROD_STACK) down

prod-clean:
	$(PROD_STACK) down --rmi local

showcase-up:
	$(SHOWCASE_DC) build
	$(SHOWCASE_DC) run --rm --no-deps -T backend python -c 'from app.roles import demo_enabled; raise SystemExit(0 if demo_enabled() else "Set a Clerk Development sk_test_ secret key in Extra/showcase/.env.")'
	$(SHOWCASE_DC) up -d

showcase-accounts:
	@$(SHOWCASE_DC) exec -T backend python -m app.demo

showcase-stop:
	$(SHOWCASE_DC) stop

stop:
	$(DC) stop

down:
	$(DC) down

restart:
	$(DC) restart

re:
	$(MAKE) down
	$(MAKE) up

recreate:
	$(DC) up --build --force-recreate -d

build:
	$(DC) build

rebuild:
	$(DC) build --no-cache

clean:
	$(DC) down --rmi local

# Logs and status
logs:
	$(DC) logs --follow $(SERVICE)

logs-ai:
	$(DC) exec -T ai-service tail -n 100 /var/log/ai-service/generation.jsonl

logs-be:
	$(DC) logs --follow backend

logs-fe:
	$(DC) logs --follow frontend

status:
	$(DC) ps

monitor:
	$(DC) exec -T backend python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/api/health', timeout=5).read().decode())"

# Shells and checks
demo-accounts:
	@$(DC) exec -T backend python -m app.demo

shell-be:
	$(DC) exec backend sh

shell-fe:
	$(DC) exec frontend sh

check: build
	$(DC) run --rm --no-deps -T backend \
		sh -c 'python -m compileall -q . && python -m unittest -v'
