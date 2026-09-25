import asyncio
import json
import math

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.routers.health import router as health_router
from api.modules import registry
from api.services.queries import recalcular_turno_ordens_ativas, setup_ghost_data
from api.services.settings import is_enabled
from api.services.db import ensure_telemetry_schema, USA_POSTGRES


class SafeJSONResponse(JSONResponse):
    """JSONResponse que converte NaN/Inf para null antes de serializar."""

    @staticmethod
    def _sanitize(obj):
        if isinstance(obj, dict):
            return {k: SafeJSONResponse._sanitize(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [SafeJSONResponse._sanitize(v) for v in obj]
        if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
            return None
        return obj

    def render(self, content) -> bytes:
        return json.dumps(
            self._sanitize(content),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")


app = FastAPI(title="PCP API", default_response_class=SafeJSONResponse)


async def _background_recalc():
    """Roda recalcular_turno_ordens_ativas a cada 2 s independente de WebSockets abertos."""
    while True:
        try:
            recalcular_turno_ordens_ativas()
        except Exception:
            pass
        await asyncio.sleep(2)


async def _loop_outbox():
    """Despacha os eventos de domínio pendentes (outbox) a cada segundo."""
    from api.domains.nucleo import outbox
    from api.domains.nucleo.db import sessao
    while True:
        try:
            await asyncio.to_thread(lambda: _com_sessao(lambda s: outbox.processar(s)))
        except Exception:
            pass
        await asyncio.sleep(1)


async def _loop_mes():
    """Converte os contadores do chão de fábrica (legado) em apontamentos do ERP."""
    from api.domains.pcp import legado
    while True:
        try:
            await asyncio.to_thread(lambda: _com_sessao(legado.sincronizar_producao))
        except Exception:
            pass
        await asyncio.sleep(5)


async def _loop_webhooks():
    """Envia as entregas de webhook pendentes (com backoff) a cada 5 s."""
    from api.domains.integracoes import service as integ
    while True:
        try:
            await asyncio.to_thread(lambda: _com_sessao(lambda s: integ.entregar_pendentes(s, integ.enviar_http)))
        except Exception:
            pass
        await asyncio.sleep(5)


def _com_sessao(fn):
    from api.domains.nucleo.db import sessao
    with sessao() as s:
        return fn(s)


def _iniciar_tarefas_pcp2():
    from api.domains.pcp.reacoes import registrar_reacoes
    registrar_reacoes()
    from api.domains.financeiro.reacoes import registrar_reacoes as registrar_financeiro
    registrar_financeiro()
    if is_enabled("integracoes"):
        from api.domains.integracoes.service import registrar_reacoes as registrar_webhooks
        registrar_webhooks()
        asyncio.create_task(_loop_webhooks())
    asyncio.create_task(_loop_outbox())
    if is_enabled("pcp"):
        asyncio.create_task(_loop_mes())


@app.on_event("startup")
async def startup():
    try:
        setup_ghost_data()
    except Exception:
        pass
    try:
        ensure_telemetry_schema()
    except Exception:
        pass  # Não bloqueia o boot caso o Postgres/TimescaleDB ainda esteja subindo
    if is_enabled("op"):
        asyncio.create_task(_background_recalc())
    if USA_POSTGRES:
        _iniciar_tarefas_pcp2()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],      # DEV
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# health não é um módulo de negócio (é infraestrutura — o healthcheck do Docker
# bate nele sem sessão), fica fora do registry, sempre incluído.
app.include_router(health_router)

# Os módulos se registram sozinhos, a partir dos manifestos em
# api/modules/manifestos.py: é o registry quem sabe o que existe, resolve a flag
# de cada um contra MODULES, monta o catálogo de permissões e só então registra o
# router — módulo desligado nunca ganha rota (404, não 403) nem permissão.
registry.instalar(app)
