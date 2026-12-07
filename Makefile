# RH Flow — local Compose workflow
COMPOSE ?= docker compose
# Keep the project name tied to the repository so the existing SQLite volume is reused.
COMPOSE_PROJECT_NAME ?= $(shell printf "%s" "$(notdir $(CURDIR))" | tr A-Z a-z | tr -cd "a-z0-9_-" | sed "s/^[-_]*//")
COMPOSE_ENV = $(if $(wildcard Backend/.env),--env-file "$(abspath Backend/.env)")
DC = $(COMPOSE) $(COMPOSE_ENV) -p $(COMPOSE_PROJECT_NAME) -f Extra/Compose.yaml
RH_FLOW_WEB_PORT ?= 8080
RH_FLOW_MAILPIT_PORT ?= 8025

.DEFAULT_GOAL := up

.PHONY: help up stop down restart re build rebuild logs logs-be logs-fe logs-mail 	status monitor shell-be shell-fe check clean

# Help
help:
	@printf '%s\n' \
		'RH Flow — available targets' \
		'  make / make up    Build and start RH Flow and Mailpit' \
		'  make stop         Stop containers' \
		'  make down         Remove containers and preserve SQLite data' \
		'  make restart      Restart existing containers' \
		'  make re           Recreate containers and preserve SQLite data' \
		'  make build        Build images' \
		'  make rebuild      Build images without cache' \
		'  make logs         Follow logs (optionally set SERVICE=backend)' \
		'  make logs-be      Follow backend logs' \
		'  make logs-fe      Follow frontend logs' \
		'  make logs-mail    Follow Mailpit logs' \
		'  make status       Show container status' \
		'  make monitor      Check the backend health endpoint' \
		'  make shell-be     Open a shell in the backend container' \
		'  make shell-fe     Open a shell in the frontend container' \
		'  make check        Build images and run backend checks' \
		'  make clean        Remove containers and local images, preserving SQLite'

# Lifecycle
up:
	$(DC) up --build -d
	@printf '%s\n' 'RH Flow  http://localhost:$(RH_FLOW_WEB_PORT)' \
		'Mailpit  http://localhost:$(RH_FLOW_MAILPIT_PORT)'

stop:
	$(DC) stop

down:
	$(DC) down

restart:
	$(DC) restart

re:
	$(MAKE) down
	$(MAKE) up

build:
	$(DC) build

rebuild:
	$(DC) build --no-cache

clean:
	$(DC) down --rmi local

# Logs and status
logs:
	$(DC) logs --follow $(SERVICE)

logs-be:
	$(DC) logs --follow backend

logs-fe:
	$(DC) logs --follow frontend

logs-mail:
	$(DC) logs --follow mailpit

status:
	$(DC) ps

monitor:
	$(DC) exec -T backend python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/api/health', timeout=5).read().decode())"

# Shells and checks
shell-be:
	$(DC) exec backend sh

shell-fe:
	$(DC) exec frontend sh

check: build
	$(DC) run --rm --no-deps -T -e DB_PATH=/tmp/rhflow-check.sqlite backend \
		sh -c 'python -m compileall -q . && python -m unittest -v'
