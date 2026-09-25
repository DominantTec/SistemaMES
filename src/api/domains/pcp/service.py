"""Ordens de produção (ERP): planejada → firme → liberada → em_execucao → encerrada (ou cancelada).

- criar: congela BOM e roteiro vigentes (snapshot) e cria as operações;
- liberar: reserva materiais (sem bloquear — devolve as FALTAS) e cria a sombra no chão de fábrica legado;
- apontar: ledger de produção; na ÚLTIMA operação faz o backflush (consome componentes, dá entrada do acabado);
- encerra sozinha quando a última operação atinge a quantidade.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros import service as cadastros
from api.domains.cadastros.bom import quantidade_componente
from api.domains.cadastros.models import Item
from api.domains.estoque import service as estoque
from api.domains.nucleo import outbox
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada
from api.domains.pcp import legado
from api.domains.pcp.eventos import OPCancelada, OPConcluida, OPLiberada, ProducaoApontada
from api.domains.pcp.models import STATUS_ABERTOS, Apontamento, OrdemOperacao, OrdemProducao

D = Decimal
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


def obter(s: Session, ordem_id: int) -> OrdemProducao:
    o = s.scalar(select(OrdemProducao).options(selectinload(OrdemProducao.operacoes)).where(OrdemProducao.id == ordem_id))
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
                                 setup_min=r.setup_min, ciclo_seg=r.ciclo_seg) for r in roteiro.operacoes]
    s.add(o)
    s.flush()
    return o


def _mudar(o: OrdemProducao, novo: str) -> None:
    if novo not in TRANSICOES[o.status]:
        raise Conflito(f"Transição inválida: '{o.status}' → '{novo}'")
    o.status = novo


def firmar(s: Session, ordem_id: int) -> OrdemProducao:
    o = obter(s, ordem_id)
    _mudar(o, "firme")
    s.flush()
    return o


def _consumo_previsto(s: Session, o: OrdemProducao, quantidade: Decimal) -> list[tuple[int, Decimal]]:
    """Componentes (nível 1 da BOM congelada) e quanto consumir para `quantidade` do acabado."""
    if o.bom_id is None:
        return []
    bom = cadastros.obter_bom_dados(s)(o.item_id)
    if bom is None:
        return []
    return [(l.componente_id, quantidade_componente(l, bom, quantidade)) for l in bom.linhas]


def liberar(s: Session, ordem_id: int) -> tuple[OrdemProducao, list[dict]]:
    """Libera para o chão de fábrica. Reserva o que houver de material e devolve as faltas (não bloqueia)."""
    o = obter(s, ordem_id)
    _mudar(o, "liberada")
    faltas = []
    for comp_id, qtd in _consumo_previsto(s, o, o.restante):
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


def apontar(s: Session, ordem_id: int, sequencia: int, boa: Decimal = D(0), refugo: Decimal = D(0), *,
            origem: str = "manual", usuario: Optional[str] = None, observacao: Optional[str] = None) -> Apontamento:
    boa, refugo = D(boa), D(refugo)
    if boa < 0 or refugo < 0 or boa + refugo <= 0:
        raise RegraViolada("Apontamento exige quantidade positiva")
    o = obter(s, ordem_id)
    if o.status == "liberada":
        _mudar(o, "em_execucao")
        o.inicio_real = _agora()
    elif o.status != "em_execucao":
        raise Conflito(f"OP '{o.status}' não aceita apontamento (libere-a antes)")
    op = next((x for x in o.operacoes if x.sequencia == sequencia), None)
    if op is None:
        raise RegraViolada(f"Operação {sequencia} não existe na OP {o.numero}")
    anteriores = [x for x in o.operacoes if x.sequencia < sequencia]
    if anteriores and origem != "mes":               # só processa o que a operação anterior já entregou (WIP); o contador da máquina manda

        disponivel = anteriores[-1].quantidade_boa - op.quantidade_boa - op.quantidade_refugo
        if boa + refugo > disponivel:
            raise RegraViolada(f"A operação {sequencia} só tem {disponivel} peça(s) vindas da operação {anteriores[-1].sequencia}",
                               disponivel=float(disponivel))
    if op.status == "pendente":
        op.status, op.inicio_real = "em_execucao", _agora()
    ap = Apontamento(operacao_id=op.id, quantidade_boa=boa, quantidade_refugo=refugo, origem=origem, usuario=usuario, observacao=observacao)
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
    s.flush()
    outbox.registrar(s, ProducaoApontada(ordem_id=o.id, operacao_id=op.id, sequencia=op.sequencia, quantidade_boa=float(boa),
                                         quantidade_refugo=float(refugo), origem=origem))
    if ultima and o.quantidade_produzida >= o.quantidade:
        _encerrar(s, o)
    return ap


def _backflush(s: Session, o: OrdemProducao, boa: Decimal, refugo: Decimal, usuario: Optional[str]) -> None:
    """Consome componentes por (boa + refugo) — refugo também gastou material — e dá entrada do acabado (só as boas)."""
    total = boa + refugo
    for comp_id, qtd in _consumo_previsto(s, o, total):
        if qtd > 0:
            estoque.registrar_movimento(s, item_id=comp_id, quantidade=qtd, tipo="saida_producao", doc_tipo=DOC, doc_id=o.id,
                                        custo_unitario=estoque.custo_medio(s, comp_id),   # custo REAL consumido (base do custo da OP)
                                        usuario=usuario, permitir_negativo=True,          # produção real não pode ser barrada por saldo
                                        observacao=f"Backflush {o.numero}")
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


def _encerrar(s: Session, o: OrdemProducao) -> None:
    _mudar(o, "encerrada")
    o.fim_real = _agora()
    estoque.cancelar_reservas(s, DOC, o.id)
    for op in o.operacoes:
        if op.status != "concluida":
            op.status, op.fim_real = "concluida", _agora()
    outbox.registrar(s, OPConcluida(ordem_id=o.id, numero=o.numero, item_id=o.item_id, quantidade_produzida=float(o.quantidade_produzida),
                                    quantidade_refugo=float(o.quantidade_refugo), pedido_venda_id=o.pedido_venda_id))
    s.flush()


def encerrar(s: Session, ordem_id: int) -> OrdemProducao:
    """Encerramento manual (short close): aceita produzir menos do que o planejado."""
    o = obter(s, ordem_id)
    if o.status not in ("liberada", "em_execucao"):
        raise Conflito(f"OP '{o.status}' não pode ser encerrada")
    if o.quantidade_produzida <= 0 and o.quantidade_refugo <= 0:
        raise Conflito("OP sem produção apontada: cancele em vez de encerrar")
    _encerrar(s, o)
    return o


def cancelar(s: Session, ordem_id: int) -> OrdemProducao:
    o = obter(s, ordem_id)
    if o.quantidade_produzida > 0 or o.quantidade_refugo > 0:
        raise Conflito("OP com produção apontada não pode ser cancelada — encerre-a")
    _mudar(o, "cancelada")
    estoque.cancelar_reservas(s, DOC, o.id)
    legado.cancelar_sombra(s, o)
    outbox.registrar(s, OPCancelada(ordem_id=o.id, numero=o.numero))
    s.flush()
    return o
