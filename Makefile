COMPOSE ?= docker compose

.PHONY: up stop down restart build logs status check

up:
	$(COMPOSE) up --build -d

stop:
	$(COMPOSE) stop

down:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

build:
	$(COMPOSE) build

logs:
	$(COMPOSE) logs --follow $(SERVICE)

status:
	$(COMPOSE) ps

check: build
	$(COMPOSE) run --rm --no-deps -e DB_PATH=/tmp/rhflow-check.sqlite backend python -m unittest -v
