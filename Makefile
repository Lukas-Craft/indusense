COMPOSE = docker compose -f .docker/docker-compose.yml --env-file .env
RUN = uv run --env-file .env

.PHONY: help install db-up db-down db-status migration migrate bronze bronze-check report notebook test

help:
	@echo 'install | db-up | db-down | db-status | migration m="..." | migrate | bronze | bronze-check | report | notebook | test'

install:
	uv sync

# Compose PostgreSQL + pgAdmin du formateur
.docker:
	git clone https://github.com/dacodemaniak/cisia-postgres-docker.git .docker

db-up: .docker
	$(COMPOSE) up -d

db-down:
	$(COMPOSE) down

db-status:
	$(COMPOSE) ps

migration:
	@test -n "$(m)" || (echo 'Usage: make migration m="description"'; exit 1)
	$(RUN) alembic revision --autogenerate -m "$(m)"

migrate:
	$(RUN) alembic upgrade head

bronze:
	$(RUN) python -m bronze.ingest

bronze-check:
	$(RUN) python -m bronze.ingest --check

report:
	$(RUN) python -m bronze.report

notebook:
	$(RUN) jupyter lab

test:
	uv run pytest -q
