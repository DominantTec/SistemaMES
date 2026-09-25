from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from api.domains.nucleo.eventos import Evento


@dataclass(frozen=True)
class InspecaoReprovada(Evento):
    inspecao_id: int
    item_id: int
    lote_id: Optional[int] = None
    ordem_id: Optional[int] = None
    caracteristicas: list = field(default_factory=list)
