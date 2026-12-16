COMPOSE = docker compose -f .docker/docker-compose.yml --env-file .env
RUN = uv run --env-file .env

.PHONY: help install db-up db-down db-status migration migrate bronze bronze-check report silver-check silver-build gold-check gold-build gold-version notebook test

help:
	@echo 'install | db-up | db-down | db-status | migration m="..." | migrate | bronze | bronze-check | report | silver-check batch=<UUID|latest> | silver-build batch=<UUID|latest> | gold-check | gold-build | gold-version | notebook | test'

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

# Silver : le lot Bronze est toujours choisi explicitement (UUID ou 'latest' = dernier SUCCEEDED)
silver-check:
	@test -n "$(batch)" || (echo 'Usage: make silver-check batch=<UUID|latest>'; exit 1)
	$(RUN) python -m silver.build --bronze-batch "$(batch)" --check

silver-build:
	@test -n "$(batch)" || (echo 'Usage: make silver-build batch=<UUID|latest>'; exit 1)
	$(RUN) python -m silver.build --bronze-batch "$(batch)"

# Gold : lit le dernier Silver SUCCEEDED ; contrôles anti-fuite bloquants
gold-check:
	$(RUN) python -m gold.build --check

gold-build:
	$(RUN) python -m gold.build

# Fige data/gold/gold.parquet : cache DVC + réserve locale ; ensuite git commit du .dvc et git tag gold-vN
gold-version:
	uv run dvc add data/gold/gold.parquet
	uv run dvc push

notebook:
	$(RUN) jupyter lab

test:
	uv run pytest -q
