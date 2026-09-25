from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from api.domains.nucleo.eventos import Evento


@dataclass(frozen=True)
class OPLiberada(Evento):
    ordem_id: int
    numero: str
    item_id: int
    quantidade: float
    faltas: list[dict] = field(default_factory=list)      # componentes sem saldo suficiente na liberação


@dataclass(frozen=True)
class ProducaoApontada(Evento):
    ordem_id: int
    operacao_id: int
    sequencia: int
    quantidade_boa: float
    quantidade_refugo: float
    origem: str = "manual"


@dataclass(frozen=True)
class OPConcluida(Evento):
    ordem_id: int
    numero: str
    item_id: int
    quantidade_produzida: float
    quantidade_refugo: float
    pedido_venda_id: Optional[int] = None


@dataclass(frozen=True)
class OPCancelada(Evento):
    ordem_id: int
    numero: str
