"""Ordens de produção (ERP): planejada → firme → liberada → em_execucao → encerrada (ou cancelada).

- criar: congela BOM e roteiro vigentes (snapshot) e cria as operações;
- liberar: reserva materiais (sem bloquear — devolve as FALTAS) e cria a sombra no chão de fábrica legado;
- apontar: ledger de produção; na ÚLTIMA operação faz o backflush (consome componentes, dá entrada do acabado);
  refugo de operação intermediária consome material na hora (a peça foi perdida); o apontamento vem na UNIDADE DA MÁQUINA
  (m, kg, m², peça…) e é convertido para a do item por `fator_item` (ver migration 0010);
- encerra sozinha quando a última operação atinge a quantidade; ao encerrar, o que ficou em processo (WIP) é baixado como refugo;
- toda mudança trava a linha da OP (`FOR UPDATE`): apontamentos/encerramentos simultâneos não perdem atualização.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros import service as cadastros
from api.domains.cadastros.bom import quantidade_componente
from api.domains.cadastros.models import CentroTrabalho, Item
from api.domains.estoque import service as estoque
from api.domains.nucleo import outbox
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada
from api.domains.pcp import legado
from api.domains.pcp.eventos import OPCancelada, OPConcluida, OPLiberada, ProducaoApontada
from api.domains.pcp.models import STATUS_ABERTOS, Apontamento, OrdemOperacao, OrdemProducao

D = Decimal
Q4 = D("0.0001")
# Tolerância de excesso no apontamento MANUAL: boas de uma operação até quantidade × (1 + tol %). Cobre o "faz uma a mais p/ o refugo"
# e barra o erro de digitação (1000 em vez de 100). O contador da máquina (origem 'mes') nunca é barrado: a máquina manda.
# `OP_TOLERANCIA_EXCESSO_PCT=-1` desliga a trava.
TOLERANCIA_EXCESSO_PCT = D(os.getenv("OP_TOLERANCIA_EXCESSO_PCT", "10"))
DOC = "ordem_producao"
TRANSICOES = {
    "planejada": {"firme", "liberada", "cancelada"},
    "firme": {"liberada", "cancelada"},
    "liberada": {"em_execucao", "encerrada", "cancelada"},
    "em_execucao": {"encerrada", "cancelada"},
    "encerrada": set(),
    "cancelada": set(),
}


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def obter(s: Session, ordem_id: int, *, travar: bool = False) -> OrdemProducao:
    """`travar=True` (FOR UPDATE) serializa quem muda a mesma OP: o segundo espera o primeiro commitar e relê o estado novo."""
    stmt = select(OrdemProducao).options(selectinload(OrdemProducao.operacoes)).where(OrdemProducao.id == ordem_id)
    if travar:
        stmt = stmt.with_for_update()
    o = s.scalar(stmt)
    if o is None:
        raise NaoEncontrado(f"Ordem de produção {ordem_id} não encontrada")
    return o


def listar(s: Session, *, status: Optional[str] = None, item_id: Optional[int] = None, abertas: bool = False,
           limit: int = 200, offset: int = 0) -> Sequence[OrdemProducao]:
    stmt = (select(OrdemProducao).options(selectinload(OrdemProducao.operacoes))
            .order_by(OrdemProducao.necessario_em.asc().nulls_last(), OrdemProducao.id.desc()).limit(limit).offset(offset))
    if status:
        stmt = stmt.where(OrdemProducao.status == status)
    if abertas:
        stmt = stmt.where(OrdemProducao.status.in_(STATUS_ABERTOS))
    if item_id:
        stmt = stmt.where(OrdemProducao.item_id == item_id)
    return s.scalars(stmt).all()


def _numero(s: Session) -> str:
    n = s.scalar(text("SELECT nextval('erp.seq_ordem_producao')"))
    return f"OP-{n:06d}"


def criar(s: Session, *, item_id: int, quantidade: Decimal, necessario_em: Optional[date] = None, prioridade: int = 0,
          origem: str = "manual", pedido_venda_id: Optional[int] = None, observacoes: Optional[str] = None) -> OrdemProducao:
    quantidade = D(quantidade)
    if quantidade <= 0:
        raise RegraViolada("Quantidade da OP deve ser positiva")
    item = cadastros.obter_item(s, item_id)
    if not item.ativo:
        raise RegraViolada(f"Item '{item.codigo}' está inativo")
    if item.tipo in ("materia_prima", "servico"):
        raise RegraViolada(f"Item do tipo '{item.tipo}' não se produz")
    roteiro = cadastros.roteiro_vigente(s, item_id)
    if roteiro is None:
        raise RegraViolada(f"Item '{item.codigo}' não tem roteiro vigente — publique um roteiro antes de abrir OP")
    bom = cadastros.bom_vigente(s, item_id)
    o = OrdemProducao(numero=_numero(s), item_id=item_id, quantidade=quantidade, necessario_em=necessario_em, prioridade=prioridade,
                      origem=origem, pedido_venda_id=pedido_venda_id, observacoes=observacoes,
                      bom_id=bom.id if bom else None, roteiro_id=roteiro.id)
    o.operacoes = [OrdemOperacao(sequencia=r.sequencia, centro_trabalho_id=r.centro_trabalho_id, descricao=r.descricao,
                                 setup_min=r.setup_min, ciclo_seg=r.ciclo_seg, fator_item=r.fator_item) for r in roteiro.operacoes]
    s.add(o)
    s.flush()
    return o


def _mudar(o: OrdemProducao, novo: str) -> None:
    if novo not in TRANSICOES[o.status]:
        raise Conflito(f"Transição inválida: '{o.status}' → '{novo}'")
    o.status = novo


def firmar(s: Session, ordem_id: int) -> OrdemProducao:
    o = obter(s, ordem_id, travar=True)
    _mudar(o, "firme")
    s.flush()
    return o


def _consumo_previsto(s: Session, o: OrdemProducao, quantidade: Decimal) -> list[tuple[int, Decimal]]:
    """Componentes (nível 1 da BOM congelada) e quanto consumir para `quantidade` do acabado."""
    if o.bom_id is None:
        return []
    bom = cadastros.bom_dados_por_id(s, o.bom_id)                     # a BOM CONGELADA na criação, não a vigente de hoje
    if bom is None:
        return []
    return sorted(((l.componente_id, quantidade_componente(l, bom, quantidade)) for l in bom.linhas), key=lambda x: x[0])


def liberar(s: Session, ordem_id: int) -> tuple[OrdemProducao, list[dict]]:
    """Libera para o chão de fábrica. Reserva o que houver de material e devolve as faltas (não bloqueia)."""
    o = obter(s, ordem_id, travar=True)
    _mudar(o, "liberada")
    faltas = []
    consumo = _consumo_previsto(s, o, o.restante)
    estoque.travar_itens(s, [c for c, _ in consumo])              # o "disponível" lido a seguir é o verdadeiro (outra OP não reserva junto)
    for comp_id, qtd in consumo:
        disp = max(estoque.posicao(s, comp_id).disponivel, D(0))
        reservar = min(disp, qtd)
        if reservar > 0:
            estoque.reservar(s, item_id=comp_id, quantidade=reservar, doc_tipo=DOC, doc_id=o.id)
        if reservar < qtd:
            item = s.get(Item, comp_id)
            faltas.append({"item_id": comp_id, "codigo": item.codigo, "necessario": float(qtd), "reservado": float(reservar),
                           "falta": float(qtd - reservar)})
    legado.criar_sombra(s, o)
    outbox.registrar(s, OPLiberada(ordem_id=o.id, numero=o.numero, item_id=o.item_id, quantidade=float(o.quantidade), faltas=faltas))
    s.flush()
    return o, faltas


def _q(x: Decimal) -> Decimal:
    return D(x).quantize(Q4)


def _converter(op: OrdemOperacao, boa: Decimal, refugo: Decimal, unidade: str) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """(medida_boa, medida_refugo, item_boa, item_refugo). `unidade` diz em que grandeza `boa/refugo` chegaram:
    'maquina' = a da saída do centro (m, kg, m², peça…) → item = medida × fator_item; 'item' = já na unidade do item."""
    f = D(op.fator_item or 1)
    if unidade == "item":
        return _q(boa / f), _q(refugo / f), _q(boa), _q(refugo)
    if unidade != "maquina":
        raise RegraViolada("unidade deve ser 'maquina' ou 'item'")
    return _q(boa), _q(refugo), _q(boa * f), _q(refugo * f)


def apontar(s: Session, ordem_id: int, sequencia: int, boa: Decimal = D(0), refugo: Decimal = D(0), *,
            origem: str = "manual", usuario: Optional[str] = None, observacao: Optional[str] = None, unidade: str = "maquina",
            contador_boa: Optional[Decimal] = None, contador_refugo: Optional[Decimal] = None) -> Apontamento:
    """Lança produção numa operação. `boa/refugo` na unidade da MÁQUINA por padrão (o que o operador lê no painel);
    o ledger, o estoque e o custo trabalham na unidade do ITEM (convertida por `fator_item`)."""
    boa, refugo = D(boa), D(refugo)
    if boa < 0 or refugo < 0 or boa + refugo <= 0:
        raise RegraViolada("Apontamento exige quantidade positiva")
    o = obter(s, ordem_id, travar=True)
    if o.status == "liberada":
        _mudar(o, "em_execucao")
        o.inicio_real = _agora()
    elif o.status != "em_execucao":
        raise Conflito(f"OP '{o.status}' não aceita apontamento (libere-a antes)")
    op = next((x for x in o.operacoes if x.sequencia == sequencia), None)
    if op is None:
        raise RegraViolada(f"Operação {sequencia} não existe na OP {o.numero}")
    m_boa, m_ref, boa, refugo = _converter(op, boa, refugo, unidade)
    if boa + refugo <= 0:
        raise RegraViolada("Apontamento menor que a menor fração da unidade do item (revise o fator da operação)")
    if origem != "mes" and TOLERANCIA_EXCESSO_PCT >= 0:
        limite = _q(o.quantidade * (D(1) + TOLERANCIA_EXCESSO_PCT / D(100)))
        if op.quantidade_boa + boa > limite:
            raise RegraViolada(f"Apontamento passa da quantidade da OP: a operação {sequencia} já tem {op.quantidade_boa} e o limite é {limite} "
                               f"({o.quantidade} + tolerância de {TOLERANCIA_EXCESSO_PCT:g} %)", limite=float(limite), ja_apontado=float(op.quantidade_boa))
    anteriores = [x for x in o.operacoes if x.sequencia < sequencia]
    if anteriores and origem != "mes":               # só processa o que a operação anterior já entregou (WIP); o contador da máquina manda

        disponivel = anteriores[-1].quantidade_boa - op.quantidade_boa - op.quantidade_refugo
        if boa + refugo > disponivel:
            raise RegraViolada(f"A operação {sequencia} só tem {disponivel} peça(s) vindas da operação {anteriores[-1].sequencia}",
                               disponivel=float(disponivel))
    if op.status == "pendente":
        op.status, op.inicio_real = "em_execucao", _agora()
    centro = s.get(CentroTrabalho, op.centro_trabalho_id)
    ap = Apontamento(operacao_id=op.id, quantidade_boa=boa, quantidade_refugo=refugo, origem=origem, usuario=usuario, observacao=observacao,
                     medida_boa=m_boa, medida_refugo=m_ref, unidade_medida=centro.unidade_saida if centro else None,
                     contador_boa=contador_boa, contador_refugo=contador_refugo)
    s.add(ap)
    op.quantidade_boa += boa
    op.quantidade_refugo += refugo
    o.quantidade_refugo += refugo
    ultima = op.sequencia == max(x.sequencia for x in o.operacoes)
    if op.quantidade_boa >= o.quantidade and op.status != "concluida":
        op.status, op.fim_real = "concluida", _agora()
    if ultima:
        o.quantidade_produzida += boa
        _backflush(s, o, boa, refugo, usuario)
    elif refugo > 0:                                 # a peça perdida numa operação intermediária já gastou o material
        _consumir_material(s, o, refugo, usuario, f"Refugo op {op.sequencia} {o.numero}")
    s.flush()
    outbox.registrar(s, ProducaoApontada(ordem_id=o.id, operacao_id=op.id, sequencia=op.sequencia, quantidade_boa=float(boa),
                                         quantidade_refugo=float(refugo), origem=origem))
    if ultima and o.quantidade_produzida >= o.quantidade:
        _encerrar(s, o, usuario)
    return ap


def _consumir_material(s: Session, o: OrdemProducao, quantidade: Decimal, usuario: Optional[str], observacao: str) -> None:
    """Baixa os componentes (BOM congelada) de `quantidade` do acabado, sempre em ordem de id (sem deadlock entre OPs)."""
    consumo = _consumo_previsto(s, o, quantidade)
    estoque.travar_itens(s, [c for c, _ in consumo] + [o.item_id])
    for comp_id, qtd in consumo:
        if qtd > 0:
            estoque.registrar_movimento(s, item_id=comp_id, quantidade=qtd, tipo="saida_producao", doc_tipo=DOC, doc_id=o.id,
                                        custo_unitario=estoque.custo_medio(s, comp_id),   # custo REAL consumido (base do custo da OP)
                                        usuario=usuario, permitir_negativo=True,          # produção real não pode ser barrada por saldo
                                        observacao=observacao)


def _backflush(s: Session, o: OrdemProducao, boa: Decimal, refugo: Decimal, usuario: Optional[str]) -> None:
    """Consome componentes por (boa + refugo) — refugo também gastou material — e dá entrada do acabado (só as boas)."""
    _consumir_material(s, o, boa + refugo, usuario, f"Backflush {o.numero}")
    if boa > 0:
        estoque.registrar_movimento(s, item_id=o.item_id, quantidade=boa, tipo="entrada_producao", doc_tipo=DOC, doc_id=o.id,
                                    custo_unitario=cadastros.custo_unitario(s, o.item_id), usuario=usuario,
                                    lote_codigo=o.numero if s.get(Item, o.item_id).controla_lote else None,
                                    observacao=f"Produção {o.numero}")
    # a reserva de material vai sendo consumida: refaz para o que ainda falta produzir
    estoque.cancelar_reservas(s, DOC, o.id)
    if o.status in ("liberada", "em_execucao") and o.restante > 0:
        for comp_id, qtd in _consumo_previsto(s, o, o.restante):
            disp = max(estoque.posicao(s, comp_id).disponivel, D(0))
            if min(disp, qtd) > 0:
                estoque.reservar(s, item_id=comp_id, quantidade=min(disp, qtd), doc_tipo=DOC, doc_id=o.id)


def em_processo(o: OrdemProducao) -> Decimal:
    """Peças boas da 1ª operação que não chegaram ao fim nem foram refugadas depois — ficaram paradas no meio do roteiro."""
    ops = sorted(o.operacoes, key=lambda x: x.sequencia)
    if len(ops) < 2:
        return D(0)
    return max(ops[0].quantidade_boa - sum((x.quantidade_refugo for x in ops[1:]), D(0)) - ops[-1].quantidade_boa, D(0))


def _encerrar(s: Session, o: OrdemProducao, usuario: Optional[str] = None) -> None:
    wip = em_processo(o)
    if wip > 0:                                       # não vão mais virar produto: o material que consumiram vira refugo
        _consumir_material(s, o, wip, usuario, f"Encerramento {o.numero}: {wip} em processo baixadas como refugo")
        o.quantidade_refugo += wip
    _mudar(o, "encerrada")
    o.fim_real = _agora()
    estoque.cancelar_reservas(s, DOC, o.id)
    for op in o.operacoes:
        if op.status != "concluida":
            op.status, op.fim_real = "concluida", _agora()
    outbox.registrar(s, OPConcluida(ordem_id=o.id, numero=o.numero, item_id=o.item_id, quantidade_produzida=float(o.quantidade_produzida),
                                    quantidade_refugo=float(o.quantidade_refugo), pedido_venda_id=o.pedido_venda_id))
    s.flush()


def _tem_producao(o: OrdemProducao) -> bool:
    return any(op.quantidade_boa > 0 or op.quantidade_refugo > 0 for op in o.operacoes)


def encerrar(s: Session, ordem_id: int, usuario: Optional[str] = None) -> OrdemProducao:
    """Encerramento manual (short close): aceita produzir menos do que o planejado."""
    o = obter(s, ordem_id, travar=True)
    if o.status not in ("liberada", "em_execucao"):
        raise Conflito(f"OP '{o.status}' não pode ser encerrada")
    if not _tem_producao(o):
        raise Conflito("OP sem produção apontada: cancele em vez de encerrar")
    _encerrar(s, o, usuario)
    return o


def cancelar(s: Session, ordem_id: int) -> OrdemProducao:
    o = obter(s, ordem_id, travar=True)
    if _tem_producao(o):
        raise Conflito("OP com produção apontada não pode ser cancelada — encerre-a")
    _mudar(o, "cancelada")
    estoque.cancelar_reservas(s, DOC, o.id)
    legado.cancelar_sombra(s, o)
    outbox.registrar(s, OPCancelada(ordem_id=o.id, numero=o.numero))
    s.flush()
    return o
