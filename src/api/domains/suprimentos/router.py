from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.domains.nucleo import auditoria
from api.domains.nucleo.db import get_db
from api.domains.nucleo.tipos import Num
from api.domains.suprimentos import service as svc
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/suprimentos", tags=["suprimentos"])
_ver = [Depends(exige_permissao("suprimentos:ver"))]
_ger = Depends(exige_permissao("suprimentos:gerenciar"))


class ItemCompraIn(BaseModel):
    item_id: int
    quantidade: Num = Field(gt=0)
    preco_unitario: Optional[Num] = Field(default=None, ge=0, description="omitido = custo padrão do item")
    previsao: Optional[date] = None


class PedidoCompraIn(BaseModel):
    fornecedor_id: int
    itens: list[ItemCompraIn] = Field(min_length=1)
    previsao_entrega: Optional[date] = None
    observacoes: Optional[str] = None


class PedidoCompraUpdate(BaseModel):
    itens: Optional[list[ItemCompraIn]] = None
    previsao_entrega: Optional[date] = None
    observacoes: Optional[str] = None


class ItemCompraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    linha: int
    item_id: int
    quantidade: Num
    preco_unitario: Num
    quantidade_recebida: Num
    pendente: Num
    subtotal: Num
    previsao: Optional[date]


class PedidoCompraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    numero: str
    fornecedor_id: int
    status: str
    emissao: date
    previsao_entrega: Optional[date]
    observacoes: Optional[str]
    total: Num
    itens: list[ItemCompraOut]


class LinhaRecebimento(BaseModel):
    linha: int
    quantidade: Num = Field(gt=0)
    lote_codigo: Optional[str] = None
    validade: Optional[date] = None
    deposito_id: Optional[int] = None


class RecebimentoIn(BaseModel):
    linhas: list[LinhaRecebimento] = Field(min_length=1)
    nota_fiscal: Optional[str] = None
    observacao: Optional[str] = None


@router.get("/pedidos", response_model=list[PedidoCompraOut], dependencies=_ver)
def listar(status: Optional[str] = None, fornecedor_id: Optional[int] = None, limit: int = Query(100, le=500), offset: int = 0,
           s: Session = Depends(get_db)):
    return svc.listar(s, status=status, fornecedor_id=fornecedor_id, limit=limit, offset=offset)


@router.get("/pedidos/{id}", response_model=PedidoCompraOut, dependencies=_ver)
def obter(id: int, s: Session = Depends(get_db)):
    return svc.obter(s, id)


@router.post("/pedidos", response_model=PedidoCompraOut, status_code=201)
def criar(body: PedidoCompraIn, s: Session = Depends(get_db), u=_ger):
    p = svc.criar(s, **body.model_dump())
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="pedido_compra", entidade_id=p.id, detalhes={"numero": p.numero})
    return p


@router.put("/pedidos/{id}", response_model=PedidoCompraOut)
def atualizar(id: int, body: PedidoCompraUpdate, s: Session = Depends(get_db), u=_ger):
    p = svc.atualizar(s, id, **body.model_dump())
    auditoria.registrar(s, usuario=u["tx_name"], acao="atualizar", entidade="pedido_compra", entidade_id=id)
    return p


@router.post("/pedidos/{id}/enviar", response_model=PedidoCompraOut)
def enviar(id: int, s: Session = Depends(get_db), u=_ger):
    p = svc.enviar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="enviar", entidade="pedido_compra", entidade_id=id)
    return p


@router.post("/pedidos/{id}/cancelar", response_model=PedidoCompraOut)
def cancelar(id: int, s: Session = Depends(get_db), u=_ger):
    p = svc.cancelar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="cancelar", entidade="pedido_compra", entidade_id=id)
    return p


@router.post("/pedidos/{id}/receber", status_code=201)
def receber(id: int, body: RecebimentoIn, s: Session = Depends(get_db), u=_ger):
    rec = svc.receber(s, id, [l.model_dump() for l in body.linhas], nota_fiscal=body.nota_fiscal, usuario=u["tx_name"],
                      observacao=body.observacao)
    auditoria.registrar(s, usuario=u["tx_name"], acao="receber", entidade="pedido_compra", entidade_id=id,
                        detalhes={"recebimento_id": rec.id, "nota_fiscal": body.nota_fiscal})
    return {"recebimento_id": rec.id, "pedido": svc.obter(s, id).status}
