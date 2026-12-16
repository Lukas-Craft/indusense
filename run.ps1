# Lance tout : base, tests, migrations, ingestion Bronze, rapport, construction Silver puis Gold.
# Prérequis : Docker Desktop démarré, uv (winget install astral-sh.uv). Python 3.13 est installé par uv si absent.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# Prérequis : messages clairs plutôt qu'une erreur PowerShell (Python, lui, est fourni par uv : voir .python-version)
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "uv introuvable : winget install astral-sh.uv, puis rouvrir le terminal" }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker introuvable : installer Docker Desktop" }
cmd /c "docker info >nul 2>&1"  # via cmd : sous Windows PowerShell, rediriger stderr avec Stop lèverait une erreur
if ($LASTEXITCODE) { throw "Docker Desktop n'est pas demarre : le lancer puis relancer run.cmd" }
$env:UV_PROJECT_ENVIRONMENT = "$env:LOCALAPPDATA\venvs\indusense"  # .venv hors OneDrive

function Run { & $args[0] $args[1..($args.Count - 1)]; if ($LASTEXITCODE) { throw "Echec : $args" } }

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .docker)) { Run git clone https://github.com/dacodemaniak/cisia-postgres-docker.git .docker }
$compose = @("compose", "-f", ".docker/docker-compose.yml", "--env-file", ".env")
Run docker @compose up -d

# Test en TCP : pendant son initialisation, PostgreSQL n'écoute que sur le socket local
Write-Host "Attente de PostgreSQL..."
for ($i = 0; $i -lt 30; $i++) {
    docker @compose exec -T db pg_isready -q -h 127.0.0.1
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep 2
}
if ($LASTEXITCODE) { throw "PostgreSQL ne repond pas" }

Run uv sync
Run uv run pytest -q
Run uv run --env-file .env alembic upgrade head
Run uv run --env-file .env python -m bronze.ingest
Run uv run --env-file .env python -m bronze.report
Run uv run --env-file .env python -m silver.build --bronze-batch latest
Run uv run --env-file .env python -m gold.build
# Le Gold reconstruit est-il la version figée par DVC (gold.parquet.dvc) ? dvc status -q : code 1 si différent
uv run dvc status -q data/gold/gold.parquet.dvc
if ($LASTEXITCODE) { $dvc = "DIFFERENT de la version DVC : verifier, puis make gold-version, commit du .dvc et tag gold-vN" }
else { $dvc = "identique a la version DVC (gold.parquet.dvc)" }

Write-Host ""
Write-Host "Gold : $dvc"
Write-Host "OK. Rapports dans artifacts\bronze\, artifacts\silver\ et artifacts\gold\ ; pgAdmin : http://localhost:8080 (admin@example.org / guipassword, serveur db:5432, dbuser / dbpassword)"
