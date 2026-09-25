"""Duas superfícies: administração (`/api/integracoes`, sessão de gestor) e API pública versionada (`/api/publica/v1`, chave `X-API-Key`)."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.cadastros import service as cadastros
from api.domains.cadastros.models import Item, Pessoa
from api.domains.comercial import service as vendas
from api.domains.estoque import service as estoque
from api.domains.financeiro import service as financeiro
from api.domains.integracoes import service as svc
from api.domains.nucleo.db import get_db
from api.domains.nucleo.erros import RegraViolada
from api.domains.nucleo.tipos import Num
from api.domains.pcp import service as ops
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/integracoes", tags=["integracoes"])
publica = APIRouter(prefix="/api/publica/v1", tags=["api publica"])
_ver = [Depends(exige_permissao("integracoes:ver"))]
_ger = Depends(exige_permissao("integracoes:gerenciar"))


# ── administração ─────────────────────────────────────────────────────────────
class ChaveIn(BaseModel):
    nome: str = Field(min_length=2)
    escopos: list[str] = Field(min_length=1)


class WebhookIn(BaseModel):
    nome: str = Field(min_length=2)
    url: str
    eventos: list[str] = Field(default_factory=lambda: ["*"])


@router.get("/escopos", dependencies=_ver)
def escopos():
    return list(svc.ESCOPOS)


@router.get("/chaves", dependencies=_ver)
def chaves(s: Session = Depends(get_db)):
    return svc.listar_chaves(s)


@router.post("/chaves", status_code=201)
def criar_chave(body: ChaveIn, s: Session = Depends(get_db), u=_ger):
    return svc.criar_chave(s, body.nome, body.escopos, u["tx_name"])


@router.delete("/chaves/{id}")
def revogar(id: int, s: Session = Depends(get_db), u=_ger):
    svc.revogar_chave(s, id, u["tx_name"])
    return {"ok": True}


@router.get("/webhooks", dependencies=_ver)
def webhooks(s: Session = Depends(get_db)):
    return svc.listar_webhooks(s)


@router.post("/webhooks", status_code=201)
def criar_webhook(body: WebhookIn, s: Session = Depends(get_db), u=_ger):
    return svc.criar_webhook(s, body.nome, body.url, body.eventos)


@router.post("/webhooks/{id}/{acao}")
def alternar(id: int, acao: str, s: Session = Depends(get_db), u=_ger):
    if acao not in ("ativar", "desativar"):
        raise HTTPException(404)
    svc.alternar_webhook(s, id, acao == "ativar")
    return {"ok": True}


@router.get("/entregas", dependencies=_ver)
def entregas(webhook_id: Optional[int] = None, limite: int = Query(100, le=500), s: Session = Depends(get_db)):
    return svc.listar_entregas(s, webhook_id, limite)


@router.post("/entregas/processar")
def processar(s: Session = Depends(get_db), u=_ger):
    return svc.entregar_pendentes(s, svc.enviar_http)


# ── API pública ───────────────────────────────────────────────────────────────
def chave_com(escopo: str):
    def _dep(x_api_key: str = Header(default="", alias="X-API-Key"), s: Session = Depends(get_db)):
        k = svc.autenticar_chave(s, x_api_key)
        if k is None:
            raise HTTPException(401, "Chave de API inválida ou revogada (header X-API-Key).")
        if escopo not in k["escopos"]:
            raise HTTPException(403, f"A chave não tem o escopo '{escopo}'.")
        return k
    return _dep


def _f(x):
    return None if x is None else float(x)


@publica.get("/itens")
def p_itens(q: Optional[str] = None, limit: int = Query(100, le=500), offset: int = 0, s: Session = Depends(get_db), k=Depends(chave_com("itens:ler"))):
    return [{"codigo": i.codigo, "descricao": i.descricao, "tipo": i.tipo, "unidade": i.unidade, "ncm": i.ncm, "preco_venda": _f(i.preco_venda), "ativo": i.ativo}
            for i in cadastros.listar_itens(s, q=q, limit=limit, offset=offset)]


@publica.get("/estoque")
def p_estoque(q: Optional[str] = None, limit: int = Query(200, le=1000), s: Session = Depends(get_db), k=Depends(chave_com("estoque:ler"))):
    return [{"codigo": l["item"].codigo, "descricao": l["item"].descricao, "fisico": _f(l["fisico"]), "reservado": _f(l["reservado"]), "disponivel": _f(l["disponivel"])}
            for l in estoque.posicoes(s, q=q, limit=limit)]


@publica.get("/pedidos-venda")
def p_pedidos(status: Optional[str] = None, limit: int = Query(100, le=500), s: Session = Depends(get_db), k=Depends(chave_com("vendas:ler"))):
    itens = {i.id: i.codigo for i in s.scalars(select(Item))}
    return [{"numero": p.numero, "status": p.status, "emissao": p.emissao, "entrega_prometida": p.entrega_prometida, "total": _f(p.total),
             "itens": [{"item": itens.get(i.item_id), "quantidade": _f(i.quantidade), "atendida": _f(i.quantidade_atendida), "preco_unitario": _f(i.preco_unitario)} for i in p.itens]}
            for p in vendas.listar(s, status=status, limit=limit)]


class ItemPedidoPub(BaseModel):
    item_codigo: str
    quantidade: Num = Field(gt=0)
    preco_unitario: Optional[Num] = Field(default=None, ge=0)


class PedidoPub(BaseModel):
    cliente_documento: str
    itens: list[ItemPedidoPub] = Field(min_length=1)
    entrega_prometida: Optional[date] = None
    referencia_externa: Optional[str] = None


@publica.post("/pedidos-venda", status_code=201)
def p_criar_pedido(body: PedidoPub, s: Session = Depends(get_db), k=Depends(chave_com("vendas:escrever"))):
    """Cria um pedido de venda em RASCUNHO (um humano aprova). O cliente é achado pelo CNPJ/CPF; os itens pelo código."""
    cli = s.scalar(select(Pessoa).where(Pessoa.documento == body.cliente_documento, Pessoa.eh_cliente))
    if cli is None:
        raise RegraViolada(f"Cliente com documento '{body.cliente_documento}' não cadastrado")
    codigos = [i.item_codigo for i in body.itens]
    por_codigo = {i.codigo: i for i in s.scalars(select(Item).where(Item.codigo.in_(codigos)))}
    faltando = sorted(set(codigos) - set(por_codigo))
    if faltando:
        raise RegraViolada("Itens não cadastrados", codigos=faltando)
    p = vendas.criar(s, cliente_id=cli.id, entrega_prometida=body.entrega_prometida,
                     observacoes=f"API pública ({k['nome']})" + (f" · ref. {body.referencia_externa}" if body.referencia_externa else ""),
                     itens=[{"item_id": por_codigo[i.item_codigo].id, "quantidade": i.quantidade,
                             "preco_unitario": i.preco_unitario} for i in body.itens])
    return {"numero": p.numero, "status": p.status, "total": _f(p.total)}


@publica.get("/ordens-producao")
def p_ordens(status: Optional[str] = None, limit: int = Query(100, le=500), s: Session = Depends(get_db), k=Depends(chave_com("producao:ler"))):
    itens = {i.id: i.codigo for i in s.scalars(select(Item))}
    return [{"numero": o.numero, "item": itens.get(o.item_id), "status": o.status, "quantidade": _f(o.quantidade), "produzida": _f(o.quantidade_produzida),
             "necessario_em": o.necessario_em, "fim_planejado": o.fim_planejado} for o in ops.listar(s, status=status, limit=limit)]


@publica.get("/titulos")
def p_titulos(tipo: Optional[str] = Query(None, pattern="^(receber|pagar)$"), status: Optional[str] = None, limit: int = Query(200, le=1000),
              s: Session = Depends(get_db), k=Depends(chave_com("financeiro:ler"))):
    return [{"id": t.id, "tipo": t.tipo, "descricao": t.descricao, "valor": _f(t.valor), "saldo": _f(t.saldo), "vencimento": t.vencimento, "status": t.status}
            for t in financeiro.listar(s, tipo=tipo, status=status, limit=limit)]
