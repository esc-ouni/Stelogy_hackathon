# RH Flow — local Compose workflow
COMPOSE ?= docker compose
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
	$(COMPOSE) up --build -d
	@printf '%s\n' 'RH Flow  http://localhost:$(RH_FLOW_WEB_PORT)' \
		'Mailpit  http://localhost:$(RH_FLOW_MAILPIT_PORT)'

stop:
	$(COMPOSE) stop

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

re:
	$(MAKE) down
	$(MAKE) up

build:
	$(COMPOSE) build

rebuild:
	$(COMPOSE) build --no-cache

clean:
	$(COMPOSE) down --rmi local

# Logs and status
logs:
	$(COMPOSE) logs --follow $(SERVICE)

logs-be:
	$(COMPOSE) logs --follow backend

logs-fe:
	$(COMPOSE) logs --follow frontend

logs-mail:
	$(COMPOSE) logs --follow mailpit

status:
	$(COMPOSE) ps

monitor:
	$(COMPOSE) exec -T backend python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/api/health', timeout=5).read().decode())"

# Shells and checks
shell-be:
	$(COMPOSE) exec backend sh

shell-fe:
	$(COMPOSE) exec frontend sh

check: build
	$(COMPOSE) run --rm --no-deps -T -e DB_PATH=/tmp/rhflow-check.sqlite backend \
		sh -c 'python -m compileall -q . && python -m unittest -v'
