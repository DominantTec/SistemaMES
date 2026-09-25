"""Programação de capacidade finita (forward scheduling) — lógica PURA.

Cada centro de trabalho tem `capacidade_horas_dia` úteis por dia (turno) e uma eficiência (OEE de planejamento);
uma operação ocupa `(setup + quantidade × ciclo) / eficiência` horas de capacidade. Operações da mesma ordem são
sequenciais; ordens diferentes competem pelo centro (quem entra primeiro, segundo a regra, pega o horário).
Não faz "back-filling" de buracos — simples, previsível e explicável (importante para o agente justificar).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Iterable, Optional

D = Decimal
HORA_INICIO = time(8, 0)
DIAS_UTEIS_PADRAO = frozenset({0, 1, 2, 3, 4})           # seg–sex
MAX_DIAS = 3650


class SemCapacidade(ValueError):
    pass


@dataclass(frozen=True)
class Centro:
    id: int
    capacidade_horas_dia: Decimal = D(8)
    eficiencia_pct: Decimal = D(85)
    nome: str = ""


@dataclass(frozen=True)
class OpPlan:
    sequencia: int
    centro_id: int
    setup_min: Decimal = D(0)
    ciclo_seg: Decimal = D(0)


@dataclass
class OrdemPlan:
    id: int
    quantidade: Decimal
    operacoes: list[OpPlan]
    prioridade: int = 0
    necessario_em: Optional[date] = None


@dataclass(frozen=True)
class JanelaOp:
    ordem_id: int
    sequencia: int
    centro_id: int
    inicio: datetime
    fim: datetime
    horas: Decimal


@dataclass
class ResultadoAgenda:
    janelas: list[JanelaOp] = field(default_factory=list)
    atrasos: list[dict] = field(default_factory=list)

    def fim_da_ordem(self, ordem_id: int) -> Optional[datetime]:
        fins = [j.fim for j in self.janelas if j.ordem_id == ordem_id]
        return max(fins) if fins else None


def duracao_horas(op: OpPlan, quantidade: Decimal, eficiencia_pct: Decimal) -> Decimal:
    if eficiencia_pct <= 0:
        raise SemCapacidade("Eficiência do centro deve ser > 0")
    return (op.setup_min / D(60) + quantidade * op.ciclo_seg / D(3600)) / (eficiencia_pct / D(100))


class Agenda:
    def __init__(self, centros: Iterable[Centro], dias_uteis: frozenset[int] = DIAS_UTEIS_PADRAO,
                 carga_inicial: Optional[dict[tuple[int, date], Decimal]] = None):
        self.centros = {c.id: c for c in centros}
        self.dias_uteis = dias_uteis
        self.carga: dict[tuple[int, date], Decimal] = dict(carga_inicial or {})   # horas já ocupadas por (centro, dia)

    def _inicio_do_dia(self, d: date) -> datetime:
        return datetime.combine(d, HORA_INICIO)

    def alocar(self, centro_id: int, a_partir_de: datetime, horas: Decimal) -> tuple[datetime, datetime]:
        """Reserva `horas` no centro, dia útil a dia útil, a partir de `a_partir_de`. Devolve (início, fim)."""
        c = self.centros.get(centro_id)
        if c is None or c.capacidade_horas_dia <= 0:
            raise SemCapacidade(f"Centro {centro_id} inexistente ou sem capacidade")
        if horas <= 0:
            return a_partir_de, a_partir_de
        restante, inicio, fim = horas, None, a_partir_de
        d = a_partir_de.date()
        for _ in range(MAX_DIAS):
            if d.weekday() in self.dias_uteis:
                usado = self.carga.get((centro_id, d), D(0))
                if d == a_partir_de.date():          # no primeiro dia, não começa antes do horário pedido
                    offset = D((a_partir_de - self._inicio_do_dia(d)).total_seconds()) / D(3600)
                    usado = max(usado, offset)
                livre = c.capacidade_horas_dia - usado
                if livre > 0:
                    tomar = min(livre, restante)
                    ini_slice = self._inicio_do_dia(d) + timedelta(hours=float(usado))
                    fim = ini_slice + timedelta(hours=float(tomar))
                    inicio = inicio or ini_slice
                    self.carga[(centro_id, d)] = usado + tomar
                    restante -= tomar
                    if restante <= 0:
                        return inicio, fim
            d += timedelta(days=1)
        raise SemCapacidade("Não há capacidade no horizonte de 10 anos")

    def agendar(self, ordem: OrdemPlan, a_partir_de: datetime) -> list[JanelaOp]:
        janelas, cursor = [], a_partir_de
        for op in sorted(ordem.operacoes, key=lambda o: o.sequencia):
            c = self.centros.get(op.centro_id)
            if c is None:
                raise SemCapacidade(f"Centro {op.centro_id} da operação {op.sequencia} não cadastrado")
            horas = duracao_horas(op, ordem.quantidade, c.eficiencia_pct)
            ini, fim = self.alocar(op.centro_id, cursor, horas)
            janelas.append(JanelaOp(ordem.id, op.sequencia, op.centro_id, ini, fim, horas))
            cursor = fim
        return janelas


REGRAS = {
    "edd": lambda o: (o.necessario_em or date.max, -o.prioridade, o.id),          # menor prazo primeiro
    "prioridade": lambda o: (-o.prioridade, o.necessario_em or date.max, o.id),
    "spt": lambda o: (sum((op.setup_min / D(60) + o.quantidade * op.ciclo_seg / D(3600) for op in o.operacoes), D(0)), o.id),
}


def sequenciar(ordens: list[OrdemPlan], agenda: Agenda, a_partir_de: datetime, regra: str = "edd") -> ResultadoAgenda:
    if regra not in REGRAS:
        raise ValueError(f"Regra desconhecida: {regra} (use {sorted(REGRAS)})")
    res = ResultadoAgenda()
    for o in sorted(ordens, key=REGRAS[regra]):
        js = agenda.agendar(o, a_partir_de)
        res.janelas += js
        if o.necessario_em and js and js[-1].fim.date() > o.necessario_em:
            res.atrasos.append({"ordem_id": o.id, "fim": js[-1].fim, "necessario_em": o.necessario_em,
                                "dias_atraso": (js[-1].fim.date() - o.necessario_em).days})
    return res


def carga_por_centro(agenda: Agenda, desde: date, ate: date) -> list[dict]:
    """Linhas (centro, dia) com horas ocupadas, capacidade e utilização — insumo do mapa de calor de carga."""
    linhas = []
    for (cid, d), h in sorted(agenda.carga.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        if desde <= d <= ate:
            cap = agenda.centros[cid].capacidade_horas_dia
            linhas.append({"centro_id": cid, "dia": d, "horas": h, "capacidade": cap, "utilizacao_pct": (h / cap * 100) if cap else D(0)})
    return linhas
