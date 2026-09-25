"""Motor MRP — lógica PURA (sem banco), determinística e testável.

Planejamento de necessidades de materiais com tempo (buckets diários):
  demanda independente (pedidos)  →  líquida contra estoque + recebimentos programados (OCs/OPs abertas)
  →  ordens planejadas (produção se o item tem BOM, compra se não)  com lote mínimo/múltiplo e estoque de segurança
  →  demanda dependente dos componentes, deslocada pelo lead time  →  repete por nível de BOM (código de baixo nível).

Convenções: uma ordem planejada para atender uma necessidade em `d` é LIBERADA em `d - lead_time`. Se essa data já passou,
a sugestão sai `atrasada=True` e liberada hoje (o prazo real vai estourar — o planejador precisa saber).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Optional

from api.domains.cadastros.bom import BomDados, CicloNaBom, quantidade_componente

D = Decimal


@dataclass(frozen=True)
class ItemMRP:
    id: int
    codigo: str = ""
    lead_time_dias: int = 0
    lote_minimo: Decimal = D(0)
    lote_multiplo: Decimal = D(0)
    estoque_seguranca: Decimal = D(0)
    politica: str = "mrp"                       # 'mrp' | 'min_max' | 'sob_encomenda'


@dataclass(frozen=True)
class Demanda:
    item_id: int
    data: date
    quantidade: Decimal
    origem: str = ""


@dataclass(frozen=True)
class Recebimento:
    item_id: int
    data: date
    quantidade: Decimal
    origem: str = ""


@dataclass
class EntradaMRP:
    hoje: date
    horizonte_dias: int
    itens: dict[int, ItemMRP]
    obter_bom: Callable[[int], Optional[BomDados]]
    estoque: dict[int, Decimal]
    demandas: list[Demanda]
    recebimentos: list[Recebimento] = field(default_factory=list)
    itens_reposicao: tuple[int, ...] = ()       # itens sem demanda mas com estoque de segurança a repor


@dataclass
class SugestaoMRP:
    item_id: int
    tipo: str                                    # 'producao' | 'compra'
    quantidade: Decimal
    liberar_em: date
    necessario_em: date
    atrasada: bool = False
    origens: list[str] = field(default_factory=list)


@dataclass
class ResultadoMRP:
    sugestoes: list[SugestaoMRP] = field(default_factory=list)
    alertas: list[str] = field(default_factory=list)


def dimensionar_lote(necessidade: Decimal, item: ItemMRP) -> Decimal:
    """Lote a planejar: lote a lote para `sob_encomenda`; senão respeita mínimo e múltiplo."""
    if item.politica == "sob_encomenda":
        return necessidade
    q = max(necessidade, item.lote_minimo)
    if item.lote_multiplo > 0:
        q = D(math.ceil(q / item.lote_multiplo)) * item.lote_multiplo
    return q


def _ordem_por_nivel(raizes: set[int], obter_bom: Callable[[int], Optional[BomDados]]) -> list[int]:
    """Itens alcançáveis das raízes em ordem de código de baixo nível (pais antes dos filhos). Detecta ciclos."""
    nivel: dict[int, int] = {}
    visitando: set[int] = set()

    def _visitar(i: int, n: int, caminho: tuple[int, ...]):
        if i in visitando:
            raise CicloNaBom("Ciclo na BOM", caminho=list(caminho + (i,)))
        if nivel.get(i, -1) >= n:
            return
        nivel[i] = n
        bom = obter_bom(i)
        if bom is None:
            return
        visitando.add(i)
        for l in bom.linhas:
            _visitar(l.componente_id, n + 1, caminho + (i,))
        visitando.discard(i)

    for r in raizes:
        _visitar(r, 0, ())
    return sorted(nivel, key=lambda i: (nivel[i], i))


def rodar_mrp(e: EntradaMRP) -> ResultadoMRP:
    res = ResultadoMRP()
    fim = e.hoje + timedelta(days=e.horizonte_dias)

    # bruto[item][data] = Counter(origem -> quantidade)
    bruto: dict[int, dict[date, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for d in e.demandas:
        if d.quantidade <= 0:
            continue
        dia = max(d.data, e.hoje)
        if dia > fim:
            res.alertas.append(f"Demanda além do horizonte ignorada: item {d.item_id} em {d.data}")
            continue
        bruto[d.item_id][dia][d.origem or "demanda"] += d.quantidade

    programado: dict[int, dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: D(0)))
    for r in e.recebimentos:
        programado[r.item_id][max(r.data, e.hoje)] += r.quantidade

    raizes = set(bruto) | set(e.itens_reposicao)
    for i in raizes:
        if i not in e.itens:
            raise KeyError(f"Item {i} sem dados de MRP")

    for iid in _ordem_por_nivel(raizes, e.obter_bom):
        item = e.itens[iid]
        bom = e.obter_bom(iid)
        seguranca = D(0) if item.politica == "sob_encomenda" else item.estoque_seguranca
        proj = e.estoque.get(iid, D(0))
        datas = sorted(set(bruto[iid]) | set(programado[iid]) | {e.hoje})

        for d in datas:
            proj += programado[iid].get(d, D(0))
            demanda_dia = bruto[iid].get(d, Counter())
            proj -= sum(demanda_dia.values(), D(0))
            if proj >= seguranca:
                continue
            liquida = seguranca - proj
            qtd = dimensionar_lote(liquida, item)
            proj += qtd
            liberar = d - timedelta(days=item.lead_time_dias)
            atrasada = liberar < e.hoje
            if atrasada:
                liberar = e.hoje
            origens = [o for o, _ in demanda_dia.most_common(5)] or ["reposição de estoque de segurança"]
            sug = SugestaoMRP(iid, "producao" if bom is not None else "compra", qtd, liberar, d, atrasada, origens)
            res.sugestoes.append(sug)
            if atrasada:
                res.alertas.append(f"Item {item.codigo or iid}: liberação deveria ter sido em {d - timedelta(days=item.lead_time_dias)} "
                                   f"(lead time {item.lead_time_dias}d) — prazo em risco")
            if bom is not None:                                      # demanda dependente, no início da produção
                for l in bom.linhas:
                    q = quantidade_componente(l, bom, qtd)
                    for o in origens:
                        bruto[l.componente_id][liberar][o] += q / len(origens)

    res.sugestoes.sort(key=lambda s: (s.liberar_em, s.item_id))
    return res
