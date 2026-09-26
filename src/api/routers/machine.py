import asyncio
from typing import Optional
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from api.services.auth import autenticar_websocket, usuario_atual
from api.modules.permissions import exige_permissao
from api.services.queries import (
    get_machine_timeline, get_machine_detail, get_bausano_periodo,
    get_bausano_zona_curva, get_bausano_zonas_config, get_bausano_serie, get_bausano_producao, set_bausano_zona_config,
)

router = APIRouter(prefix="/api/machines", tags=["machines"])

# Dependência de auth vai em cada rota HTTP, não no router: no router ela também se
# aplicaria às rotas @router.websocket abaixo, e HTTPBearer (dentro de usuario_atual)
# não sabe resolver contra um WebSocket — toda conexão caía com 500 antes de o handler
# rodar (achado ao investigar por que a tela parava de atualizar sozinha, precisando de
# refresh manual: era o WS de detalhe nunca conseguindo conectar). As rotas websocket já
# se autenticam sozinhas via autenticar_websocket() (?token= na URL).
_auth = [Depends(usuario_atual)]

@router.get("/{machine_id}/timeline", dependencies=_auth)
def api_machine_timeline(
    machine_id: int,
    data_inicio: Optional[str] = Query(default=None),
    data_fim: Optional[str] = Query(default=None),
):
    df = get_machine_timeline(machine_id, data_inicio=data_inicio, data_fim=data_fim)
    try:
        return df.to_dict(orient="records")
    except Exception:
        return df

@router.websocket("/ws/{machine_id}/timeline")
async def ws_machine_timeline(websocket: WebSocket, machine_id: int):
    if await autenticar_websocket(websocket) is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            # Query síncrona/pesada roda em thread separada para não travar o event loop.
            df = await asyncio.to_thread(get_machine_timeline, machine_id)
            data = df.to_dict(orient="records") if hasattr(df, "to_dict") else df
            await websocket.send_json({"type": "machine_timeline", "machineId": machine_id, "data": data})
            await asyncio.sleep(1)
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass


@router.get("/{machine_id}/detail", dependencies=_auth)
def api_machine_detail(machine_id: int):
    """Snapshot completo de uma máquina (HTTP)."""
    return get_machine_detail(machine_id)


@router.get("/{machine_id}/bausano/relatorio", dependencies=_auth)
def api_bausano_relatorio(
    machine_id: int,
    data_inicio: Optional[str] = Query(default=None),
    data_fim: Optional[str] = Query(default=None),
):
    """Relatório de período da Extrusora Bausano (zonas/motores/processo/alarmes)."""
    return get_bausano_periodo(machine_id, data_inicio=data_inicio, data_fim=data_fim)


@router.get("/{machine_id}/bausano/zona/{zona}/curva", dependencies=_auth)
def api_bausano_zona_curva(machine_id: int, zona: int, minutos: int = Query(default=15, ge=1, le=180)):
    """Curva recente (PV × tempo) de UMA zona do canhão — gráfico ao clicar na zona."""
    return get_bausano_zona_curva(machine_id, zona, minutos=minutos)


@router.get("/{machine_id}/bausano/serie", dependencies=_auth)
def api_bausano_serie(machine_id: int, minutos: int = Query(default=15, ge=1, le=360),
                      pontos: int = Query(default=90, ge=10, le=300)):
    """Séries de processo (pressão, força, tonelada, corrente, rotação, dosador) numa grade de tempo única."""
    return get_bausano_serie(machine_id, minutos=minutos, pontos=pontos)


@router.get("/{machine_id}/bausano/producao", dependencies=_auth)
def api_bausano_producao(machine_id: int, minutos: int = Query(default=60, ge=5, le=480)):
    """Produção (vazão, kg na janela) e efeito da última alteração de rotação/temperatura/alimentação."""
    return get_bausano_producao(machine_id, minutos=minutos)


@router.get("/{machine_id}/bausano/zonas-config", dependencies=_auth)
def api_bausano_zonas_config(machine_id: int):
    """Setpoint/aviso/parada configurados (visuais) de cada zona da Bausano."""
    return get_bausano_zonas_config(machine_id)


class BausanoZonaConfigUpdate(BaseModel):
    setpoint: Optional[float] = None
    aviso: Optional[float] = None
    parada: Optional[float] = None


@router.put("/{machine_id}/bausano/zonas-config/{zona}",
            dependencies=[Depends(exige_permissao("config:gerenciar"))])
def api_salvar_bausano_zona_config(machine_id: int, zona: int, body: BausanoZonaConfigUpdate):
    """Salva o setpoint/aviso/parada visuais de uma zona (não escreve no CLP)."""
    set_bausano_zona_config(machine_id, zona, body.setpoint, body.aviso, body.parada)
    return {"ok": True}


@router.websocket("/ws/{machine_id}/detail")
async def ws_machine_detail(websocket: WebSocket, machine_id: int):
    """Stream em tempo real de uma máquina (WebSocket — atualiza a cada 2s)."""
    if await autenticar_websocket(websocket) is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            payload = await asyncio.to_thread(get_machine_detail, machine_id)
            await websocket.send_json(payload)
            await asyncio.sleep(2)
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass