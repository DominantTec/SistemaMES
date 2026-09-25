"""Programação de capacidade sobre as OPs reais. `reprogramar` replaneja TODA a fábrica a partir de agora
(OPs abertas, pelo restante) e grava as janelas; `simular` faz o mesmo sem gravar — é o que o agente usa para
responder "e se eu adiantar esta OP?" ou "e se a máquina X parar amanhã?"."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros import service as cadastros
from api.domains.cadastros.models import CentroTrabalho, Item
from api.domains.estoque import service as estoque
from api.domains.nucleo.erros import RegraViolada
from api.domains.pcp import agenda as ag
from api.domains.pcp.models import STATUS_ABERTOS, OrdemProducao

D = Decimal


def _centros(s: Session) -> list[ag.Centro]:
    return [ag.Centro(c.id, c.capacidade_horas_dia, c.eficiencia_pct, c.nome) for c in s.scalars(select(CentroTrabalho).where(CentroTrabalho.ativo))]


def _ordens_abertas(s: Session, incluir_planejadas: bool) -> list[OrdemProducao]:
    status = STATUS_ABERTOS if incluir_planejadas else tuple(x for x in STATUS_ABERTOS if x != "planejada")
    return list(s.scalars(select(OrdemProducao).options(selectinload(OrdemProducao.operacoes)).where(OrdemProducao.status.in_(status))).all())


def _plano(o: OrdemProducao) -> Optional[ag.OrdemPlan]:
    """Só programa o que falta: por operação, restante = quantidade da OP − boa já feita nela."""
    ops = []
    for op in o.operacoes:
        if op.status == "concluida":
            continue
        ops.append(ag.OpPlan(op.sequencia, op.centro_trabalho_id, op.setup_min if op.quantidade_boa == 0 else D(0), op.ciclo_seg))
    if not ops:
        return None
    return ag.OrdemPlan(o.id, o.restante, ops, o.prioridade, o.necessario_em)


def _agenda(s: Session, dias_uteis, centros_parados: Optional[dict[int, list[date]]], a_partir_de: datetime) -> ag.Agenda:
    agenda = ag.Agenda(_centros(s), dias_uteis=dias_uteis)
    for cid, dias in (centros_parados or {}).items():
        c = agenda.centros.get(cid)
        if c is None:
            raise RegraViolada(f"Centro {cid} inexistente")
        for d in dias:
            agenda.carga[(cid, d)] = c.capacidade_horas_dia                        # dia inteiro indisponível
    return agenda


def simular(s: Session, *, regra: str = "edd", a_partir_de: Optional[datetime] = None, incluir_planejadas: bool = True,
            dias_uteis=ag.DIAS_UTEIS_PADRAO, centros_parados: Optional[dict[int, list[date]]] = None,
            ordens_extras: Optional[list[ag.OrdemPlan]] = None, prioridade_override: Optional[dict[int, int]] = None,
            excluir: tuple[int, ...] = ()) -> tuple[ag.ResultadoAgenda, ag.Agenda]:
    inicio = a_partir_de or datetime.now().replace(minute=0, second=0, microsecond=0)
    agenda = _agenda(s, dias_uteis, centros_parados, inicio)
    planos = []
    for o in _ordens_abertas(s, incluir_planejadas):
        if o.id in excluir:
            continue
        p = _plano(o)
        if p is not None:
            if prioridade_override and o.id in prioridade_override:
                p.prioridade = prioridade_override[o.id]
            planos.append(p)
    planos += ordens_extras or []
    return ag.sequenciar(planos, agenda, inicio, regra), agenda


def reprogramar(s: Session, **kw) -> dict:
    res, agenda = simular(s, **kw)
    ordens = {o.id: o for o in _ordens_abertas(s, kw.get("incluir_planejadas", True))}
    for j in res.janelas:
        o = ordens.get(j.ordem_id)
        if o is None:
            continue
        for op in o.operacoes:
            if op.sequencia == j.sequencia:
                op.inicio_planejado, op.fim_planejado = j.inicio.astimezone(), j.fim.astimezone()
    for oid, o in ordens.items():
        js = [j for j in res.janelas if j.ordem_id == oid]
        if js:
            o.inicio_planejado, o.fim_planejado = min(j.inicio for j in js).astimezone(), max(j.fim for j in js).astimezone()
    s.flush()
    return {"ordens": len(ordens), "janelas": len(res.janelas), "atrasos": res.atrasos}


def carga(s: Session, desde: date, ate: date, **kw) -> list[dict]:
    _, agenda = simular(s, **kw)
    return ag.carga_por_centro(agenda, desde, ate)


def promessa_entrega(s: Session, item_id: int, quantidade: Decimal, *, hoje: Optional[datetime] = None) -> dict:
    """ATP/CTP: entrega do estoque disponível hoje; senão, simula uma OP nova NO FIM da fila (sem furar as existentes)
    e soma o lead time de compra dos componentes que faltam."""
    quantidade = D(quantidade)
    inicio = hoje or datetime.now().replace(minute=0, second=0, microsecond=0)
    item = cadastros.obter_item(s, item_id)
    disp = estoque.posicao(s, item_id).disponivel
    if disp >= quantidade:
        return {"data_prometida": inicio.date(), "origem": "estoque", "disponivel": float(disp), "detalhe": "Atende do estoque disponível"}
    roteiro = cadastros.roteiro_vigente(s, item_id)
    if roteiro is None:
        raise RegraViolada(f"Item '{item.codigo}' sem roteiro vigente e sem estoque: não há como prometer")
    produzir = quantidade - max(disp, D(0))
    # material: componentes sem saldo empurram o início pelo maior lead time de compra
    espera_material, faltas = 0, []
    bom = cadastros.obter_bom_dados(s)(item_id)
    if bom is not None:
        from api.domains.cadastros.bom import quantidade_componente
        for l in bom.linhas:
            need = quantidade_componente(l, bom, produzir)
            comp_disp = max(estoque.posicao(s, l.componente_id).disponivel, D(0))
            if comp_disp < need:
                comp = cadastros.obter_item(s, l.componente_id)
                espera_material = max(espera_material, comp.lead_time_dias)
                faltas.append({"item": comp.codigo, "falta": float(need - comp_disp), "lead_time_dias": comp.lead_time_dias})
    ini = inicio + timedelta(days=espera_material)
    extra = ag.OrdemPlan(-1, produzir, [ag.OpPlan(r.sequencia, r.centro_trabalho_id, r.setup_min, r.ciclo_seg) for r in roteiro.operacoes],
                         prioridade=-999, necessario_em=date.max)
    res, _ = simular(s, a_partir_de=inicio, regra="prioridade", ordens_extras=[extra])
    fim = res.fim_da_ordem(-1)
    fim = max(fim, ini) if fim else ini
    return {"data_prometida": fim.date(), "origem": "producao", "quantidade_a_produzir": float(produzir), "espera_material_dias": espera_material,
            "faltas_material": faltas, "detalhe": "Simulada no fim da fila atual, respeitando a capacidade dos centros"}
