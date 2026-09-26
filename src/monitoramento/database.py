"""Conexão com o banco do MES: PostgreSQL + TimescaleDB (cadastro, turnos e telemetria
`tb_log_registrador`, tudo no mesmo banco — variáveis PG_*).

O schema pertence à API (Alembic, `alembic_pg/`) — aqui só se conecta e, quando preciso,
espera a tabela de telemetria existir.
"""
import os
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from logger import logger

# .env.local primeiro (overrides para rodar fora do Docker, ex.: Windows), depois o .env
_local_env = Path(__file__).parent / ".env.local"
if _local_env.exists():
    load_dotenv(_local_env, override=True)
load_dotenv(Path(__file__).parent.parent / ".env")


class _CursorCompat:
    """Faz um cursor psycopg aceitar o estilo de chamada que o adaptador usa: marcador `?` e `execute(sql, *params)`."""

    def __init__(self, cur):
        self._c = cur

    def execute(self, sql, *params):
        if len(params) == 1 and isinstance(params[0], (list, tuple)):
            params = tuple(params[0])
        self._c.execute(sql.replace("?", "%s"), params or None)
        return self

    def __getattr__(self, nome):
        return getattr(self._c, nome)


class _ConexaoCompat:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return _CursorCompat(self._conn.cursor())

    def close(self):
        self._conn.close()

    @property
    def closed(self):
        return self._conn.closed


def _pg_conectar(**extra):
    dsn = os.getenv("PG_DSN")
    if dsn:                                   # aceita o formato SQLAlchemy da API
        return psycopg.connect(dsn.replace("postgresql+psycopg://", "postgresql://"), **extra)
    return psycopg.connect(
        host=os.getenv("PG_HOST", "localhost"), port=os.getenv("PG_PORT", "5432"), dbname=os.getenv("PG_NAME"),
        user=os.getenv("PG_USER"), password=os.getenv("PG_PASSWORD"), **extra)


def get_connection_db():
    """Cadastro/turnos. Timeouts curtos: banco lento não trava o adaptador. None se não conseguir."""
    try:
        return _ConexaoCompat(_pg_conectar(connect_timeout=5, options="-c statement_timeout=10000", autocommit=True))
    except Exception as e:
        logger.error("Erro ao conectar ao Postgres (cadastro): %s", e)
        return None


def get_connection_ts():
    """Telemetria (mesmo banco). Timeouts curtos: banco lento não trava o adaptador."""
    try:
        return _pg_conectar(connect_timeout=5, options="-c statement_timeout=10000", autocommit=True)
    except Exception as e:
        logger.warning("Erro ao conectar à telemetria (Postgres): %s", e)
        return None


def esperar_tabela_telemetria(conn_ts, timeout_s: int = 120) -> bool:
    """A API cria tb_log_registrador ao subir; espera ela aparecer em vez de recriá-la aqui."""
    fim = time.monotonic() + timeout_s
    while time.monotonic() < fim:
        try:
            with conn_ts.cursor() as cur:
                cur.execute("SELECT to_regclass('tb_log_registrador') IS NOT NULL")
                if cur.fetchone()[0]:
                    return True
        except Exception as e:
            logger.warning("Aguardando tb_log_registrador: %s", e)
        time.sleep(2)
    return False


class Bancos:
    """Conexões preguiçosas com reconexão. Uma instância por thread/worker: as conexões
    não são seguras para uso concorrente."""

    def __init__(self):
        self._db = None
        self._ts = None

    def db(self):
        if self._db is None:
            self._db = get_connection_db()
        if self._db is None:
            raise ConnectionError("Postgres (cadastro) indisponível")
        return self._db

    def ts(self):
        if self._ts is None or self._ts.closed:
            self._ts = get_connection_ts()
        if self._ts is None:
            raise ConnectionError("Telemetria (Postgres) indisponível")
        return self._ts

    def descartar_db(self):
        try:
            if self._db is not None:
                self._db.close()
        except Exception:
            pass
        self._db = None

    def descartar_ts(self):
        try:
            if self._ts is not None:
                self._ts.close()
        except Exception:
            pass
        self._ts = None

    def fechar(self):
        self.descartar_db()
        self.descartar_ts()
