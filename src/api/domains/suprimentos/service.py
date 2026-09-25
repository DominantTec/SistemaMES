"""Pedidos de compra: rascunho → enviado → parcial → recebido (ou cancelado). Recebimento alimenta o ledger de estoque."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros.models import Item, Pessoa
from api.domains.estoque import service as estoque
from api.domains.nucleo import outbox
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada
from api.domains.suprimentos.eventos import CompraRecebida, PedidoCompraEnviado
from api.domains.suprimentos.models import PedidoCompra, PedidoCompraItem, Recebimento, RecebimentoItem

D = Decimal
DOC = "pedido_compra"


def _numero(s: Session) -> str:
    n = s.scalar(text("SELECT nextval('erp.seq_pedido_compra')"))
    return f"PC-{n:06d}"


def obter(s: Session, pedido_id: int, *, travar: bool = False) -> PedidoCompra:
    """`travar=True` (FOR UPDATE): recebimentos/envios simultâneos do mesmo pedido são serializados (o 2º relê o estado novo)."""
    stmt = select(PedidoCompra).options(selectinload(PedidoCompra.itens)).where(PedidoCompra.id == pedido_id)
    if travar:
        stmt = stmt.with_for_update()
    p = s.scalar(stmt)
    if p is None:
        raise NaoEncontrado(f"Pedido de compra {pedido_id} não encontrado")
    return p


def listar(s: Session, *, status: Optional[str] = None, fornecedor_id: Optional[int] = None, limit: int = 100,
           offset: int = 0) -> Sequence[PedidoCompra]:
    stmt = select(PedidoCompra).options(selectinload(PedidoCompra.itens)).order_by(PedidoCompra.id.desc()).limit(limit).offset(offset)
    if status:
        stmt = stmt.where(PedidoCompra.status == status)
    if fornecedor_id:
        stmt = stmt.where(PedidoCompra.fornecedor_id == fornecedor_id)
    return s.scalars(stmt).all()


def _montar_itens(s: Session, itens: list[dict], previsao_padrao: Optional[date]) -> list[PedidoCompraItem]:
    if not itens:
        raise RegraViolada("O pedido precisa de ao menos um item")
    ids = [i["item_id"] for i in itens]
    cadastro = {it.id: it for it in s.scalars(select(Item).where(Item.id.in_(ids))).all()}
    faltando = sorted(set(ids) - set(cadastro))
    if faltando:
        raise RegraViolada("Itens inexistentes", ids=faltando)
    out = []
    for n, i in enumerate(itens, start=1):
        it = cadastro[i["item_id"]]
        preco = i.get("preco_unitario")
        out.append(PedidoCompraItem(linha=n, item_id=it.id, quantidade=D(i["quantidade"]),
                                    preco_unitario=D(preco) if preco is not None else it.custo_padrao,
                                    previsao=i.get("previsao") or previsao_padrao))
    return out


def criar(s: Session, *, fornecedor_id: int, itens: list[dict], previsao_entrega: Optional[date] = None,
          observacoes: Optional[str] = None) -> PedidoCompra:
    f = s.get(Pessoa, fornecedor_id)
    if f is None or not f.eh_fornecedor:
        raise RegraViolada("Fornecedor inexistente (a pessoa precisa estar marcada como fornecedor)")
    if not f.ativo:
        raise RegraViolada("Fornecedor inativo")
    p = PedidoCompra(numero=_numero(s), fornecedor_id=fornecedor_id, previsao_entrega=previsao_entrega, observacoes=observacoes)
    p.itens = _montar_itens(s, itens, previsao_entrega)
    p.total = sum((i.subtotal for i in p.itens), D(0))
    s.add(p)
    s.flush()
    return p


def atualizar(s: Session, pedido_id: int, *, itens: Optional[list[dict]] = None, previsao_entrega: Optional[date] = None,
              observacoes: Optional[str] = None) -> PedidoCompra:
    p = obter(s, pedido_id, travar=True)
    if p.status != "rascunho":
        raise Conflito(f"Só pedidos em rascunho podem ser editados (este está '{p.status}')")
    if previsao_entrega is not None:
        p.previsao_entrega = previsao_entrega
    if itens is not None:
        p.itens.clear()
        s.flush()
        p.itens = _montar_itens(s, itens, p.previsao_entrega)
    if observacoes is not None:
        p.observacoes = observacoes
    p.total = sum((i.subtotal for i in p.itens), D(0))
    s.flush()
    return p


def enviar(s: Session, pedido_id: int) -> PedidoCompra:
    p = obter(s, pedido_id, travar=True)
    if p.status != "rascunho":
        raise Conflito(f"Só rascunho pode ser enviado (este está '{p.status}')")
    if any(i.preco_unitario <= 0 for i in p.itens):
        raise RegraViolada("Há item com preço zero: revise antes de enviar")
    p.status = "enviado"
    outbox.registrar(s, PedidoCompraEnviado(
        pedido_id=p.id, numero=p.numero, fornecedor_id=p.fornecedor_id,
        itens=[{"item_id": i.item_id, "quantidade": float(i.quantidade), "previsao": i.previsao.isoformat() if i.previsao else None}
               for i in p.itens]))
    s.flush()
    return p


def cancelar(s: Session, pedido_id: int) -> PedidoCompra:
    p = obter(s, pedido_id, travar=True)
    if p.status in ("recebido", "cancelado"):
        raise Conflito(f"Pedido '{p.status}' não pode ser cancelado")
    if any(i.quantidade_recebida > 0 for i in p.itens):
        raise Conflito("Pedido com recebimento não pode ser cancelado")
    p.status = "cancelado"
    s.flush()
    return p


def receber(s: Session, pedido_id: int, linhas: list[dict], *, nota_fiscal: Optional[str] = None, usuario: Optional[str] = None,
            observacao: Optional[str] = None, tolerancia_pct: Decimal = D(0)) -> Recebimento:
    """`linhas`: [{linha, quantidade, lote_codigo?, validade?, deposito_id?}]. Não aceita mais que o pendente (+ tolerância)."""
    p = obter(s, pedido_id, travar=True)
    if p.status not in ("enviado", "parcial"):
        raise Conflito(f"Pedido '{p.status}' não aceita recebimento (envie-o antes)")
    if not linhas:
        raise RegraViolada("Recebimento sem linhas")
    por_linha = {i.linha: i for i in p.itens}
    estoque.travar_itens(s, [i.item_id for i in p.itens])      # ordem única de lock: dois recebimentos com itens em comum não travam um ao outro
    rec = Recebimento(pedido_id=p.id, nota_fiscal=nota_fiscal, usuario=usuario, observacao=observacao)
    s.add(rec)
    s.flush()
    itens_evt, valor = [], D(0)
    for l in linhas:
        i = por_linha.get(l["linha"])
        if i is None:
            raise RegraViolada(f"Linha {l['linha']} inexistente")
        q = D(l["quantidade"])
        limite = i.pendente * (D(1) + tolerancia_pct / D(100))
        if q <= 0 or q > limite:
            raise RegraViolada(f"Quantidade inválida na linha {i.linha}: pendente {i.pendente}", linha=i.linha)
        dep_id = l.get("deposito_id") or estoque.deposito_padrao(s).id
        estoque.registrar_movimento(s, item_id=i.item_id, quantidade=q, tipo="entrada_compra", deposito_id=dep_id,
                                    lote_codigo=l.get("lote_codigo"), validade=l.get("validade"), custo_unitario=i.preco_unitario,
                                    doc_tipo=DOC, doc_id=p.id, usuario=usuario)
        s.add(RecebimentoItem(recebimento_id=rec.id, pedido_item_id=i.id, quantidade=q, lote_codigo=l.get("lote_codigo"), deposito_id=dep_id))
        i.quantidade_recebida += q
        valor += q * i.preco_unitario
        itens_evt.append({"item_id": i.item_id, "quantidade": float(q), "custo_unitario": float(i.preco_unitario)})
    completo = all(i.pendente <= 0 for i in p.itens)
    p.status = "recebido" if completo else "parcial"
    outbox.registrar(s, CompraRecebida(pedido_id=p.id, numero=p.numero, recebimento_id=rec.id, itens=itens_evt, recebido_total=completo,
                                       fornecedor_id=p.fornecedor_id, valor=float(valor)))
    s.flush()
    return rec


def a_receber(s: Session, item_id: int) -> Decimal:
    """Quantidade já pedida e ainda não recebida (supply futuro) — insumo do MRP."""
    total = s.scalar(text(
        "SELECT COALESCE(SUM(i.quantidade - i.quantidade_recebida), 0) "
        "FROM erp.pedido_compra_item i JOIN erp.pedido_compra p ON p.id = i.pedido_id "
        "WHERE i.item_id = :i AND p.status IN ('enviado', 'parcial')"), {"i": item_id})
    return D(total or 0)
