"""Ponte T-SQL → Postgres. Parte offline (regras de tradução) + parte integração (executa no PG de dev
`docker compose -p pcp-pg-dev -f docker-compose.pg-dev.yml up -d`; pulada se não estiver no ar)."""
import ast
import os
import re
from pathlib import Path

import pytest
import sqlalchemy as sa

from api.services.dialeto_pg import traduzir, traduzir_estrito

CORE = Path(__file__).resolve().parents[1] / "services" / "queries" / "_core.py"


def test_remove_dbo_e_converte_top_e_bits():
    t = traduzir("SELECT TOP (:lim) a FROM dbo.tb_turno_modelo WHERE bl_ativo = 1 AND m.bl_ativo = 0 ORDER BY a")
    assert "dbo." not in t and "LIMIT :lim" in t
    assert "bl_ativo = TRUE" in t and "m.bl_ativo = FALSE" in t


def test_top_com_parametro_sem_parenteses():
    assert "LIMIT :n" in traduzir("SELECT TOP :n a FROM dbo.t")


def test_output_inserted_vira_returning_sem_prefixo():
    t = traduzir("INSERT INTO dbo.t (a) OUTPUT INSERTED.id_x VALUES (:a)")
    assert "RETURNING id_x" in t and "INSERTED" not in t


def test_parametros_ficam_no_formato_do_sqlalchemy():
    t = traduzir("UPDATE dbo.t SET a = :a WHERE b = :b")
    assert ":a" in t and ":b" in t and "%(" not in t


def test_getdate_vira_hora_local_sem_fuso():
    assert "LOCALTIMESTAMP" in traduzir("SELECT GETDATE() AS agora")
    assert "CURRENT_TIMESTAMP" not in traduzir("SELECT DATEADD(DAY, -7, GETDATE()) AS d")


def test_datediff_minute_conta_fronteiras_com_parenteses_aninhados():
    t = traduzir("SELECT DATEDIFF(MINUTE, COALESCE(a, b), GETDATE()) AS m FROM dbo.t")
    assert "date_trunc('minute'" in t.lower().replace("DATE_TRUNC", "date_trunc") and "BYTEA" not in t


def test_sql_ja_postgres_passa_sem_quebrar():
    sql = "SELECT x::int FROM unnest(CAST(:ids AS int[])) AS x"
    assert "::" in traduzir(sql) or "CAST" in traduzir(sql)


def _sqls_do_core() -> list[str]:
    out = []
    for n in ast.walk(ast.parse(CORE.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            s = n.value
        elif isinstance(n, ast.JoinedStr):
            s = "".join(v.value if isinstance(v, ast.Constant) else "1" for v in n.values)
        else:
            continue
        if re.search(r"\b(SELECT|INSERT INTO|UPDATE\s+dbo|DELETE FROM|MERGE)\b", s) and len(s) > 25:
            out.append(s)
    return out


def test_corpus_do_core_traduz_sem_sobras_de_tsql():
    """Toda query do `_core.py` que o parser entende sai sem `dbo.`, `TOP`, `GETDATE`, `INSERTED.`, `%(x)s`.
    As que não parseiam são fragmentos de f-string montados com preenchimento (não SQL completo)."""
    sqls = _sqls_do_core()
    assert len(sqls) > 150
    ruins, nao_parseou = [], 0
    for s in sqls:
        try:
            t = traduzir_estrito(s)
        except Exception:
            nao_parseou += 1
            continue
        if re.search(r"dbo\.|GETDATE\(|INSERTED\.|%\(\w+\)s|TOP\s*[\d(:]", t, re.I):
            ruins.append(" ".join(t.split())[:140])
    assert not ruins, ruins[:5]
    assert nao_parseou <= 15, nao_parseou


# ── integração ────────────────────────────────────────────────────────────────
_DSN = os.getenv("PG_DSN", "postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp")


@pytest.fixture(scope="module")
def pg():
    eng = sa.create_engine(_DSN)
    try:
        with eng.connect() as c:
            c.execute(sa.text("select 1 from tb_config_producao_teorica limit 1"))
    except Exception:
        pytest.skip("Postgres de dev (alembic_pg) indisponível")
    return eng


def test_merge_upsert_executa_no_postgres(pg):
    sql = traduzir("""MERGE dbo.tb_config_producao_teorica AS tgt
        USING (SELECT :id AS id_ihm, :val AS nu_producao_teorica) AS src ON tgt.id_ihm = src.id_ihm
        WHEN MATCHED THEN UPDATE SET nu_producao_teorica = src.nu_producao_teorica, dt_updated = GETDATE()
        WHEN NOT MATCHED THEN INSERT (id_ihm, nu_producao_teorica) VALUES (src.id_ihm, src.nu_producao_teorica);""")
    with pg.connect() as c:
        c.execute(sa.text(sql), {"id": 987654, "val": 1})
        c.execute(sa.text(sql), {"id": 987654, "val": 2})
        v = c.execute(sa.text("select nu_producao_teorica from tb_config_producao_teorica where id_ihm=987654")).scalar()
        c.rollback()
    assert v == 2


def test_datediff_minute_bate_com_a_semantica_do_sqlserver(pg):
    # 10:59:59 → 11:00:01 cruza UMA fronteira de minuto (T-SQL devolve 1, mesmo com só 2 s decorridos)
    sql = traduzir("SELECT DATEDIFF(MINUTE, :a, :b) AS m")
    from datetime import datetime
    with pg.connect() as c:
        m = c.execute(sa.text(sql), {"a": datetime(2026, 1, 1, 10, 59, 59), "b": datetime(2026, 1, 1, 11, 0, 1)}).scalar()
    assert m == 1
