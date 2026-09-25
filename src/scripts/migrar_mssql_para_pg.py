"""Migra os dados relacionais do SQL Server para o banco unificado (PostgreSQL) — SÓ LEITURA na origem.

    python scripts/migrar_mssql_para_pg.py \
        --mssql "DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost,14331;DATABASE=MES_Core;UID=sa;PWD=...;TrustServerCertificate=yes;Encrypt=no" \
        --pg postgresql://pcp:pcp_dev@localhost:55700/pcp \
        [--telemetria-de postgresql://pcp:...@localhost:55533/pcp_telemetria --telemetria-horas 48]

- Preserva os ids (as colunas IDENTITY do PG são `BY DEFAULT`) e depois acerta as sequências (`setval`).
- `tb_log_registrador` NÃO vem do SQL Server (a telemetria já mora no Timescale): use `--telemetria-de` para
  copiar as últimas N horas de um Timescale existente para o banco de destino (útil em dev/paridade).
  No corte de produção, o banco unificado É o Timescale já existente — só as tabelas relacionais são migradas.
- Destino precisa estar com `alembic -c alembic_pg.ini upgrade head` aplicado; tabelas de destino devem estar vazias
  (o script aborta se não estiverem, a menos que `--limpar`).
"""
from __future__ import annotations

import argparse
import sys

import psycopg

# Ordem respeita as FKs.
TABELAS = [
    "tb_linha_producao", "tb_tipo_maquina", "tb_ihm", "tb_registrador", "tb_users", "tb_log_portal",
    "tb_turnos", "tb_ftp_needed", "tb_peca",
    "tb_depara_operador", "tb_depara_engenheiro", "tb_depara_manutentor",
    "tb_depara_motivo_parada", "tb_depara_justificativa", "tb_depara_peca",
    "tb_config_producao_teorica", "tb_peca_rota", "tb_ordem_producao", "tb_op_distribuicao",
    "tb_turno_modelo", "tb_turno_ocorrencia", "tb_turno_modelo_linha", "tb_op_peca_producao",
    "tb_alerta_config", "tb_alerta", "tb_ordem_servico", "tb_bausano_zona_config",
]


def _colunas_pg(pg: psycopg.Connection, tabela: str) -> dict[str, str]:
    rows = pg.execute(
        "select column_name, data_type from information_schema.columns "
        "where table_schema='public' and table_name=%s order by ordinal_position", (tabela,)).fetchall()
    return {n: t for n, t in rows}


def migrar(mssql_cs: str, pg_dsn: str, limpar: bool = False) -> dict[str, int]:
    import pyodbc
    src = pyodbc.connect(mssql_cs, timeout=15, readonly=True)
    contagens: dict[str, int] = {}
    with psycopg.connect(pg_dsn) as pg:
        if limpar:
            pg.execute("TRUNCATE " + ", ".join(TABELAS) + " RESTART IDENTITY CASCADE")
        else:
            for t in TABELAS:
                if t == "tb_tipo_maquina":       # a baseline já semeia os 3 tipos
                    continue
                n = pg.execute(f"select count(*) from {t}").fetchone()[0]
                if n:
                    sys.exit(f"Destino não está vazio ({t}={n}). Use --limpar para recomeçar.")
            pg.execute("DELETE FROM tb_tipo_maquina")
        for t in TABELAS:
            cur = src.cursor()
            cur.execute(f"SELECT * FROM dbo.{t}")
            nomes = [d[0] for d in cur.description]
            tipos = _colunas_pg(pg, t)
            faltando = [n for n in nomes if n not in tipos]
            if faltando:
                sys.exit(f"{t}: colunas da origem sem par no destino: {faltando}")
            eh_bool = [tipos[n] == "boolean" for n in nomes]
            linhas = [tuple(bool(v) if b and v is not None else v for v, b in zip(r, eh_bool)) for r in cur.fetchall()]
            if linhas:
                cols = ", ".join(nomes)
                ph = ", ".join(["%s"] * len(nomes))
                with pg.cursor() as c:
                    c.executemany(f"INSERT INTO {t} ({cols}) VALUES ({ph})", linhas)
            contagens[t] = len(linhas)
            seq = pg.execute("select pg_get_serial_sequence(%s, %s)", (t, nomes[0])).fetchone()[0]
            if seq and linhas:
                pg.execute(f"select setval(%s, (select max({nomes[0]}) from {t}))", (seq,))
        pg.commit()
    src.close()
    return contagens


def copiar_telemetria(origem_dsn: str, destino_dsn: str, horas: float) -> int:
    """Copia as últimas `horas` de tb_log_registrador entre dois Postgres/Timescale via COPY.
    O corte é calculado aqui (hora local) e vira um filtro simples em `dt_created_at`, que permite ao
    Timescale excluir chunks — nunca varre a hypertable inteira da origem."""
    from datetime import datetime, timedelta
    corte = (datetime.now() - timedelta(hours=horas)).strftime("%Y-%m-%d %H:%M:%S")
    cols = "id_ihm, id_registrador, nu_valor_bruto, dt_created_at"
    with psycopg.connect(origem_dsn) as o, psycopg.connect(destino_dsn) as d:
        with o.cursor().copy(f"COPY (SELECT {cols} FROM tb_log_registrador WHERE dt_created_at >= '{corte}') TO STDOUT") as saida,              d.cursor().copy(f"COPY tb_log_registrador ({cols}) FROM STDIN") as entrada:
            for bloco in saida:
                entrada.write(bloco)
        d.commit()
        return d.execute("select count(*) from tb_log_registrador").fetchone()[0]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mssql", required=True, help="connection string ODBC do SQL Server (origem, só leitura)")
    ap.add_argument("--pg", required=True, help="DSN do PostgreSQL de destino")
    ap.add_argument("--limpar", action="store_true", help="TRUNCATE nas tabelas de destino antes de copiar")
    ap.add_argument("--telemetria-de", help="DSN de um Timescale existente de onde copiar tb_log_registrador")
    ap.add_argument("--telemetria-horas", type=float, default=1.0)
    a = ap.parse_args()
    for t, n in migrar(a.mssql, a.pg, a.limpar).items():
        print(f"{t:32s} {n}")
    if a.telemetria_de:
        print("tb_log_registrador (telemetria)  ", copiar_telemetria(a.telemetria_de, a.pg, a.telemetria_horas))
