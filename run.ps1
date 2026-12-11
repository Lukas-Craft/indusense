# Lance tout : base, tests, migrations, ingestion Bronze, rapport, construction Silver.
# Prérequis : Docker Desktop démarré, uv (winget install astral-sh.uv).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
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

Write-Host ""
Write-Host "OK. Rapports dans artifacts\bronze\ et artifacts\silver\ ; pgAdmin : http://localhost:8080 (admin@example.org / guipassword, serveur db:5432, dbuser / dbpassword)"
