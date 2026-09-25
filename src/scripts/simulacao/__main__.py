"""python -m scripts.simulacao [--reset] [cenario ...]   (rode de dentro de src/)

--reset recria o banco `pcp_sim` do container pcp-v2-pg e reinicia o container `pcp-sim-api` (sandbox isolado do PCP 2).
"""
from __future__ import annotations

import subprocess
import sys
import time

import requests

from . import base, fabrica
from .base import Cliente, Relatorio
from .contexto import Ctx
from . import cen_suprimentos, cen_producao, cen_concorrencia, cen_comercial, cen_unidades, cen_apoio

CENARIOS = {
    "ciclo": cen_producao.ciclo_completo,
    "compras": cen_suprimentos.compras,
    "estoque": cen_suprimentos.estoque,
    "op": cen_producao.ciclo_de_vida_op,
    "mes": cen_producao.mes_pecas,
    "vendas": cen_comercial.vendas,
    "financeiro": cen_comercial.financeiro,
    "corridas": cen_concorrencia.corridas,
    "unidades": cen_unidades.unidades,
    "qualidade": cen_apoio.qualidade,
    "ativos": cen_apoio.ativos_pessoas,
    "agenda": cen_apoio.agenda_mrp,
    "seguranca": cen_apoio.permissoes,
    "publica": cen_apoio.publica_relatorios,
    "volume": cen_apoio.volume,
}


def resetar() -> None:
    pw = base._senha_pg()
    env = {"PGPASSWORD": pw}
    import os
    e = {**os.environ, **env, "MSYS_NO_PATHCONV": "1"}
    sh = lambda *a: subprocess.run(a, env=e, capture_output=True, text=True)      # noqa: E731
    sh("docker", "stop", "pcp-sim-api")
    for q in ("DROP DATABASE IF EXISTS pcp_sim WITH (FORCE)", "CREATE DATABASE pcp_sim"):
        sh("docker", "exec", "-e", f"PGPASSWORD={pw}", "pcp-v2-pg", "psql", "-U", "pcp", "-d", "postgres", "-c", q)
    sh("docker", "start", "pcp-sim-api")
    for _ in range(90):
        try:
            if requests.get(f"{base.API}/health", timeout=2).ok:
                break
        except Exception:
            pass
        time.sleep(1)
    r = requests.post(f"{base.API}/api/auth/registrar", json={"tx_name": base.USUARIO, "senha": base.SENHA, "tx_role": "gestor"})
    print("reset:", r.status_code)


def main(argv: list[str]) -> int:
    if "--reset" in argv:
        resetar()
    escolhidos = [a for a in argv if not a.startswith("--")] or list(CENARIOS)
    rel = Relatorio()
    c = Cliente(rel).login()
    f = fabrica.montar(c, rel, fabrica.MEDICAO)
    x = Ctx(c, rel, f)
    for nome in escolhidos:
        try:
            CENARIOS[nome](x)
        except Exception as e:                                   # noqa: BLE001
            import traceback
            traceback.print_exc()
            rel.ok(False, f"cenário '{nome}' abortou", repr(e))
    print(f"\n{'=' * 60}\nPASSOU {rel.passou}   FALHOU {rel.falhou}")
    for a in rel.achados:
        print(f" - [{a.severidade}] {a.cenario}: {a.titulo} {a.detalhe}")
    return 1 if rel.falhou else 0


sys.exit(main(sys.argv[1:]))
