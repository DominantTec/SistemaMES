from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from api.domains.nucleo.eventos import Evento


@dataclass(frozen=True)
class EstoqueMovimentado(Evento):
    """Uma linha entrou no ledger. `quantidade` é COM sinal (entrada +, saída -)."""
    item_id: int
    deposito_id: int
    quantidade: float
    tipo: str
    doc_tipo: Optional[str] = None
    doc_id: Optional[int] = None
