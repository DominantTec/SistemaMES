import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from api.services.auth import autenticar_websocket, usuario_atual
from api.modules.permissions import exige_permissao
from api.domains.nucleo.erros import Conflito, NaoEncontrado
from api.services.db import run_query
from api.services.queries import (
    get_os_manutencao,
    create_os_manual,
    iniciar_atendimento_os,
    concluir_os,
    cancelar_os,
    get_manutencao_stats,
    get_manutentores_ihm,
    detectar_os_manutencao_throttled,
)

router = APIRouter(prefix="/api/manutencao", tags=["manutencao"])

# Auth em cada rota HTTP, não no router: dependência no router também tentaria
# resolver contra a rota @router.websocket abaixo, e HTTPBearer (usado por
# usuario_atual) não sabe lidar com WebSocket — toda conexão caía com 500 antes do
# handler rodar, e a tela de manutenção nunca recebia updates (só refresh manual
# "funcionava" via HTTP). O WS já se autentica sozinho via autenticar_websocket().
_auth = [Depends(usuario_atual)]


class CreateOSBody(BaseModel):
    id_ihm: int
    nome_ihm: Optional[str] = ""
    id_linha: Optional[int] = None
    nome_linha: Optional[str] = ""
    motivo_abertura: Optional[str] = "Chamado manual"
    manutentor: Optional[str] = ""


class IniciarBody(BaseModel):
    manutentor: Optional[str] = ""


class ConcluirBody(BaseModel):
    problema: Optional[str] = ""
    solucao: Optional[str] = ""
    manutentor: Optional[str] = ""


class CancelarBody(BaseModel):
    motivo: Optional[str] = ""


@router.get("", dependencies=_auth)
def list_os(
    status:     Optional[str] = None,
    linha_id:   Optional[int] = None,
    maquina_id: Optional[int] = None,
    limite:     int = 200,
):
    return get_os_manutencao(status=status, linha_id=linha_id,
                              maquina_id=maquina_id, limite=limite)


@router.get("/stats", dependencies=_auth)
def manutencao_stats():
    return get_manutencao_stats()


@router.get("/manutentores/{ihm_id}", dependencies=_auth)
def manutentores(ihm_id: int):
    return get_manutentores_ihm(ihm_id)


@router.post("", dependencies=[Depends(exige_permissao("manutencao:gerenciar"))])
def create_os(body: CreateOSBody):
    if run_query("SELECT id_ihm FROM tb_ihm WHERE id_ihm = :i", {"i": body.id_ihm}).empty:
        raise NaoEncontrado(f"Máquina {body.id_ihm} não encontrada")
    id_os = create_os_manual(body.model_dump())
    return {"id_os": id_os, "ok": True}


@router.patch("/{os_id}/iniciar", dependencies=[Depends(exige_permissao("manutencao:gerenciar"))])
def iniciar(os_id: int, body: IniciarBody):
    if not iniciar_atendimento_os(os_id, body.manutentor or ""):
        raise Conflito("OS inexistente ou não está aberta (só OS aberta pode iniciar)")
    return {"ok": True}


@router.patch("/{os_id}/concluir", dependencies=[Depends(exige_permissao("manutencao:gerenciar"))])
def concluir(os_id: int, body: ConcluirBody):
    if not concluir_os(os_id, body.problema or "", body.solucao or "", body.manutentor or ""):
        raise Conflito("OS inexistente ou já encerrada (só OS aberta/em andamento conclui)")
    return {"ok": True}


@router.patch("/{os_id}/cancelar", dependencies=[Depends(exige_permissao("manutencao:gerenciar"))])
def cancelar(os_id: int, body: CancelarBody):
    if not cancelar_os(os_id, body.motivo or ""):
        raise Conflito("OS inexistente ou já encerrada (só OS aberta/em andamento cancela)")
    return {"ok": True}


@router.websocket("/ws")
async def manutencao_ws(websocket: WebSocket):
    if await autenticar_websocket(websocket) is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            detectar_os_manutencao_throttled()
            data = {
                "os_list": get_os_manutencao(limite=200),
                "stats":   get_manutencao_stats(),
            }
            await websocket.send_json(data)
            await asyncio.sleep(4)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
