@echo off
rem Arrete et nettoie tout : conteneurs, base et pgAdmin (volumes), images Docker, .docker,
rem environnement Python, caches et snapshots Gold (data\, reconstruits par run.cmd).
rem Conserves : code, datas\, .env, rapports dans artifacts\.
cd /d "%~dp0"
choice /M "Tout arreter et supprimer, base comprise"
if errorlevel 2 exit /b
docker compose -f .docker/docker-compose.yml --env-file .env down -v --rmi all --remove-orphans
rmdir /s /q .docker 2>nul
rmdir /s /q "%LOCALAPPDATA%\venvs\indusense" 2>nul
rmdir /s /q .venv .pytest_cache data 2>nul
for /d /r . %%d in (__pycache__ .ipynb_checkpoints) do @if exist "%%d" rmdir /s /q "%%d"
echo Nettoyage termine. run.cmd remonte tout depuis zero.
pause
