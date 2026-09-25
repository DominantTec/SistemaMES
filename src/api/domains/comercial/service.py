"""Pedidos de venda: rascunho → aprovado → (em produção) → parcial/atendido; ou cancelado.

Ao aprovar, reserva o estoque disponível (parcial se faltar) e publica `PedidoVendaAprovado` para o PCP.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros.models import Item, Pessoa
from api.domains.comercial.eventos import PedidoVendaAprovado, PedidoVendaCancelado, PedidoVendaExpedido
from api.domains.comercial.models import PedidoVenda, PedidoVendaItem
from api.domains.estoque import service as estoque
from api.domains.nucleo import outbox
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada

D = Decimal
DOC = "pedido_venda"

TRANSICOES = {
    "rascunho": {"aprovado", "cancelado"},
    "aprovado": {"em_producao", "parcial", "atendido", "cancelado"},
    "em_producao": {"parcial", "atendido", "cancelado"},
    "parcial": {"atendido", "cancelado", "em_producao"},
    "atendido": set(),
    "cancelado": set(),
}


def _numero(s: Session) -> str:
    n = s.scalar(text("SELECT nextval('erp.seq_pedido_venda')"))
    return f"PV-{n:06d}"


def obter(s: Session, pedido_id: int, *, travar: bool = False) -> PedidoVenda:
    """`travar=True` (FOR UPDATE): aprovar/cancelar/expedir simultâneos do mesmo pedido são serializados (o 2º relê o estado novo)."""
    stmt = select(PedidoVenda).options(selectinload(PedidoVenda.itens)).where(PedidoVenda.id == pedido_id)
    if travar:
        stmt = stmt.with_for_update()
    p = s.scalar(stmt)
    if p is None:
        raise NaoEncontrado(f"Pedido de venda {pedido_id} não encontrado")
    return p


def listar(s: Session, *, status: Optional[str] = None, cliente_id: Optional[int] = None, q: Optional[str] = None,
           limit: int = 100, offset: int = 0) -> Sequence[PedidoVenda]:
    stmt = select(PedidoVenda).options(selectinload(PedidoVenda.itens)).order_by(PedidoVenda.id.desc()).limit(limit).offset(offset)
    if status:
        stmt = stmt.where(PedidoVenda.status == status)
    if cliente_id:
        stmt = stmt.where(PedidoVenda.cliente_id == cliente_id)
    if q:
        stmt = stmt.where(PedidoVenda.numero.ilike(f"%{q}%"))
    return s.scalars(stmt).all()


def _montar_itens(s: Session, itens: list[dict]) -> list[PedidoVendaItem]:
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
        if not it.ativo:
            raise RegraViolada(f"Item '{it.codigo}' está inativo")
        preco = i.get("preco_unitario")
        out.append(PedidoVendaItem(linha=n, item_id=it.id, quantidade=D(i["quantidade"]),
                                   preco_unitario=D(preco) if preco is not None else it.preco_venda,
                                   desconto_pct=D(i.get("desconto_pct") or 0), entrega=i.get("entrega")))
    return out


def _recalcular_total(p: PedidoVenda) -> None:
    p.total = sum((i.subtotal for i in p.itens), D(0))


def criar(s: Session, *, cliente_id: int, itens: list[dict], entrega_prometida: Optional[date] = None,
          condicao_pagamento_dias: Optional[int] = None, observacoes: Optional[str] = None) -> PedidoVenda:
    cli = s.get(Pessoa, cliente_id)
    if cli is None or not cli.eh_cliente:
        raise RegraViolada("Cliente inexistente (a pessoa precisa estar marcada como cliente)")
    if not cli.ativo:
        raise RegraViolada("Cliente inativo")
    p = PedidoVenda(numero=_numero(s), cliente_id=cliente_id, entrega_prometida=entrega_prometida, observacoes=observacoes,
                    condicao_pagamento_dias=cli.condicao_pagamento_dias if condicao_pagamento_dias is None else condicao_pagamento_dias)
    p.itens = _montar_itens(s, itens)
    _recalcular_total(p)
    s.add(p)
    s.flush()
    return p


def atualizar(s: Session, pedido_id: int, *, itens: Optional[list[dict]] = None, entrega_prometida: Optional[date] = None,
              observacoes: Optional[str] = None) -> PedidoVenda:
    p = obter(s, pedido_id, travar=True)
    if p.status != "rascunho":
        raise Conflito(f"Só pedidos em rascunho podem ser editados (este está '{p.status}')")
    if itens is not None:
        p.itens.clear()
        s.flush()
        p.itens = _montar_itens(s, itens)
    if entrega_prometida is not None:
        p.entrega_prometida = entrega_prometida
    if observacoes is not None:
        p.observacoes = observacoes
    _recalcular_total(p)
    s.flush()
    return p


def _mudar_status(p: PedidoVenda, novo: str) -> None:
    if novo not in TRANSICOES[p.status]:
        raise Conflito(f"Transição inválida: '{p.status}' → '{novo}'")
    p.status = novo


def _sincronizar_reservas(s: Session, p: PedidoVenda) -> dict[int, Decimal]:
    """Refaz as reservas do pedido: para cada linha pendente reserva o que houver disponível (até o pendente)."""
    estoque.travar_itens(s, [i.item_id for i in p.itens])        # o disponível lido a seguir é o verdadeiro
    estoque.cancelar_reservas(s, DOC, p.id)
    reservado: dict[int, Decimal] = {}
    for i in p.itens:
        if i.pendente <= 0:
            continue
        pos = estoque.posicao(s, i.item_id)
        qtd = min(max(pos.disponivel, D(0)), i.pendente)
        if qtd > 0:
            estoque.reservar(s, item_id=i.item_id, quantidade=qtd, doc_tipo=DOC, doc_id=p.id)
            reservado[i.item_id] = reservado.get(i.item_id, D(0)) + qtd
    return reservado


def aprovar(s: Session, pedido_id: int) -> PedidoVenda:
    p = obter(s, pedido_id, travar=True)
    _mudar_status(p, "aprovado")
    if not p.itens:
        raise RegraViolada("Pedido sem itens")
    if any(i.preco_unitario <= 0 for i in p.itens):
        raise RegraViolada("Há item com preço zero: revise o pedido antes de aprovar")
    _sincronizar_reservas(s, p)
    outbox.registrar(s, PedidoVendaAprovado(
        pedido_id=p.id, numero=p.numero, cliente_id=p.cliente_id,
        itens=[{"item_id": i.item_id, "quantidade": float(i.quantidade), "pendente": float(i.pendente),
                "entrega": (i.entrega or p.entrega_prometida).isoformat() if (i.entrega or p.entrega_prometida) else None}
               for i in p.itens]))
    s.flush()
    return p


def cancelar(s: Session, pedido_id: int) -> PedidoVenda:
    p = obter(s, pedido_id, travar=True)
    if any(i.quantidade_atendida > 0 for i in p.itens):
        raise Conflito("Pedido com expedição não pode ser cancelado (faça uma devolução)")
    _mudar_status(p, "cancelado")
    estoque.cancelar_reservas(s, DOC, p.id)
    outbox.registrar(s, PedidoVendaCancelado(pedido_id=p.id, numero=p.numero))
    s.flush()
    return p


def expedir(s: Session, pedido_id: int, linhas: list[dict], usuario: Optional[str] = None) -> PedidoVenda:
    """`linhas`: [{linha, quantidade}]. Baixa o estoque (FEFO se controla lote), atualiza o atendimento e o status."""
    p = obter(s, pedido_id, travar=True)
    if p.status not in ("aprovado", "em_producao", "parcial"):
        raise Conflito(f"Pedido '{p.status}' não pode ser expedido")
    por_linha = {i.linha: i for i in p.itens}
    enviados, valor = [], D(0)
    estoque.travar_itens(s, [i.item_id for i in p.itens])   # o disponível lido abaixo é o verdadeiro
    estoque.cancelar_reservas(s, DOC, p.id)            # libera a reserva antes de baixar (evita bloquear a própria saída)
    for l in linhas:
        i = por_linha.get(l["linha"])
        if i is None:
            raise RegraViolada(f"Linha {l['linha']} inexistente")
        q = D(l["quantidade"])
        if q <= 0 or q > i.pendente:
            raise RegraViolada(f"Quantidade inválida na linha {i.linha}: pendente {i.pendente}", linha=i.linha)
        livre = estoque.posicao(s, i.item_id).disponivel      # já sem a reserva deste pedido; o que sobra é o que NÃO está reservado p/ outros
        if q > livre:
            raise estoque.SaldoInsuficiente(f"Estoque livre insuficiente na linha {i.linha}: disponível {max(livre, D(0))} "
                               "(o resto está reservado para outros pedidos/ordens)", linha=i.linha, disponivel=float(max(livre, D(0))))
        estoque.registrar_movimento(s, item_id=i.item_id, quantidade=q, tipo="saida_venda", doc_tipo=DOC, doc_id=p.id,
                                    custo_unitario=None, usuario=usuario)
        i.quantidade_atendida += q
        valor += q * i.preco_unitario * (D(1) - i.desconto_pct / D(100))
        enviados.append({"item_id": i.item_id, "quantidade": float(q)})
    completo = all(i.pendente <= 0 for i in p.itens)
    alvo = "atendido" if completo else "parcial"
    if p.status != alvo:
        _mudar_status(p, alvo)
    if not completo:
        _sincronizar_reservas(s, p)
    outbox.registrar(s, PedidoVendaExpedido(pedido_id=p.id, numero=p.numero, itens=enviados, atendido_total=completo,
                                            cliente_id=p.cliente_id, valor=float(valor)))
    s.flush()
    return p
