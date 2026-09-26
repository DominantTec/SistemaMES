"""Adaptador sobre o Postgres unificado: o cursor compatível (marcador `?`) e as consultas de
cadastro/turno funcionam no PG. Usa o banco de dev `pcp_parity` com máquinas cadastradas;
pula se o banco estiver indisponível ou vazio."""
import importlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DSN = os.getenv("PG_TESTE_DSN", "postgresql://pcp:pcp_dev@localhost:55700/pcp_parity")


@pytest.fixture()
def database(monkeypatch):
    psycopg = pytest.importorskip("psycopg")
    try:
        psycopg.connect(DSN, connect_timeout=2).close()
    except Exception:
        pytest.skip("Postgres de dev indisponível")
    monkeypatch.setenv("PG_DSN", DSN)
    import database as db
    return importlib.reload(db)


def test_ler_cadastro_no_postgres(database):
    from importador import ler_cadastro
    conn = database.get_connection_db()
    assert conn is not None
    ihms, regs = ler_cadastro(conn, None)
    if not ihms:
        pytest.skip("banco sem máquinas semeadas")
    assert {"id_ihm", "tx_ip_address", "tx_name"} <= set(ihms[0])
    assert all(r for r in regs.values())
    filtrado, _ = ler_cadastro(conn, [ihms[0]["id_ihm"]])
    assert [i["id_ihm"] for i in filtrado] == [ihms[0]["id_ihm"]]


def test_consulta_de_turno_em_andamento_e_portavel(database):
    from sincronizacao import SaidaMES
    conn = database.get_connection_db()
    bancos = database.Bancos()
    bancos._db = conn
    turno = SaidaMES._turno_em_andamento(bancos, 1)      # não pode levantar (sintaxe portável)
    assert turno is None or (len(turno) == 2 and isinstance(turno[1], str))
