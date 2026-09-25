"""Contratos congelados do Twin (PCP 2.0, Fase 0).

Durante a migração do MES (SQL Server -> Postgres, fatiamento de `_core.py`) o Twin não pode quebrar.
Estes testes fixam (1) a tabela de rotas `/api/twin/*`, (2) os símbolos internos que o Twin importa e
(3) as permissões do módulo. Não precisam de banco: só importam módulos.

Rodar:  cd src && python -m pytest api/tests/test_contratos_congelados.py
"""
import inspect

# (o import circular registry <-> manifestos <-> routers foi resolvido com imports tardios; a ordem não importa mais)
from api.modules import registry
from api.routers import twin as twin_router

ROTAS_TWIN = {
    ("DELETE", "/api/twin/{machine_id}/calibrar"),
    ("GET", "/api/twin/{machine_id}/estado"),
    ("GET", "/api/twin/{machine_id}/previsao"),
    ("GET", "/api/twin/{machine_id}/saude"),
    ("POST", "/api/twin/{machine_id}/aplicar"),
    ("POST", "/api/twin/{machine_id}/calibrar"),
    ("POST", "/api/twin/{machine_id}/comando"),
    ("POST", "/api/twin/{machine_id}/otimizar"),
    ("POST", "/api/twin/{machine_id}/simular"),
    ("WS", "/api/twin/ws/{machine_id}"),
}


def test_rotas_do_twin_nao_mudam():
    got = set()
    for r in twin_router.router.routes:
        for m in (getattr(r, "methods", None) or ["WS"]):
            got.add((m, r.path))
    assert got == ROTAS_TWIN


def test_shims_de_dados_que_o_twin_importa_continuam_existindo():
    """Ao fatiar `_core.py` / trocar o engine, estes 3 símbolos viram shims — nunca somem
    até o Twin ganhar camada de dados própria (Fase 1)."""
    from api.services import db
    from api.services.queries import _core
    from api.services.twin import comandos, telemetria

    assert callable(db.run_query)
    assert callable(db.run_query_telemetria)
    assert callable(_core.get_bausano_snapshot)
    assert telemetria.get_bausano_snapshot is _core.get_bausano_snapshot
    assert comandos.run_query is db.run_query
    assert telemetria.run_query is db.run_query
    assert telemetria.run_query_telemetria is db.run_query_telemetria


def test_assinatura_do_snapshot_bausano():
    from api.services.queries._core import get_bausano_snapshot
    params = list(inspect.signature(get_bausano_snapshot).parameters)
    assert params == ["machine_id", "com_alarmes"]


def test_funcoes_publicas_do_twin_service():
    from api.services.twin import telemetria as tw
    for nome in ("estado", "simular_cenario", "otimizar_cenario", "previsao", "saude",
                 "calibrar", "limpar_calibracao"):
        assert callable(getattr(tw, nome)), nome


def test_permissoes_do_modulo_twin():
    from fastapi import FastAPI

    modulo = next(m for m in registry.MODULOS if m.nome == "twin")
    assert set(modulo.permissoes) == {"twin:ver", "twin:gerenciar"}

    app = FastAPI()
    registry.instalar(app)      # monta o catálogo de permissões e registra os routers
    # o router do twin chega ao app com as mesmas rotas
    montadas = {r.path for r in app.routes if r.path.startswith("/api/twin")}
    assert montadas == {p for _, p in ROTAS_TWIN}
    # operador só vê; gerenciar (calibrar/aplicar no CLP) exige perfil acima
    operador = registry.permissoes_do_papel("operador")
    assert "twin:ver" in operador and "twin:gerenciar" not in operador
    assert "twin:gerenciar" in registry.permissoes_do_papel("gestor")
