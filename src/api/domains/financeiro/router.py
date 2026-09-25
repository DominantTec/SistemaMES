from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.domains.custos import service as custos
from api.domains.financeiro import service as svc
from api.domains.nucleo.db import get_db
from api.domains.nucleo.tipos import Num
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/financeiro", tags=["financeiro"])
_ver = [Depends(exige_permissao("financeiro:ver"))]
_ger = Depends(exige_permissao("financeiro:gerenciar"))


class TituloIn(BaseModel):
    tipo: Literal["receber", "pagar"]
    valor: Num = Field(gt=0)
    vencimento: date
    descricao: str = Field(min_length=2)
    pessoa_id: Optional[int] = None
    categoria: Optional[str] = None


class BaixaIn(BaseModel):
    valor: Optional[Num] = Field(default=None, gt=0)
    data: Optional[date] = None
    forma: Optional[str] = None


class TituloOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tipo: str
    pessoa_id: Optional[int]
    descricao: str
    categoria: Optional[str]
    valor: Num
    saldo: Num
    vencimento: date
    status: str
    valor_pago: Num
    pago_em: Optional[date]
    forma_pagamento: Optional[str]
    origem_tipo: Optional[str]
    origem_id: Optional[int]


@router.get("/titulos", response_model=list[TituloOut], dependencies=_ver)
def listar(tipo: Optional[str] = Query(None, pattern="^(receber|pagar)$"), status: Optional[str] = None, vencidos: bool = False,
           pessoa_id: Optional[int] = None, limit: int = Query(200, le=1000), offset: int = 0, s: Session = Depends(get_db)):
    return svc.listar(s, tipo=tipo, status=status, vencidos=vencidos, pessoa_id=pessoa_id, limit=limit, offset=offset)


@router.post("/titulos", response_model=TituloOut, status_code=201)
def criar(body: TituloIn, s: Session = Depends(get_db), u=_ger):
    t = svc.criar(s, **body.model_dump())
    s.flush()
    return t


@router.post("/titulos/{id}/baixar", response_model=TituloOut)
def baixar(id: int, body: BaixaIn, s: Session = Depends(get_db), u=_ger):
    return svc.baixar(s, id, valor=body.valor, data=body.data, forma=body.forma, usuario=u["tx_name"])


@router.post("/titulos/{id}/cancelar", response_model=TituloOut)
def cancelar(id: int, s: Session = Depends(get_db), u=_ger):
    return svc.cancelar(s, id, usuario=u["tx_name"])


@router.get("/resumo", dependencies=_ver)
def resumo(s: Session = Depends(get_db)):
    return svc.resumo(s)


@router.get("/fluxo-caixa", dependencies=_ver)
def fluxo(dias: int = Query(90, ge=1, le=730), passo: int = Query(7, ge=1, le=90), saldo_inicial: Decimal = Decimal(0), s: Session = Depends(get_db)):
    return svc.fluxo_caixa(s, dias=dias, passo=passo, saldo_inicial=saldo_inicial)


@router.get("/custos/ordens", dependencies=_ver)
def custos_ordens(s: Session = Depends(get_db)):
    return custos.ordens(s)


@router.get("/custos/ordens/{id}", dependencies=_ver)
def custo_ordem(id: int, s: Session = Depends(get_db)):
    return custos.custo_ordem(s, id)


@router.get("/margem/pedidos/{id}", dependencies=_ver)
def margem(id: int, s: Session = Depends(get_db)):
    return custos.margem_pedido(s, id)
