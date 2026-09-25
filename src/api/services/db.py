import os
import pandas as pd
from sqlalchemy import create_engine, text, event
from sqlalchemy.pool import QueuePool
from urllib.parse import quote_plus

# PCP 2.0: `DB_BACKEND=postgres` liga o banco UNIFICADO (PostgreSQL + TimescaleDB). O padrão continua
# `mssql` (instâncias antigas, ex.: Dominant) — nada muda para quem não define a variável.
BACKEND = os.getenv("DB_BACKEND", "mssql").strip().lower()
USA_POSTGRES = BACKEND == "postgres"

# ── Engine singleton ──────────────────────────────────────────────────────────
# Criada uma única vez na inicialização. Compartilhada entre todas as queries.
# pool_size=10  — conexões mantidas abertas permanentemente
# max_overflow=20 — conexões extras permitidas em picos (além do pool_size)
# pool_timeout=30 — segundos para esperar por uma conexão livre
# pool_recycle=1800 — recicla conexões a cada 30 min (evita conexões mortas)
# pool_pre_ping=True — verifica se conexão ainda está viva antes de usar

_engine = None


def _build_pg_engine():
    """Engine do banco unificado. `PG_DSN` (completo) ou PG_HOST/PG_PORT/PG_NAME/PG_USER/PG_PASSWORD."""
    dsn = os.getenv("PG_DSN")
    if not dsn:
        dsn = (f"postgresql+psycopg://{quote_plus(os.getenv('PG_USER', ''))}:{quote_plus(os.getenv('PG_PASSWORD', ''))}"
               f"@{os.getenv('PG_HOST')}:{os.getenv('PG_PORT', '5432')}/{os.getenv('PG_NAME')}")
    # Fuso da sessão = hora local da fábrica: as colunas são TIMESTAMP "ingênuo" em hora local.
    return create_engine(
        dsn,
        poolclass=QueuePool,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
        connect_args={"options": f"-c timezone={os.getenv('PG_TIMEZONE', 'America/Sao_Paulo')}"},
    )


def _build_engine():
    if USA_POSTGRES:
        return _build_pg_engine()
    driver   = os.getenv("DB_DRIVER", "{FreeTDS}")
    server   = os.getenv("DB_HOST")
    port     = os.getenv("DB_PORT")
    database = os.getenv("DB_NAME")
    user     = os.getenv("DB_USER")
    password = os.getenv("DB_PASSWORD")

    # Driver "ODBC Driver NN" (Microsoft, usado no host de dev/paridade) quer SERVER=host,porta; o FreeTDS
    # (containers) usa PORT= à parte. O caminho FreeTDS não muda.
    if "FreeTDS" in driver:
        endereco = f"SERVER={server};PORT={port};"
    else:
        endereco = f"SERVER={server},{port};"

    connection_string = (
        f"DRIVER={driver};"
        f"{endereco}"
        f"DATABASE={database};"
        f"UID={user};"
        f"PWD={password};"
        "TrustServerCertificate=yes;"
        "Encrypt=no;"
    )
    connection_url = f"mssql+pyodbc:///?odbc_connect={quote_plus(connection_string)}"

    return create_engine(
        connection_url,
        poolclass=QueuePool,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
    )


def get_engine():
    """Retorna o engine singleton, criando-o na primeira chamada."""
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


# ── Engine de telemetria (Postgres/TimescaleDB) ────────────────────────────────
# Segunda conexão, paralela à do SQL Server. Só serve tb_log_registrador, gravada
# em paralelo durante a janela de validação (Fase 1 — recorte híbrido, ver
# ROADMAP.md). Leitura ainda não usa este engine: o SQL Server continua sendo a
# fonte de verdade até a Fase 1b portar as queries e desligar a escrita antiga.

_telemetry_engine = None
_telemetry_schema_ensured = False


def _build_telemetry_engine():
    host     = os.getenv("TS_DB_HOST")
    port     = os.getenv("TS_DB_PORT", "5432")
    database = os.getenv("TS_DB_NAME")
    user     = os.getenv("TS_DB_USER")
    password = os.getenv("TS_DB_PASSWORD")

    connection_url = (
        f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{database}"
    )

    return create_engine(
        connection_url,
        poolclass=QueuePool,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
    )


def get_telemetry_engine():
    """Retorna o engine singleton da base de telemetria, criando-o na primeira chamada."""
    global _telemetry_engine
    if USA_POSTGRES:
        return get_engine()      # banco unificado: uma só conexão para relacional e telemetria
    if _telemetry_engine is None:
        _telemetry_engine = _build_telemetry_engine()
    return _telemetry_engine


