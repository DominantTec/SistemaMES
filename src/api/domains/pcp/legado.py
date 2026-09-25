"""Ponte com o chão de fábrica LEGADO (tb_ordem_producao / tb_ihm).

A OP do ERP é o mestre. Ao liberar, cria-se uma "sombra" em `tb_ordem_producao` para que as telas de linha/painel/TV
(que leem o legado) continuem funcionando; e `sincronizar_producao` lê os contadores da sombra (alimentados pelo CLP via
coletor) e os converte em apontamentos do ERP — assim a produção medida pela máquina vira estoque e custo sem digitação.

O contador é BRUTO (pulsos do CLP). Cadeia de conversão: contador ×`centro.fator_contador` → unidade de saída da máquina (m, kg, peça…)
×`operacao.fator_item` → unidade do item (ver migration 0010). A última leitura fica em `erp.mes_leitura`: se o contador cair
(CLP reiniciado, troca de turno) a leitura nova é tratada como recomeço e conta inteira — nenhuma peça é perdida.
"""
from __future__ import annotations

import math
from decimal import Decimal
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from api.domains.cadastros.models import CentroTrabalho, Item
from api.domains.pcp.models import STATUS_ABERTOS, Apontamento, MesLeitura, OrdemOperacao, OrdemProducao

D = Decimal


def _linha_da_ihm(s: Session, id_ihm: int) -> Optional[int]:
    return s.scalar(text("SELECT id_linha_producao FROM tb_ihm WHERE id_ihm = :i"), {"i": id_ihm})


def _operacao_medida(s: Session, ordem: OrdemProducao) -> Optional[OrdemOperacao]:
    """A operação cujo centro está ligado a uma máquina física (IHM). Havendo várias, a última do roteiro (a que fecha a peça)."""
    ihms = dict(s.execute(select(CentroTrabalho.id, CentroTrabalho.id_ihm).where(CentroTrabalho.id_ihm.is_not(None))).all())
    com_ihm = [o for o in ordem.operacoes if o.centro_trabalho_id in ihms]
    return com_ihm[-1] if com_ihm else None


def criar_sombra(s: Session, ordem: OrdemProducao) -> Optional[int]:
    """Cria a OP sombra no legado. Sem máquina física no roteiro, não há o que espelhar (devolve None)."""
    op = _operacao_medida(s, ordem)
    if op is None:
        return None
    id_ihm = s.scalar(select(CentroTrabalho.id_ihm).where(CentroTrabalho.id == op.centro_trabalho_id))
    linha = _linha_da_ihm(s, id_ihm)
    if linha is None:
        return None
    item = s.get(Item, ordem.item_id)
    centro = s.get(CentroTrabalho, op.centro_trabalho_id)
    # a meta da sombra é comparada com o contador BRUTO da máquina: converte a quantidade do item de volta para pulsos
    meta_bruta = max(1, math.ceil(ordem.quantidade / (D(op.fator_item or 1) * D(centro.fator_contador or 1))))
    id_legado = s.scalar(text(
        "INSERT INTO tb_ordem_producao (nu_numero_op, id_linha_producao, tx_peca, nu_quantidade, tx_status, nu_prioridade, tx_observacoes) "
        "VALUES (:n, :l, :p, :q, 'fila', :pr, :o) RETURNING id_ordem"),
        {"n": ordem.numero, "l": linha, "p": (item.descricao or item.codigo)[:100], "q": int(meta_bruta),
         "pr": ordem.prioridade, "o": f"ERP {ordem.numero}"})
    ordem.id_ordem_legado = id_legado
    s.flush()
    return id_legado


def cancelar_sombra(s: Session, ordem: OrdemProducao) -> None:
    if ordem.id_ordem_legado:
        s.execute(text("UPDATE tb_ordem_producao SET tx_status = 'cancelado' WHERE id_ordem = :i AND tx_status <> 'finalizado'"),
                  {"i": ordem.id_ordem_legado})


def _delta(atual: Decimal, ultimo: Decimal) -> Decimal:
    """Quanto o contador andou desde a última leitura. Contador que CAIU = reiniciado no CLP: a leitura nova conta inteira."""
    return atual - ultimo if atual >= ultimo else atual


def sincronizar_producao(s: Session) -> list[dict]:
    """Converte os contadores da sombra (`nu_produzido`, `nu_refugo`) em apontamentos do ERP (só o DELTA), já na unidade do item.
    Idempotente e seguro com várias execuções simultâneas (trava a OP; quem já está sendo tratada por outro é pulada).
    Devolve o que foi apontado."""
    from api.domains.pcp import service as op_service            # import tardio: service importa este módulo

    feitos = []
    ordens = s.scalars(select(OrdemProducao).where(OrdemProducao.status.in_(("liberada", "em_execucao")),
                                                   OrdemProducao.id_ordem_legado.is_not(None))
                       .order_by(OrdemProducao.id).with_for_update(skip_locked=True)).all()
    for o in ordens:
        row = s.execute(text("SELECT nu_produzido, nu_refugo FROM tb_ordem_producao WHERE id_ordem = :i"),
                        {"i": o.id_ordem_legado}).first()
        op = _operacao_medida(s, o)
        if row is None or op is None:
            continue
        leitura = s.get(MesLeitura, op.id)
        if leitura is None:
            leitura = MesLeitura(operacao_id=op.id, ultimo_boa=D(0), ultimo_refugo=D(0))
            s.add(leitura)
        c_boa, c_ref = D(row[0] or 0), D(row[1] or 0)
        d_boa, d_ref = _delta(c_boa, leitura.ultimo_boa), _delta(c_ref, leitura.ultimo_refugo)
        leitura.ultimo_boa, leitura.ultimo_refugo = c_boa, c_ref
        s.flush()
        if d_boa <= 0 and d_ref <= 0:
            continue
        centro = s.get(CentroTrabalho, op.centro_trabalho_id)
        f = D(centro.fator_contador or 1)
        ap = op_service.apontar(s, o.id, op.sequencia, d_boa * f, d_ref * f, origem="mes", usuario="coletor", unidade="maquina",
                                contador_boa=d_boa, contador_refugo=d_ref)
        feitos.append({"ordem_id": o.id, "numero": o.numero, "boa": float(ap.quantidade_boa), "refugo": float(ap.quantidade_refugo),
                       "medida_boa": float(ap.medida_boa), "medida_refugo": float(ap.medida_refugo), "unidade": ap.unidade_medida})
    return feitos
