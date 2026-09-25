from __future__ import annotations

from dataclasses import dataclass, field

from api.domains.nucleo.eventos import Evento


@dataclass(frozen=True)
class PedidoVendaAprovado(Evento):
    """Ponto de partida do PCP: o MRP passa a considerar esta demanda."""
    pedido_id: int
    numero: str
    cliente_id: int
    itens: list[dict] = field(default_factory=list)        # [{item_id, quantidade, pendente, entrega}]


@dataclass(frozen=True)
class PedidoVendaCancelado(Evento):
    pedido_id: int
    numero: str


@dataclass(frozen=True)
class PedidoVendaExpedido(Evento):
    pedido_id: int
    numero: str
    itens: list[dict] = field(default_factory=list)        # [{item_id, quantidade}]
    atendido_total: bool = False
    cliente_id: int = 0
    valor: float = 0.0                                     # valor faturável desta expedição (qtd × preço × (1 − desconto))
