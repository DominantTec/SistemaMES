"""Ponte T-SQL → PostgreSQL (PCP 2.0, Fase 1).

Enquanto `_core.py` não é fatiado em domínios (cada um com SQL nativo de Postgres), as ~230 queries
escritas em T-SQL rodam no Postgres traduzidas aqui, em tempo de execução, com cache.
É uma ponte, não o destino: cada domínio migrado deixa de passar por esta camada.

Estratégia: pré-ajustes de regex para o que o parser não resolve com a semântica certa
(`dbo.`, bits, `TOP :n`, `DATEDIFF(MINUTE…)`), `sqlglot` para o resto (TOP→LIMIT, OUTPUT INSERTED→RETURNING,
DATEADD, CROSS APPLY→LATERAL, GETDATE…), e pós-ajustes para adaptar ao driver e ao fuso "hora local ingênua".
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache

import sqlglot
from sqlglot import exp

log = logging.getLogger("pcp.dialeto")
logging.getLogger("sqlglot").setLevel(logging.ERROR)   # avisos de "OPTION (MAXRECURSION)" etc. são esperados

_RE_DBO = re.compile(r"\bdbo\.", re.I)
_RE_TOP_PARAM = re.compile(r"\bTOP\s+(:\w+)", re.I)
_RE_PARAM = re.compile(r"%\((\w+)\)s")
_RE_INSERTED = re.compile(r"\bINSERTED\.", re.I)
_RE_CURRENT_TS = re.compile(r"\bCURRENT_TIMESTAMP\b")
_RE_DATEDIFF_MIN =re.compile(r"\bDATEDIFF\s*\(\s*MINUTE\s*,", re.I)


def _args_ate_fechar(s: str, i: int) -> tuple[list[str], int]:
    """Lê argumentos separados por vírgula (respeitando parênteses/aspas) a partir de `i`, logo após
    o '(' de abertura. Devolve (argumentos, índice logo após o ')' de fechamento)."""
    args, prof, ini, aspas = [], 1, i, False
    while i < len(s):
        c = s[i]
        if aspas:
            aspas = c != "'"
        elif c == "'":
            aspas = True
        elif c == "(":
            prof += 1
        elif c == ")":
            prof -= 1
            if prof == 0:
                args.append(s[ini:i].strip())
                return args, i + 1
        elif c == "," and prof == 1:
            args.append(s[ini:i].strip())
            ini = i + 1
        i += 1
    raise ValueError("parênteses desbalanceados em DATEDIFF")


def _datediff_minute(sql: str) -> str:
    """`DATEDIFF(MINUTE, a, b)` do T-SQL conta FRONTEIRAS de minuto cruzadas (não minutos decorridos):
    trunca os dois lados ao minuto antes de subtrair. Reproduz isso exatamente."""
    while (m := _RE_DATEDIFF_MIN.search(sql)):
        args, fim = _args_ate_fechar(sql, m.end())
        if len(args) != 2:
            raise ValueError(f"DATEDIFF(MINUTE …) inesperado: {sql[m.start():fim]}")
        a, b = args
        novo = (f"CAST(EXTRACT(EPOCH FROM (date_trunc('minute', CAST({b} AS DATETIME2)) - "
                f"date_trunc('minute', CAST({a} AS DATETIME2)))) / 60 AS INTEGER)")
        sql = sql[:m.start()] + novo + sql[fim:]
    return sql


def _eh_coluna_bit(nome: str) -> bool:
    return nome.lower().startswith(("bl_", "fl_"))


def _para_booleano(no: exp.Expression) -> exp.Expression | None:
    """Substituto de um valor ao lado de uma coluna BIT: literal 0/1 → FALSE/TRUE; parâmetro → CAST(CAST(:p AS INT) AS BOOLEAN)
    (o app manda 0/1 ou True/False; o int passa pelos dois casos)."""
    if isinstance(no, exp.Literal) and not no.is_string and no.name in ("0", "1"):
        return exp.Boolean(this=no.name == "1")
    if isinstance(no, exp.Placeholder):
        return exp.cast(exp.cast(no.copy(), "int"), "boolean")
    return None


def _bits_para_boolean(arvore: exp.Expression) -> None:
    """Colunas BIT do SQL Server (bl_*/fl_*) viram BOOLEAN no Postgres: literais e parâmetros ao lado delas são adaptados
    (`bl_ativo = 1`, `SET fl_ativo = :a`, `INSERT … (bl_ativo) VALUES (1)`)."""
    for no in list(arvore.find_all(exp.EQ, exp.NEQ)):
        col, val = no.this, no.expression
        if isinstance(col, exp.Column) and _eh_coluna_bit(col.name) and (novo := _para_booleano(val)) is not None:
            val.replace(novo)
    for ins in arvore.find_all(exp.Insert):
        alvo, valores = ins.this, ins.args.get("expression")
        if isinstance(alvo, exp.Schema) and isinstance(valores, exp.Values):
            cols = [c.name for c in alvo.expressions]
            for tupla in valores.expressions:
                for col, val in zip(cols, tupla.expressions):
                    if _eh_coluna_bit(col) and (novo := _para_booleano(val)) is not None:
                        val.replace(novo)


def _cte_recursiva(arvore: exp.Expression) -> None:
    """T-SQL não exige a palavra RECURSIVE; o Postgres exige quando a CTE se referencia."""
    for w in arvore.find_all(exp.With):
        for cte in w.expressions:
            alias = cte.alias
            if alias and any(t.name == alias for t in cte.this.find_all(exp.Table)):
                w.set("recursive", True)


_RE_IF_NOT_EXISTS = re.compile(r"^\s*IF\s+NOT\s+EXISTS\s*\(", re.I)
_RE_INSERT_VALUES = re.compile(r"^(INSERT\s+INTO\s+[\w.]+\s*\([^)]*\))\s*VALUES\s*\((.*)\)\s*$", re.I | re.S)


def _if_not_exists(sql: str) -> str:
    """`IF NOT EXISTS (<consulta>) INSERT INTO t (cols) VALUES (v…)` (T-SQL) →
    `INSERT INTO t (cols) SELECT v… WHERE NOT EXISTS (<consulta>)`."""
    m = _RE_IF_NOT_EXISTS.match(sql)
    if not m:
        return sql
    prof, i = 1, m.end()
    while i < len(sql) and prof:
        prof += (sql[i] == "(") - (sql[i] == ")")
        i += 1
    consulta, resto = sql[m.end():i - 1], sql[i:].strip().rstrip(";").strip()
    ins = _RE_INSERT_VALUES.match(resto)
    if not ins:
        raise ValueError("IF NOT EXISTS só é suportado antes de INSERT … VALUES")
    return f"{ins.group(1)} SELECT {ins.group(2)} WHERE NOT EXISTS ({consulta})"


def traduzir_estrito(sql: str) -> str:
    """T-SQL → Postgres; levanta se o parser não entender o SQL."""
    s = _if_not_exists(_RE_DBO.sub("", sql))
    s = _RE_TOP_PARAM.sub(lambda m: f"TOP ({m.group(1)})", s)
    s = _datediff_minute(s)
    arvores = [a for a in sqlglot.parse(s, read="tsql") if a is not None]
    if len(arvores) != 1:
        raise ValueError("mais de uma instrução")
    _bits_para_boolean(arvores[0])
    _cte_recursiva(arvores[0])
    t = arvores[0].sql(dialect="postgres")
    if not t.strip() or re.match(r"\s*IF", t, re.I):
        raise ValueError("tradução vazia/incompleta (bloco T-SQL não suportado)")
    t = _RE_PARAM.sub(lambda m: f":{m.group(1)}", t)
    t = _RE_INSERTED.sub("", t)
    # `GETDATE()` é hora local sem fuso; as colunas são TIMESTAMP sem fuso → LOCALTIMESTAMP.
    return _RE_CURRENT_TS.sub("LOCALTIMESTAMP", t)


@lru_cache(maxsize=2048)
def traduzir(sql: str) -> str:
    """Tradução com cache. Se o parser falhar, devolve o SQL original (pode já ser Postgres) e registra."""
    try:
        return traduzir_estrito(sql)
    except Exception as e:  # noqa: BLE001
        log.warning("ponte T-SQL→PG não traduziu (%s); executando o SQL como está: %.120s", str(e)[:80], " ".join(sql.split()))
        return sql
