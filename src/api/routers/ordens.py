import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from api.services.auth import autenticar_websocket, usuario_atual
from api.modules.permissions import exige_permissao
from api.services.queries import (
    get_all_ordens,
    proximo_numero_op,
    create_ordem,
    update_ordem_status,
    delete_ordem,
    calcular_metas_op,
    recalcular_turno_ordens_ativas,
    ConflictError,
    STATUSES_VALIDOS,
    get_op_fluxo,
    save_op_distribuicao,
)

router = APIRouter(prefix="/api/ordens", tags=["ordens"])

# Auth em cada rota HTTP, não no router: dependência no router também tentaria
# resolver contra a rota @router.websocket abaixo, e HTTPBearer (usado por
# usuario_atual) não sabe lidar com WebSocket — toda conexão caía com 500 antes do
# handler rodar, e a tela de ordens nunca recebia updates (só refresh manual
# "funcionava" via HTTP). O WS já se autentica sozinho via autenticar_websocket().
_auth = [Depends(usuario_atual)]


class CreateOrdemBody(BaseModel):
    numero_op: str
    linha_id: int
    peca: str
    peca_id: int = None
    quantidade: int
    prioridade: int = 0
    observacoes: str = ""


class UpdateStatusBody(BaseModel):
    status: str  # 'fila' | 'em_producao' | 'finalizado' | 'cancelado'


@router.get("", dependencies=_auth)
def list_ordens():
    return get_all_ordens()


@router.get("/proximo-numero", dependencies=_auth)
def next_number():
    return {"numero": proximo_numero_op()}


@router.get("/preview-metas", dependencies=_auth)
def preview_metas(linha_id: int, quantidade: int, peca_id: int = None):
    """Retorna a distribuição de metas por turno para uma OP a ser criada."""
    return calcular_metas_op(linha_id, quantidade, peca_id)


@router.post("", dependencies=[Depends(exige_permissao("ordens:gerenciar"))])
def create_ordem_endpoint(body: CreateOrdemBody):
    id_ordem = create_ordem(
        body.numero_op, body.linha_id, body.peca,
        body.quantidade,
        body.prioridade, body.observacoes,
        body.peca_id,
    )
    return {"id": id_ordem, "ok": True}


@router.patch("/{ordem_id}/status", dependencies=[Depends(exige_permissao("ordens:gerenciar"))])
def update_status(ordem_id: int, body: UpdateStatusBody):
    if body.status not in STATUSES_VALIDOS:
        raise HTTPException(status_code=400, detail=f"Status inválido: {body.status}")
    try:
        return update_ordem_status(ordem_id, body.status)
    except ConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{ordem_id}", dependencies=[Depends(exige_permissao("ordens:gerenciar"))])
def delete_ordem_endpoint(ordem_id: int):
    return delete_ordem(ordem_id)


class DistribuicaoEntry(BaseModel):
    id_ihm: int
    tipo_maquina: str
    percentual: float


@router.get("/{ordem_id}/fluxo", dependencies=_auth)
def get_fluxo(ordem_id: int):
    """Retorna os dados do fluxograma de produção de uma OP."""
    result = get_op_fluxo(ordem_id)
    if not result:
        raise HTTPException(status_code=404, detail="OP não encontrada")
    return result


@router.put("/{ordem_id}/distribuicao", dependencies=[Depends(exige_permissao("ordens:gerenciar"))])
def save_distribuicao(ordem_id: int, body: list[DistribuicaoEntry]):
    """Salva a distribuição de produção entre máquinas do mesmo tipo para uma OP."""
    save_op_distribuicao(ordem_id, [e.model_dump() for e in body])
    return {"ok": True}


@router.websocket("/ws")
async def ordens_ws(websocket: WebSocket):
    if await autenticar_websocket(websocket) is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            try:
                recalcular_turno_ordens_ativas()
                data = get_all_ordens()
                await websocket.send_text(json.dumps(data, default=str))
            except WebSocketDisconnect:
                return
            except Exception:
                # Erro de DB — mantém conexão viva, tenta de novo no próximo tick
                pass
            await asyncio.sleep(2)
    except Exception:
        pass
