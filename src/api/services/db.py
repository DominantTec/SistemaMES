import os
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool
from urllib.parse import quote_plus

# Banco UNIFICADO: PostgreSQL + TimescaleDB (relacional e telemetria no mesmo banco).
# O schema é criado e versionado pelo Alembic (`alembic_pg/`); a API não cria tabelas.

# ── Engine singleton ──────────────────────────────────────────────────────────
# Criada uma única vez na inicialização. Compartilhada entre todas as queries.
# pool_size=10  — conexões mantidas abertas permanentemente
# max_overflow=20 — conexões extras permitidas em picos (além do pool_size)
# pool_timeout=30 — segundos para esperar por uma conexão livre
# pool_recycle=1800 — recicla conexões a cada 30 min (evita conexões mortas)
# pool_pre_ping=True — verifica se conexão ainda está viva antes de usar

_engine = None


def _build_engine():
    """`PG_DSN` (completo) ou PG_HOST/PG_PORT/PG_NAME/PG_USER/PG_PASSWORD."""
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


def get_engine():
    """Retorna o engine singleton, criando-o na primeira chamada."""
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


# Mantido por compatibilidade com código que chama get_connection()
def get_connection():
    return get_engine()


def _sql(sql):
    """As queries do MES estão escritas em T-SQL; aqui são traduzidas para Postgres (ver dialeto_pg.py)."""
    from api.services.dialeto_pg import traduzir
    return traduzir(sql)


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


# ── Telemetria (tb_log_registrador, hypertable) ───────────────────────────────
# Mesmo banco e mesmo engine do relacional. Estas funções não traduzem T-SQL:
# recebem SQL já em Postgres.

def run_query_telemetria(sql, params=None):
    """Executa um SELECT na telemetria (Postgres/TimescaleDB) e retorna um DataFrame."""
    try:
        engine = get_engine()
        df = pd.read_sql(text(sql), engine, params=params)
        return df
    except Exception as e:
        raise Exception(f"Erro ao executar query de telemetria: {e}\nSQL: {sql}")


def run_query_telemetria_insert(sql, params=None):
    """Executa um INSERT/UPDATE na telemetria (Postgres/TimescaleDB).

    Não propaga a exceção: devolve True/False e o chamador decide o que fazer com a falha
    (quem precisa do dado deve checar o retorno).
    """
    try:
        engine = get_engine()
        with engine.begin() as conn:
            conn.execute(text(sql), params or {})
        return True
    except Exception as e:
        print(f"[telemetria] Falha ao gravar na base de telemetria: {e}\nSQL: {sql}")
        return False
