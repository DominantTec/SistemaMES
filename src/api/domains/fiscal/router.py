from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.domains.fiscal import service as svc
from api.domains.nucleo.db import get_db
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/fiscal", tags=["fiscal"])
_ver = [Depends(exige_permissao("fiscal:ver"))]
_ger = Depends(exige_permissao("fiscal:gerenciar"))


class CancelarIn(BaseModel):
    justificativa: str = Field(min_length=15)


def _n(n) -> dict:
    return {"id": n.id, "tipo": n.tipo, "pedido_venda_id": n.pedido_venda_id, "cliente_id": n.cliente_id, "valor_total": float(n.valor_total), "itens": n.itens, "status": n.status,
            "ambiente": n.ambiente, "numero": n.numero, "serie": n.serie, "chave_acesso": n.chave_acesso, "protocolo": n.protocolo, "mensagem": n.mensagem,
            "provedor": n.provedor, "emitida_em": n.emitida_em, "criado_em": n.criado_em}


@router.get("/notas", dependencies=_ver)
def notas(status: Optional[str] = None, limit: int = Query(100, le=500), s: Session = Depends(get_db)):
    return [_n(n) for n in svc.listar(s, status, limit)]


@router.post("/pedidos/{pedido_id}/preparar", status_code=201)
def preparar(pedido_id: int, s: Session = Depends(get_db), u=_ger):
    return _n(svc.preparar_do_pedido(s, pedido_id))


@router.post("/notas/{id}/emitir")
def emitir(id: int, s: Session = Depends(get_db), u=_ger):
    return _n(svc.emitir(s, id, u["tx_name"]))


@router.post("/notas/{id}/cancelar")
def cancelar(id: int, body: CancelarIn, s: Session = Depends(get_db), u=_ger):
    return _n(svc.cancelar(s, id, u["tx_name"], body.justificativa))
