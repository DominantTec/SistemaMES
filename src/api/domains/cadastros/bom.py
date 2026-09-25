"""Explosão de BOM multinível e custo — lógica PURA (sem banco) para ser testada e reusada pelo MRP.

`BomDados` é o mínimo que o algoritmo precisa; o serviço carrega isso do banco (`service.carregar_boms`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable, Optional

from api.domains.nucleo.erros import RegraViolada

D = Decimal


@dataclass(frozen=True)
class LinhaBom:
    componente_id: int
    quantidade: Decimal
    perda_pct: Decimal = D(0)


@dataclass(frozen=True)
class BomDados:
    item_id: int
    quantidade_base: Decimal
    linhas: tuple[LinhaBom, ...]


@dataclass
class Necessidade:
    item_id: int
    quantidade: Decimal
    nivel: int
    pai_id: Optional[int]


@dataclass
class Explosao:
    itens: list[Necessidade] = field(default_factory=list)

    def consolidada(self) -> dict[int, Decimal]:
        """Total por item (soma dos níveis) — inclui os intermediários (semiacabados)."""
        tot: dict[int, Decimal] = {}
        for n in self.itens:
            tot[n.item_id] = tot.get(n.item_id, D(0)) + n.quantidade
        return tot


class CicloNaBom(RegraViolada):
    pass


def quantidade_componente(linha: LinhaBom, bom: BomDados, qtd_pai: Decimal) -> Decimal:
    """Quantidade do componente para produzir `qtd_pai` do pai: proporcional à base da BOM e majorada pela perda."""
    if linha.perda_pct >= 100:
        raise RegraViolada("perda_pct deve ser < 100")
    return qtd_pai / bom.quantidade_base * linha.quantidade / (D(1) - linha.perda_pct / D(100))


def explodir(obter_bom: Callable[[int], Optional[BomDados]], item_id: int, quantidade: Decimal,
             *, max_niveis: int = 20) -> Explosao:
    """Explode `quantidade` de `item_id` em todos os níveis. `obter_bom(item_id)` devolve a BOM vigente ou None
    (item comprado/matéria-prima). Detecta ciclos (A→B→A)."""
    res = Explosao()

    def _rec(iid: int, qtd: Decimal, nivel: int, pai: Optional[int], caminho: tuple[int, ...]):
        if nivel > max_niveis:
            raise CicloNaBom(f"BOM com mais de {max_niveis} níveis (ciclo?)", caminho=list(caminho))
        bom = obter_bom(iid)
        if bom is None:
            return
        for linha in bom.linhas:
            if linha.componente_id in caminho + (iid,):
                raise CicloNaBom("Ciclo na BOM", caminho=list(caminho + (iid, linha.componente_id)))
            q = quantidade_componente(linha, bom, qtd)
            res.itens.append(Necessidade(linha.componente_id, q, nivel, iid))
            _rec(linha.componente_id, q, nivel + 1, iid, caminho + (iid,))

    _rec(item_id, quantidade, 1, None, ())
    return res


def custo_material(obter_bom: Callable[[int], Optional[BomDados]], custo_item: Callable[[int], Decimal],
                   item_id: int, *, _caminho: tuple[int, ...] = ()) -> Decimal:
    """Custo unitário de material: item sem BOM usa o custo padrão; com BOM soma os componentes (com perda)."""
    bom = obter_bom(item_id)
    if bom is None:
        return custo_item(item_id)
    if item_id in _caminho:
        raise CicloNaBom("Ciclo na BOM", caminho=list(_caminho + (item_id,)))
    total = D(0)
    for linha in bom.linhas:
        unit = custo_material(obter_bom, custo_item, linha.componente_id, _caminho=_caminho + (item_id,))
        total += unit * quantidade_componente(linha, bom, bom.quantidade_base) / bom.quantidade_base
    return total
