from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.cadastros.schemas import ItemOut
from api.domains.estoque import service as svc
from api.domains.estoque.models import Deposito, Lote
from api.domains.nucleo import auditoria
from api.domains.nucleo.db import SessaoDB
from api.domains.nucleo.tipos import Num
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/estoque", tags=["estoque"])
_ver = [Depends(exige_permissao("estoque:ver"))]
_ger = Depends(exige_permissao("estoque:gerenciar"))

TipoMov = Literal["entrada_compra", "saida_venda", "entrada_producao", "saida_producao", "ajuste", "devolucao"]


class _Saida(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MovimentoIn(BaseModel):
    item_id: int
    tipo: TipoMov
    quantidade: Num = Field(description="positiva; com sinal apenas para 'ajuste'")
    deposito_id: Optional[int] = None
    lote_codigo: Optional[str] = None
    validade: Optional[date] = None
    custo_unitario: Optional[Num] = None
    observacao: Optional[str] = None
    permitir_negativo: bool = False


class MovimentoOut(_Saida):
    id: int
    ocorrido_em: datetime
    item_id: int
    deposito_id: int
    lote_id: Optional[int]
    quantidade: Num
    tipo: str
    custo_unitario: Optional[Num]
    doc_tipo: Optional[str]
    doc_id: Optional[int]
    usuario: Optional[str]
    observacao: Optional[str]


class TransferenciaIn(BaseModel):
    item_id: int
    quantidade: Num = Field(gt=0)
    origem_id: int
    destino_id: int
    lote_codigo: Optional[str] = None
    observacao: Optional[str] = None


class InventarioIn(BaseModel):
    item_id: int
    deposito_id: int
    contado: Num = Field(ge=0)


class ReservaIn(BaseModel):
    item_id: int
    quantidade: Num = Field(gt=0)
    doc_tipo: str
    doc_id: int
    deposito_id: Optional[int] = None


class DepositoIn(BaseModel):
    codigo: str = Field(min_length=1)
    nome: str = Field(min_length=1)


class PosicaoOut(BaseModel):
    item: ItemOut
    fisico: Num
    reservado: Num
    disponivel: Num
    abaixo_minimo: bool


@router.get("/posicao", response_model=list[PosicaoOut], dependencies=_ver)
def posicao(q: Optional[str] = None, abaixo_minimo: bool = False, tipo: Optional[str] = None,
            limit: int = Query(200, le=1000), offset: int = 0, s: Session = SessaoDB):
    return svc.posicoes(s, q=q, abaixo_minimo=abaixo_minimo, tipo=tipo, limit=limit, offset=offset)


@router.get("/itens/{item_id}", dependencies=_ver)
def detalhe_item(item_id: int, s: Session = SessaoDB):
    p = svc.posicao(s, item_id)
    return {"item_id": item_id, "fisico": p.fisico, "reservado": p.reservado, "disponivel": p.disponivel,
            "locais": svc.saldos_por_local(s, item_id)}


@router.get("/movimentos", response_model=list[MovimentoOut], dependencies=_ver)
def movimentos(item_id: Optional[int] = None, doc_tipo: Optional[str] = None, doc_id: Optional[int] = None,
               limit: int = Query(100, le=1000), offset: int = 0, s: Session = SessaoDB):
    return svc.movimentos(s, item_id=item_id, doc_tipo=doc_tipo, doc_id=doc_id, limit=limit, offset=offset)


@router.post("/movimentos", response_model=list[MovimentoOut], status_code=201)
def registrar(body: MovimentoIn, s: Session = SessaoDB, u=_ger):
    if body.tipo in ("saida_venda", "saida_producao") and not body.permitir_negativo:
        svc.travar_itens(s, [body.item_id])
        livre = svc.posicao(s, body.item_id).disponivel                 # físico − reservado por pedidos/OPs
        if body.quantidade > livre:
            raise svc.SaldoInsuficiente(f"Saldo livre insuficiente: só há {max(livre, 0)} (o resto está reservado para pedidos/ordens); "
                                        "use permitir_negativo=true para forçar a saída", item_id=body.item_id, disponivel=float(max(livre, 0)))
    ms = svc.registrar_movimento(s, usuario=u["tx_name"], doc_tipo="manual", **body.model_dump())
    auditoria.registrar(s, usuario=u["tx_name"], acao=f"movimento:{body.tipo}", entidade="item", entidade_id=body.item_id,
                        detalhes={"quantidade": float(body.quantidade), "obs": body.observacao})
    return ms


@router.post("/transferencias", status_code=201)
def transferir(body: TransferenciaIn, s: Session = SessaoDB, u=_ger):
    saida, entrada = svc.transferir(s, usuario=u["tx_name"], **body.model_dump())
    auditoria.registrar(s, usuario=u["tx_name"], acao="transferencia", entidade="item", entidade_id=body.item_id,
                        detalhes=body.model_dump(mode="json"))
    return {"saidas": [m.id for m in saida], "entradas": [m.id for m in entrada]}


@router.post("/inventario")
def inventario(body: InventarioIn, s: Session = SessaoDB, u=_ger):
    m = svc.inventario(s, usuario=u["tx_name"], **body.model_dump())
    auditoria.registrar(s, usuario=u["tx_name"], acao="inventario", entidade="item", entidade_id=body.item_id,
                        detalhes=body.model_dump(mode="json"))
    return {"ajuste": None if m is None else float(m.quantidade)}


@router.get("/depositos", dependencies=_ver)
def depositos(s: Session = SessaoDB):
    return [{"id": d.id, "codigo": d.codigo, "nome": d.nome, "ativo": d.ativo} for d in s.scalars(select(Deposito).order_by(Deposito.id))]


@router.post("/depositos", status_code=201)
def criar_deposito(body: DepositoIn, s: Session = SessaoDB, u=_ger):
    d = svc.criar_deposito(s, body.codigo, body.nome)
    return {"id": d.id, "codigo": d.codigo, "nome": d.nome}


@router.get("/lotes", dependencies=_ver)
def lotes(item_id: int, s: Session = SessaoDB):
    return [{"id": l.id, "codigo": l.codigo, "validade": l.validade, "status": l.status, "saldo": svc.saldo(s, item_id, lote_id=l.id)}
            for l in s.scalars(select(Lote).where(Lote.item_id == item_id).order_by(Lote.validade.asc().nulls_last(), Lote.id))]


@router.patch("/lotes/{lote_id}/status")
def status_lote(lote_id: int, status: Literal["liberado", "bloqueado", "quarentena"], s: Session = SessaoDB, u=_ger):
    l = svc.alterar_status_lote(s, lote_id, status)
    auditoria.registrar(s, usuario=u["tx_name"], acao="lote:status", entidade="lote", entidade_id=lote_id, detalhes={"status": status})
    return {"id": l.id, "status": l.status}


@router.post("/reservas", status_code=201)
def reservar(body: ReservaIn, s: Session = SessaoDB, u=_ger):
    r = svc.reservar(s, **body.model_dump())
    return {"id": r.id, "status": r.status}


@router.delete("/reservas/{reserva_id}")
def cancelar_reserva(reserva_id: int, s: Session = SessaoDB, u=_ger):
    r = svc.cancelar_reserva(s, reserva_id)
    return {"id": r.id, "status": r.status}
