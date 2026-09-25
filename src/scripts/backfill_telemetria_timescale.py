"""
Ainda útil para trazer histórico ANTIGO do SQL Server, mas note: desde 2026-09-24 o SQL Server
não recebe mais telemetria nova (ver monitoramento/ingestao.py), então rode-o uma vez só.

Backfill do histórico de tb_log_registrador (SQL Server) para o Postgres/TimescaleDB.

Fase 1 (dual-write, ver project_migracao_timescale na memória do projeto) grava só o
que é lido/gravado DAQUI PRA FRENTE nos dois bancos. Este script copia o que já
existia no SQL Server antes do dual-write entrar no ar, para o Postgres ficar com o
histórico completo antes de rodar validar_paridade_telemetria.py.

Retomável: o checkpoint (id_log_registrador do último lote confirmado no SQL Server)
fica numa tabela de controle no próprio Postgres (_backfill_checkpoint) — rodar de
novo depois de uma interrupção continua de onde parou.

Paginação por id_log_registrador (PK clusterizada monotônica do SQL Server), não por
dt_created_at — a coluna de tempo tem resolução de 1 segundo, com muitas linhas
empatadas no mesmo instante; paginar por ela arriscaria pular/duplicar na fronteira
de página.

id_log_registrador do SQL Server é copiado para a coluna id_sqlserver do Postgres —
NÃO para a IDENTITY própria de lá (id_log_registrador no Postgres continua sendo
GENERATED ALWAYS, independente). id_sqlserver é só um valor comum; é nela que está a
UNIQUE que garante idempotência (retomar sem duplicar) e a proteção contra
sobreposição com o dual-write, via ON CONFLICT (id_sqlserver, dt_created_at) DO NOTHING. Ver
api/services/db.py::ensure_telemetry_schema() sobre por que não é mais UNIQUE
(id_ihm, id_registrador, dt_created_at) — essa versão anterior descartava leituras
legítimas quando duas caíam no mesmo segundo (comum em simuladores).

Uso:
    cd src
    venv\\Scripts\\activate   (ambiente com pyodbc + psycopg + python-dotenv instalados)
    python scripts/backfill_telemetria_timescale.py [--batch-size 5000]
"""

import argparse
import time

from _conexoes import connect_sqlserver, connect_timescale

CHECKPOINT_NAME = "tb_log_registrador"


def _ensure_control_and_staging(conn_ts):
    with conn_ts.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS _backfill_checkpoint (
                nome      TEXT PRIMARY KEY,
                ultimo_id BIGINT NOT NULL DEFAULT 0
            )
        """)
        cur.execute(
            "INSERT INTO _backfill_checkpoint (nome, ultimo_id) VALUES (%s, 0) "
            "ON CONFLICT (nome) DO NOTHING",
            (CHECKPOINT_NAME,),
        )
        # id_sqlserver = id_log_registrador do SQL Server, copiado como valor comum —
        # ver nota no topo do arquivo sobre por que não vira a IDENTITY do Postgres.
        cur.execute("""
            CREATE UNLOGGED TABLE IF NOT EXISTS _staging_log_registrador (
                id_ihm             INT,
                id_registrador     INT,
                nu_valor_bruto     NUMERIC(18,4),
                dt_created_at      TIMESTAMP(0),
                id_sqlserver       BIGINT
            )
        """)
    conn_ts.commit()


def _load_checkpoint(conn_ts) -> int:
    with conn_ts.cursor() as cur:
        cur.execute("SELECT ultimo_id FROM _backfill_checkpoint WHERE nome = %s", (CHECKPOINT_NAME,))
        row = cur.fetchone()
    return int(row[0]) if row else 0


def _save_checkpoint(conn_ts, ultimo_id: int):
    with conn_ts.cursor() as cur:
        cur.execute(
            "UPDATE _backfill_checkpoint SET ultimo_id = %s WHERE nome = %s",
            (ultimo_id, CHECKPOINT_NAME),
        )


def _migrar_lote(conn_sql, conn_ts, ultimo_id: int, batch_size: int):
    """Copia um lote (id_log_registrador > ultimo_id) do SQL Server para o Postgres.
    Retorna (novo_checkpoint, linhas_lidas) ou (None, 0) se não houver mais linhas.
    Staging + INSERT...ON CONFLICT DO NOTHING + checkpoint são commitados juntos, numa
    única transação — se o processo cair no meio, nada deste lote fica persistido e o
    retomar recomeça exatamente daqui, sem lote parcial."""
    cursor = conn_sql.cursor()
    cursor.execute(
        f"""
        SELECT TOP {batch_size} id_log_registrador, id_ihm, id_registrador, nu_valor_bruto, dt_created_at
        FROM dbo.tb_log_registrador
        WHERE id_log_registrador > ?
        ORDER BY id_log_registrador
        """,
        ultimo_id,
    )
    linhas = cursor.fetchall()
    if not linhas:
        return None, 0

    with conn_ts.cursor() as cur:
        cur.execute("TRUNCATE _staging_log_registrador")
        with cur.copy(
            "COPY _staging_log_registrador (id_ihm, id_registrador, nu_valor_bruto, dt_created_at, id_sqlserver) "
            "FROM STDIN"
        ) as copy:
            for r in linhas:
                copy.write_row((r.id_ihm, r.id_registrador, r.nu_valor_bruto, r.dt_created_at, r.id_log_registrador))

        cur.execute("""
            INSERT INTO tb_log_registrador (id_ihm, id_registrador, nu_valor_bruto, dt_created_at, id_sqlserver)
            SELECT id_ihm, id_registrador, nu_valor_bruto, dt_created_at, id_sqlserver
            FROM _staging_log_registrador
            ON CONFLICT (id_sqlserver, dt_created_at) DO NOTHING
        """)

    novo_checkpoint = int(linhas[-1].id_log_registrador)
    _save_checkpoint(conn_ts, novo_checkpoint)
    conn_ts.commit()
    return novo_checkpoint, len(linhas)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=5000)
    args = parser.parse_args()

    conn_sql = connect_sqlserver()
    conn_ts = connect_timescale()

    try:
        _ensure_control_and_staging(conn_ts)

        ultimo_id = _load_checkpoint(conn_ts)
        print(f"Retomando a partir de id_log_registrador > {ultimo_id}")

        total_linhas = 0
        total_lotes = 0
        inicio = time.monotonic()
        while True:
            novo_checkpoint, n = _migrar_lote(conn_sql, conn_ts, ultimo_id, args.batch_size)
            if novo_checkpoint is None:
                break
            ultimo_id = novo_checkpoint
            total_linhas += n
            total_lotes += 1
            print(
                f"  lote {total_lotes}: +{n} linhas — checkpoint agora em "
                f"id_log_registrador={ultimo_id} ({time.monotonic() - inicio:.0f}s decorridos)"
            )

        print(
            f"Backfill concluído. {total_linhas} linhas em {total_lotes} lotes. "
            f"Checkpoint final: id_log_registrador={ultimo_id}."
        )
    finally:
        conn_sql.close()
        conn_ts.close()


if __name__ == "__main__":
    main()
