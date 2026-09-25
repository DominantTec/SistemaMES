import asyncio
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from api.services.auth import autenticar_websocket, usuario_atual
from api.services.queries import get_line_detail, get_lines_df

router = APIRouter(prefix="/api/lines", tags=["line-detail"])

# Auth em cada rota HTTP, não no router: dependência no router também tentaria
# resolver contra a rota @router.websocket abaixo, e HTTPBearer (usado por
# usuario_atual) não sabe lidar com WebSocket — toda conexão caía com 500 antes do
# handler rodar, e a tela de linha nunca recebia updates (só refresh manual
# "funcionava" via HTTP). O WS já se autentica sozinho via autenticar_websocket().
_auth = [Depends(usuario_atual)]


@router.get("", dependencies=_auth)
def list_lines():
    """Retorna todas as linhas de produção cadastradas."""
    df = get_lines_df()
    return df.rename(columns={"id_linha_producao": "id", "tx_name": "nome"}).to_dict(orient="records")


@router.get("/{line_id}/detail", dependencies=_auth)
def get_line_detail_route(line_id: int):
    """Snapshot completo de uma linha de produção (HTTP)."""
    return get_line_detail(line_id)


@router.websocket("/{line_id}/ws")
async def ws_line_detail(websocket: WebSocket, line_id: int):
    """Stream em tempo real de uma linha (WebSocket — atualiza a cada 2s)."""
    if await autenticar_websocket(websocket) is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            payload = await asyncio.to_thread(get_line_detail, line_id)
            await websocket.send_json(payload)
            await asyncio.sleep(2)
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass