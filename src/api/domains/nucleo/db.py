"""Acesso ao banco unificado (PostgreSQL) para os domínios novos: SQLAlchemy 2.0 ORM.

Reaproveita o engine de `api.services.db` (mesmo pool que o legado usa) quando `DB_BACKEND=postgres`.
Os domínios novos NÃO funcionam sobre SQL Server — `postgres_ativo()` deixa o registry pular quem depende disso.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from api.services import db as _legado

# Convenção de nomes de constraint: migrations previsíveis e `ALTER` sem adivinhação.
CONVENCAO = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO)


def postgres_ativo() -> bool:
    return _legado.USA_POSTGRES


_fabrica: sessionmaker[Session] | None = None


def fabrica_sessoes() -> sessionmaker[Session]:
    global _fabrica
    if _fabrica is None:
        _fabrica = sessionmaker(bind=_legado.get_engine(), expire_on_commit=False)
    return _fabrica


@contextmanager
def sessao() -> Iterator[Session]:
    """Transação única: commit ao sair, rollback em exceção."""
    with fabrica_sessoes()() as s:
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise


def get_db() -> Iterator[Session]:
    """Dependência FastAPI: uma sessão por requisição, com commit no sucesso."""
    with sessao() as s:
        yield s