def ensure_telemetry_schema():
    """Cria a hypertable de tb_log_registrador no Postgres/TimescaleDB se ainda não
    existir. Idempotente — mesmo espírito do _ensure_schema() do lado SQL Server.

    Espelha o DDL de dbo.tb_log_registrador (init.sql), com os ajustes que uma
    hypertable exige: NUMERIC(18,4) (não float, para não quebrar a comparação de
    paridade por igualdade exata), TIMESTAMP(0) sem timezone (mesma resolução de
    segundo e mesma semântica "hora local ingênua" do DATETIME2(0) original — ver
    dual-write em data_processor.py sobre por que isso importa), e PK composta
    incluindo a coluna de particionamento (exigência do Timescale).

    `id_log_registrador` é só uma IDENTITY local — não tem significado cross-database
    (sequences independentes do SQL Server), então nunca é usada como chave de
    dedup. Quem identifica de forma única a linha de origem é `id_sqlserver`
    (o `id_log_registrador` do SQL Server, copiado tal-e-qual como valor comum,
    nunca como IDENTITY aqui) — é nela que tanto o dual-write quanto o backfill
    fazem ON CONFLICT DO NOTHING. `dt_created_at` entra na UNIQUE junto com
    `id_sqlserver` só porque o Timescale exige que toda UNIQUE/PK de uma
    hypertable inclua a coluna de particionamento — não enfraquece a dedup:
    cada `id_sqlserver` só existe com um `dt_created_at` (é o mesmo registro de
    origem no SQL Server).

    Por que não usar UNIQUE (id_ihm, id_registrador, dt_created_at) como
    chave de dedup (tentativa original da Fase 1a, corrigida depois de a
    validação de paridade pegar o problema): dt_created_at tem resolução de 1s
    e o SQL Server não impede duas leituras diferentes do mesmo registrador no
    mesmo segundo (comum em simuladores, que não têm o delay de um CLP real) —
    o SQL Server guarda as duas (PK própria por id_log_registrador), mas aquela
    UNIQUE descartava a segunda como se fosse conflito. `id_sqlserver` nunca
    colide entre linhas diferentes, então resolve isso sem introduzir estado
    novo nos escritores (o id só é capturado via OUTPUT INSERTED de quem já
    escreve no SQL Server).
    """
    global _telemetry_schema_ensured
    if _telemetry_schema_ensured or USA_POSTGRES:
        return                   # no banco unificado, quem cria o schema é o Alembic (alembic_pg)
    try:
        engine = get_telemetry_engine()
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS tb_log_registrador (
                    id_log_registrador BIGINT GENERATED ALWAYS AS IDENTITY,
                    id_ihm             INT             NOT NULL,
                    id_registrador     INT             NOT NULL,
                    nu_valor_bruto     NUMERIC(18,4)   NOT NULL,
                    dt_created_at      TIMESTAMP(0)    NOT NULL,
                    id_sqlserver       BIGINT,
                    PRIMARY KEY (id_log_registrador, dt_created_at),
                    CONSTRAINT uq_tb_log_registrador_origem
                        UNIQUE (id_sqlserver, dt_created_at)
                )
            """))
            # Depois do corte do SQL Server (adaptador do coletor grava só aqui), id_sqlserver
            # deixou de existir para linhas novas: só as migradas do SQL Server o têm.
            # Idempotente — cobre bancos criados antes, quando a coluna era NOT NULL.
            conn.execute(text(
                "ALTER TABLE tb_log_registrador ALTER COLUMN id_sqlserver DROP NOT NULL"
            ))
            conn.execute(text(
                "SELECT create_hypertable('tb_log_registrador', 'dt_created_at', if_not_exists => TRUE)"
            ))
            conn.execute(text("""
                CREATE INDEX IF NOT EXISTS ix_tb_log_registrador_ihm_registrador_dt
                    ON tb_log_registrador (id_ihm, id_registrador, dt_created_at DESC)
            """))
        _telemetry_schema_ensured = True
    except Exception as e:
        print(f"[telemetria] Falha ao garantir schema no Postgres/TimescaleDB: {e}")


def run_query_telemetria(sql, params=None):
    """Executa um SELECT na base de telemetria (Postgres/TimescaleDB) e retorna um DataFrame."""
    try:
        engine = get_telemetry_engine()
        df = pd.read_sql(text(sql), engine, params=params)
        return df
    except Exception as e:
        raise Exception(f"Erro ao executar query de telemetria: {e}\nSQL: {sql}")


def run_query_telemetria_insert(sql, params=None):
    """Executa um INSERT/UPDATE na base de telemetria (Postgres/TimescaleDB).

    Não propaga a exceção: devolve True/False e o chamador decide o que fazer com a falha
    (o Postgres é agora o único destino da telemetria — quem precisa do dado deve checar o retorno).
    """
    try:
        engine = get_telemetry_engine()
        with engine.begin() as conn:
            conn.execute(text(sql), params or {})
        return True
    except Exception as e:
        print(f"[telemetria] Falha ao gravar na base de telemetria: {e}\nSQL: {sql}")
        return False


# Mantido por compatibilidade com código que chama get_connection()
def get_connection():
    return get_engine()


def _sql(sql):
    """No banco unificado, o T-SQL legado é traduzido para Postgres (ver dialeto_pg.py)."""
    if USA_POSTGRES:
        from api.services.dialeto_pg import traduzir
        return traduzir(sql)
    return sql


def run_query(sql, params=None):
    """Executa um SELECT e retorna um DataFrame."""
    sql = _sql(sql)
    try:
        engine = get_engine()
        df = pd.read_sql(text(sql), engine, params=params)
        return df
    except Exception as e:
        raise Exception(f"Erro ao executar query: {e}\nSQL: {sql}")


def run_query_update(sql, params=None):
    """
    Executa um UPDATE/DELETE/INSERT genérico (sem retorno de ID).
    Retorna a quantidade de linhas afetadas.
    """
    sql = _sql(sql)
    try:
        engine = get_engine()
        with engine.begin() as conn:
            result = conn.execute(text(sql), params or {})
            return result.rowcount
    except Exception as e:
        raise Exception(f"Erro ao executar UPDATE: {e}\nSQL: {sql}")


def run_query_insert(sql, params=None):
    """Executa INSERT com OUTPUT INSERTED e retorna o primeiro valor da linha."""
    sql = _sql(sql)
    try:
        engine = get_engine()
        with engine.begin() as conn:
            result = conn.execute(text(sql), params or {})
            row = result.fetchone()
            return row[0] if row else None
    except Exception as e:
        raise Exception(f"Erro ao executar INSERT: {e}\nSQL: {sql}")
