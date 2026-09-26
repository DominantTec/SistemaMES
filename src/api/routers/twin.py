"""Gêmeo digital: estado ao vivo, simulação de cenários (what-if), previsão, saúde,
otimização e calibração. A lógica mora em `api/services/twin/`; aqui só HTTP/WebSocket."""
import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from api.modules import registry
from api.modules.permissions import exige_permissao
from api.services.auth import autenticar_websocket
from api.services.twin import comandos, telemetria as tw

router = APIRouter(prefix="/api/twin", tags=["twin"])

# Autenticação em cada rota HTTP (não no router): o WebSocket se autentica sozinho via ?token=
# (mesma razão explicada em routers/machine.py).
_ver = [Depends(exige_permissao("twin:ver"))]
_gerenciar = [Depends(exige_permissao("twin:gerenciar"))]


class Cenario(BaseModel):
    rpm_pct: float = Field(100.0, ge=20.0, le=150.0, description="% da rotação nominal das roscas")
    offset_c: float = Field(0.0, ge=-30.0, le=30.0, description="°C somados ao setpoint das zonas")
    motores_ativos: Optional[int] = Field(None, ge=0, le=4)
    horizonte_min: float = Field(30.0, ge=1.0, le=240.0)
    partida: bool = Field(False, description="simular como se a máquina fosse ligada agora")
    offset_ferramenta_c: float = Field(0.0, ge=-30.0, le=30.0, description="°C EXTRAS nas zonas da ferramenta (11..18)")
    alimentacao_pct: float = Field(100.0, ge=20.0, le=100.0, description="% de alimentação entregue pelo dosador")
    viscosidade_pct: float = Field(100.0, ge=70.0, le=130.0, description="viscosidade do material vs. o de projeto (só simulação)")


def _chamar(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.get("/{machine_id}/estado", dependencies=_ver)
def api_estado(machine_id: int):
    """Payload leve (mesma forma de `data.bausano` do /detail) — atualização a cada 1 s no WS."""
    return tw.estado(machine_id)


@router.post("/{machine_id}/simular", dependencies=_ver)
def api_simular(machine_id: int, body: Cenario):
    """What-if: integra o modelo a partir do estado atual e devolve frames + resumo do cenário."""
    return _chamar(tw.simular_cenario, machine_id, rpm_pct=body.rpm_pct, offset_c=body.offset_c,
                   motores_ativos=body.motores_ativos, horizonte_min=body.horizonte_min, partida=body.partida,
                   offset_ferramenta_c=body.offset_ferramenta_c, alimentacao_pct=body.alimentacao_pct,
                   viscosidade_pct=body.viscosidade_pct)


@router.post("/{machine_id}/otimizar", dependencies=_ver)
def api_otimizar(machine_id: int, motores_ativos: Optional[int] = Query(default=None, ge=0, le=4)):
    """Recomendação prescritiva: ajuste que maximiza vazão respeitando pressão, corrente e temperatura."""
    return _chamar(tw.otimizar_cenario, machine_id, motores_ativos)


@router.get("/{machine_id}/previsao", dependencies=_ver)
def api_previsao(machine_id: int, janela_min: int = Query(default=15, ge=5, le=120)):
    """Tendência e tempo estimado até o limite (pressão da cabeça, corrente dos motores)."""
    return _chamar(tw.previsao, machine_id, janela_min)


@router.get("/{machine_id}/saude", dependencies=_ver)
def api_saude(machine_id: int, janela_min: int = Query(default=15, ge=5, le=120)):
    """Índice de saúde por peça (resíduo do modelo + comparação entre pares)."""
    return _chamar(tw.saude, machine_id, janela_min)


@router.post("/{machine_id}/calibrar", dependencies=_gerenciar)
def api_calibrar(machine_id: int, horas: float = Query(default=6.0, ge=0.1, le=72.0)):
    """Reajusta os parâmetros do modelo ao histórico recente da máquina."""
    return _chamar(tw.calibrar, machine_id, horas)


@router.delete("/{machine_id}/calibrar", dependencies=_gerenciar)
def api_limpar_calibracao(machine_id: int):
    tw.limpar_calibracao(machine_id)
    return {"ok": True}


class ComandoBody(BaseModel):
    acao: str
    arg: Optional[float] = None


class AplicarBody(BaseModel):
    rpm_pct: float = Field(..., ge=20.0, le=150.0)
    offset_c: float = Field(0.0, ge=-30.0, le=30.0)
    offset_ferramenta_c: float = Field(0.0, ge=-30.0, le=30.0)
    alimentacao_pct: float = Field(100.0, ge=20.0, le=100.0)


@router.post("/{machine_id}/comando")
def api_comando(machine_id: int, body: ComandoBody, usuario=Depends(exige_permissao("twin:gerenciar"))):
    """Ação de operação/demonstração no CLP (via Coletor). Demonstração só em máquina virtual."""
    try:
        r = comandos.executar(machine_id, body.acao, body.arg)
    except comandos.ComandoInvalido as e:
        raise HTTPException(400, str(e))
    print(f"[twin] {usuario['tx_name']} -> máquina {machine_id}: {body.acao} {body.arg}")
    return r


@router.post("/{machine_id}/aplicar")
def api_aplicar(machine_id: int, body: AplicarBody, usuario=Depends(exige_permissao("twin:gerenciar"))):
    """Aplica no processo o cenário recomendado (rotação + ajuste de setpoint)."""
    try:
        r = comandos.aplicar(machine_id, body.rpm_pct, body.offset_c, body.offset_ferramenta_c, body.alimentacao_pct)
    except comandos.ComandoInvalido as e:
        raise HTTPException(400, str(e))
    print(f"[twin] {usuario['tx_name']} APLICOU na máquina {machine_id}: rpm {body.rpm_pct}% offset {body.offset_c} °C "
          f"ferramenta {body.offset_ferramenta_c:+g} °C alimentação {body.alimentacao_pct}%")
    return r


@router.websocket("/ws/{machine_id}")
async def ws_twin(websocket: WebSocket, machine_id: int):
    """Stream do estado do twin a cada 1 s (leve; substitui o /ws/detail, que leva ~10 s)."""
    usuario = await autenticar_websocket(websocket)
    if usuario is None or "twin:ver" not in registry.permissoes_do_papel(usuario["tx_role"]):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        ihm = await asyncio.to_thread(tw._ihm, machine_id)
        while True:
            payload = await asyncio.to_thread(tw.estado, machine_id, ihm)
            await websocket.send_json(payload)
            await asyncio.sleep(1)
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass
