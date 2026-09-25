"""Reações financeiras a eventos de outros domínios (idempotentes pela `chave` do evento).

- `PedidoVendaExpedido` → conta a RECEBER (vencimento = hoje + prazo de pagamento do cliente);
- `CompraRecebida`     → conta a PAGAR   (vencimento = hoje + prazo de pagamento do fornecedor).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from api.domains.cadastros.models import Pessoa
from api.domains.comercial.eventos import PedidoVendaExpedido
from api.domains.financeiro import service
from api.domains.nucleo.db import sessao
from api.domains.nucleo.eventos import bus
from api.domains.suprimentos.eventos import CompraRecebida

_registrado = False


def gerar_receber(s, ev: PedidoVendaExpedido, hoje: date | None = None):
    if ev.valor <= 0 or not ev.cliente_id:
        return None
    cli = s.get(Pessoa, ev.cliente_id)
    venc = (hoje or date.today()) + timedelta(days=cli.condicao_pagamento_dias if cli else 30)
    return service.criar(s, tipo="receber", valor=Decimal(str(ev.valor)), vencimento=venc, pessoa_id=ev.cliente_id, categoria="vendas",
                         descricao=f"Venda {ev.numero}", origem_tipo="pedido_venda", origem_id=ev.pedido_id, origem_chave=f"exp:{ev.chave}")


def gerar_pagar(s, ev: CompraRecebida, hoje: date | None = None):
    if ev.valor <= 0 or not ev.fornecedor_id:
        return None
    f = s.get(Pessoa, ev.fornecedor_id)
    venc = (hoje or date.today()) + timedelta(days=f.condicao_pagamento_dias if f else 30)
    return service.criar(s, tipo="pagar", valor=Decimal(str(ev.valor)), vencimento=venc, pessoa_id=ev.fornecedor_id, categoria="compras",
                         descricao=f"Compra {ev.numero}", origem_tipo="pedido_compra", origem_id=ev.pedido_id, origem_chave=f"rec:{ev.chave}")


def _h_expedido(ev):
    with sessao() as s:
        gerar_receber(s, ev)


def _h_recebido(ev):
    with sessao() as s:
        gerar_pagar(s, ev)


def registrar_reacoes() -> None:
    global _registrado
    if _registrado:
        return
    bus.assinar(PedidoVendaExpedido, _h_expedido)
    bus.assinar(CompraRecebida, _h_recebido)
    _registrado = True
