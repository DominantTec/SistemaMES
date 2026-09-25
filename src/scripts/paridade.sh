#!/usr/bin/env bash
# Teste de paridade A/B: API legada (SQL Server) × API nova (PostgreSQL), mesmos dados, mesmo cenário.
# Pré-requisitos: docker compose -p pcp-pg-dev -f docker-compose.pg-dev.yml up -d
#                 docker run -d --name pcp-mssql-parity -p 14340:1433 -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD='Parity#Pass2026' \
#                        mcr.microsoft.com/mssql/server:2022-latest
# Uso (a partir de src/):  bash scripts/paridade.sh [pasta_saida]
set -euo pipefail
OUT="${1:-${TMPDIR:-/tmp}/paridade}"; mkdir -p "$OUT"
SECRET="parity-secret-0123456789-0123456789-abc"
MS_PWD='Parity#Pass2026'; USR=gestor; PWD_APP='Paridade#2026'
LEG_ENV=(DB_BACKEND=mssql DB_DRIVER="{ODBC Driver 18 for SQL Server}" DB_HOST=localhost DB_PORT=14340 DB_USER=sa DB_PASSWORD="$MS_PWD" DB_NAME=MES_Core
         TS_DB_HOST=localhost TS_DB_PORT=55700 TS_DB_NAME=pcp_tel_legacy TS_DB_USER=pcp TS_DB_PASSWORD=pcp_dev)
PG_ENV=(DB_BACKEND=postgres PG_DSN=postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp_parity)

echo ">> derrubando APIs antigas"
for p in 8310 8311; do
  pid=$(netstat -ano | grep ":$p " | grep LISTENING | awk '{print $5}' | head -1 || true)
  [ -n "${pid:-}" ] && taskkill //PID "$pid" //F >/dev/null 2>&1 || true
done

echo ">> recriando bancos"
python - <<PY
import psycopg, pyodbc
with psycopg.connect("postgresql://pcp:pcp_dev@localhost:55700/postgres", autocommit=True) as c:
    for db in ("pcp_parity", "pcp_tel_legacy"):
        c.execute(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"); c.execute(f"CREATE DATABASE {db}")
m = pyodbc.connect("DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost,14340;UID=sa;PWD=$MS_PWD;TrustServerCertificate=yes;Encrypt=no", autocommit=True)
m.execute("IF DB_ID('MES_Core') IS NOT NULL BEGIN ALTER DATABASE MES_Core SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE MES_Core END")
m.execute("CREATE DATABASE MES_Core")
PY
env "${LEG_ENV[@]}" alembic upgrade head >/dev/null 2>&1
PG_DSN=postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp_parity alembic -c alembic_pg.ini upgrade head >/dev/null 2>&1

ANC=$(python -c "from datetime import datetime;print(datetime.now().replace(second=0,microsecond=0).isoformat())")
echo ">> semeando (âncora $ANC)"
env "${LEG_ENV[@]}" python scripts/seed_paridade.py --ancora "$ANC"
env "${PG_ENV[@]}" python scripts/seed_paridade.py --ancora "$ANC"

echo ">> subindo APIs (8310 legado, 8311 pg)"
(env AUTH_SECRET_KEY=$SECRET SIMULADOR_ENABLED=false "${LEG_ENV[@]}" python -m uvicorn api.main:app --port 8310 > "$OUT/api_legado.log" 2>&1 &)
(env AUTH_SECRET_KEY=$SECRET SIMULADOR_ENABLED=false "${PG_ENV[@]}" python -m uvicorn api.main:app --port 8311 > "$OUT/api_pg.log" 2>&1 &)
for p in 8310 8311; do
  for i in $(seq 1 30); do curl -sf localhost:$p/health >/dev/null && break; sleep 1; done
  curl -s -X POST localhost:$p/api/auth/registrar -H 'content-type: application/json' \
       -d "{\"tx_name\":\"$USR\",\"senha\":\"$PWD_APP\",\"tx_role\":\"gestor\"}" >/dev/null
done

echo ">> cenário"
python scripts/cenario_paridade.py --base http://localhost:8310 --user $USR --senha "$PWD_APP" --out "$OUT/legado.json"
python scripts/cenario_paridade.py --base http://localhost:8311 --user $USR --senha "$PWD_APP" --out "$OUT/pg.json"
echo ">> comparação"
python scripts/comparar_respostas.py "$OUT/legado.json" "$OUT/pg.json" | tee "$OUT/diff.txt" | tail -${DIFF_LINES:-80}
