"""Reações entre domínios (assinaturas no barramento de eventos). Cada handler é idempotente e abre a sua própria transação."""
from __future__ import annotations

from api.domains.comercial.models import PedidoVenda
from api.domains.nucleo.db import sessao
from api.domains.nucleo.eventos import bus
from api.domains.pcp.eventos import OPLiberada
from api.domains.pcp.models import OrdemProducao

_registrado = False


def _pedido_em_producao(ev: OPLiberada) -> None:
    with sessao() as s:
        op = s.get(OrdemProducao, ev.ordem_id)
        if op is None or op.pedido_venda_id is None:
            return
        pv = s.get(PedidoVenda, op.pedido_venda_id)
        if pv is not None and pv.status == "aprovado":
            pv.status = "em_producao"


def registrar_reacoes() -> None:
    global _registrado
    if _registrado:
        return
    bus.assinar(OPLiberada, _pedido_em_producao)
    _registrado = True
