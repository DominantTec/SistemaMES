from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.domains.comercial import service as svc
from api.domains.nucleo import auditoria
from api.domains.nucleo.db import get_db
from api.domains.nucleo.tipos import Num
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/comercial", tags=["comercial"])
_ver = [Depends(exige_permissao("comercial:ver"))]
_ger = Depends(exige_permissao("comercial:gerenciar"))


class ItemPedidoIn(BaseModel):
    item_id: int
    quantidade: Num = Field(gt=0)
    preco_unitario: Optional[Num] = Field(default=None, ge=0, description="omitido = preço de venda do cadastro")
    desconto_pct: Num = Field(default=Decimal(0), ge=0, le=100)
    entrega: Optional[date] = None


class PedidoVendaIn(BaseModel):
    cliente_id: int
    itens: list[ItemPedidoIn] = Field(min_length=1)
    entrega_prometida: Optional[date] = None
    condicao_pagamento_dias: Optional[int] = Field(default=None, ge=0)
    observacoes: Optional[str] = None


class PedidoVendaUpdate(BaseModel):
    itens: Optional[list[ItemPedidoIn]] = None
    entrega_prometida: Optional[date] = None
    observacoes: Optional[str] = None


class ItemPedidoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    linha: int
    item_id: int
    quantidade: Num
    preco_unitario: Num
    desconto_pct: Num
    quantidade_atendida: Num
    pendente: Num
    subtotal: Num
    entrega: Optional[date]


class PedidoVendaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    numero: str
    cliente_id: int
    status: str
    emissao: date
    entrega_prometida: Optional[date]
    condicao_pagamento_dias: int
    observacoes: Optional[str]
    total: Num
    itens: list[ItemPedidoOut]


class ExpedicaoIn(BaseModel):
    linhas: list[dict] = Field(min_length=1, description="[{linha, quantidade}]")


def _dump(body: PedidoVendaIn | PedidoVendaUpdate):
    d = body.model_dump()
    return d


@router.get("/pedidos", response_model=list[PedidoVendaOut], dependencies=_ver)
def listar(status: Optional[str] = None, cliente_id: Optional[int] = None, q: Optional[str] = None,
           limit: int = Query(100, le=500), offset: int = 0, s: Session = Depends(get_db)):
    return svc.listar(s, status=status, cliente_id=cliente_id, q=q, limit=limit, offset=offset)


@router.get("/pedidos/{id}", response_model=PedidoVendaOut, dependencies=_ver)
def obter(id: int, s: Session = Depends(get_db)):
    return svc.obter(s, id)


@router.post("/pedidos", response_model=PedidoVendaOut, status_code=201)
def criar(body: PedidoVendaIn, s: Session = Depends(get_db), u=_ger):
    p = svc.criar(s, **_dump(body))
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="pedido_venda", entidade_id=p.id, detalhes={"numero": p.numero})
    return p


@router.put("/pedidos/{id}", response_model=PedidoVendaOut)
def atualizar(id: int, body: PedidoVendaUpdate, s: Session = Depends(get_db), u=_ger):
    p = svc.atualizar(s, id, **_dump(body))
    auditoria.registrar(s, usuario=u["tx_name"], acao="atualizar", entidade="pedido_venda", entidade_id=id)
    return p


@router.post("/pedidos/{id}/aprovar", response_model=PedidoVendaOut)
def aprovar(id: int, s: Session = Depends(get_db), u=_ger):
    p = svc.aprovar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="aprovar", entidade="pedido_venda", entidade_id=id)
    return p


@router.post("/pedidos/{id}/cancelar", response_model=PedidoVendaOut)
def cancelar(id: int, s: Session = Depends(get_db), u=_ger):
    p = svc.cancelar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="cancelar", entidade="pedido_venda", entidade_id=id)
    return p


@router.post("/pedidos/{id}/expedir", response_model=PedidoVendaOut)
def expedir(id: int, body: ExpedicaoIn, s: Session = Depends(get_db), u=_ger):
    p = svc.expedir(s, id, body.linhas, usuario=u["tx_name"])
    auditoria.registrar(s, usuario=u["tx_name"], acao="expedir", entidade="pedido_venda", entidade_id=id, detalhes={"linhas": body.linhas})
    return p
