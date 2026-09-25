from __future__ import annotations

from dataclasses import dataclass, field

from api.domains.nucleo.eventos import Evento


@dataclass(frozen=True)
class PedidoCompraEnviado(Evento):
    pedido_id: int
    numero: str
    fornecedor_id: int
    itens: list[dict] = field(default_factory=list)      # [{item_id, quantidade, previsao}] — supply futuro para o MRP


@dataclass(frozen=True)
class CompraRecebida(Evento):
    pedido_id: int
    numero: str
    recebimento_id: int
    itens: list[dict] = field(default_factory=list)      # [{item_id, quantidade, custo_unitario}]
    recebido_total: bool = False
    fornecedor_id: int = 0
    valor: float = 0.0                                   # Σ quantidade × preço do que foi recebido agora
