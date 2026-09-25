"""Fixtures compartilhadas. Testes de domínio rodam contra o Postgres de dev (`alembic_pg` aplicado) dentro de uma
transação que sofre ROLLBACK ao final — não deixam rastro. Sem PG no ar, esses testes são pulados."""
import os

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

DSN_TESTE = os.getenv("PG_TESTE_DSN_SA", "postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp")


@pytest.fixture(scope="session")
def engine_pg():
    eng = sa.create_engine(DSN_TESTE)
    try:
        with eng.connect() as c:
            c.execute(sa.text("select 1 from core.outbox_evento limit 1"))
    except Exception:
        pytest.skip("Postgres de dev indisponível ou sem `alembic -c alembic_pg.ini upgrade head`")
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine_pg):
    """Sessão ORM numa transação externa revertida ao final (commit do código sob teste vira SAVEPOINT)."""
    conn = engine_pg.connect()
    trans = conn.begin()
    sess = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    try:
        yield sess
    finally:
        sess.close()
        trans.rollback()
        conn.close()
