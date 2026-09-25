"""Custos: padrão × real por ordem de produção e margem por pedido.

Custo REAL da OP = material consumido (movimentos `saida_producao` da OP, valorizados a custo médio) + máquina
(horas × custo/hora do centro; tempo teórico do que foi processado, até haver medição de tempo real).
Custo PADRÃO = BOM vigente × custo padrão dos itens + tempos do roteiro × custo/hora, para a quantidade produzida.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.cadastros import service as cadastros
from api.domains.cadastros.models import CentroTrabalho, Item
from api.domains.comercial import service as vendas
from api.domains.estoque import service as estoque
from api.domains.estoque.models import MovimentoEstoque
from api.domains.nucleo.erros import RegraViolada
from api.domains.pcp import service as ops
from api.domains.pcp.models import OrdemProducao

D = Decimal


def _f(x, casas=2):
    return None if x is None else round(float(x), casas)


def _horas_reais(op) -> Decimal:
    """Horas-máquina consumidas: tempo teórico do que foi de fato processado (boas + refugo). Quando houver medição de tempo
    real por operação (estados da máquina no MES), esta função passa a usá-la — a interface não muda."""
    return op.setup_min / D(60) + (op.quantidade_boa + op.quantidade_refugo) * op.ciclo_seg / D(3600)


def _horas_padrao(op, boa: Decimal) -> Decimal:
    return op.setup_min / D(60) + boa * op.ciclo_seg / D(3600)


def custo_ordem(s: Session, ordem_id: int) -> dict:
    o = ops.obter(s, ordem_id)
    boa, refugo = o.quantidade_produzida, o.quantidade_refugo
    if boa <= 0 and refugo <= 0:
        raise RegraViolada("A OP ainda não tem produção apontada: não há custo a apurar")
    centros = {c.id: c for c in s.scalars(select(CentroTrabalho).where(CentroTrabalho.id.in_({x.centro_trabalho_id for x in o.operacoes})))}

    # real
    mov = s.scalars(select(MovimentoEstoque).where(MovimentoEstoque.doc_tipo == ops.DOC, MovimentoEstoque.doc_id == o.id,
                                                   MovimentoEstoque.tipo == "saida_producao")).all()
    itens = {i.id: i for i in s.scalars(select(Item).where(Item.id.in_({m.item_id for m in mov})))} if mov else {}
    mat_real = sum(((-m.quantidade) * (m.custo_unitario if m.custo_unitario is not None else itens[m.item_id].custo_padrao) for m in mov), D(0))
    maq_real = sum((_horas_reais(x) * centros[x.centro_trabalho_id].custo_hora for x in o.operacoes), D(0))
    real = mat_real + maq_real

    # padrão (para o que foi efetivamente consumido/produzido: boas + refugo consomem material; máquina pelo tempo teórico do total processado)
    processado = boa + refugo
    mat_pad = cadastros.custo_unitario(s, o.item_id) * processado
    maq_pad = sum((_horas_padrao(x, processado) * centros[x.centro_trabalho_id].custo_hora for x in o.operacoes), D(0))
    padrao = mat_pad + maq_pad
    var = real - padrao
    return {"ordem_id": o.id, "numero": o.numero, "item_id": o.item_id, "status": o.status,
            "quantidade_boa": _f(boa), "quantidade_refugo": _f(refugo),
            "padrao": {"material": _f(mat_pad), "maquina": _f(maq_pad), "total": _f(padrao), "unitario": _f(padrao / boa, 4) if boa > 0 else None},
            "real": {"material": _f(mat_real), "maquina": _f(maq_real), "total": _f(real), "unitario": _f(real / boa, 4) if boa > 0 else None},
            "variacao": {"valor": _f(var), "pct": _f(var / padrao * 100) if padrao > 0 else None},
            "custo_do_refugo": _f(real * refugo / processado) if processado > 0 else 0.0}


def ordens(s: Session, *, limite: int = 100) -> list[dict]:
    out = []
    for o in ops.listar(s, limit=limite):
        if o.quantidade_produzida > 0 or o.quantidade_refugo > 0:
            try:
                out.append(custo_ordem(s, o.id))
            except RegraViolada:
                pass
    return out


def margem_pedido(s: Session, pedido_id: int) -> dict:
    p = vendas.obter(s, pedido_id)
    linhas, receita, custo = [], D(0), D(0)
    for i in p.itens:
        qtd = i.quantidade_atendida if i.quantidade_atendida > 0 else i.quantidade         # pedido ainda não expedido: estima pelo total
        cm = estoque.custo_medio(s, i.item_id)
        unit = cm if cm > 0 else cadastros.custo_unitario(s, i.item_id)
        rec = qtd * i.preco_unitario * (D(1) - i.desconto_pct / D(100))
        cst = qtd * unit
        receita, custo = receita + rec, custo + cst
        linhas.append({"item_id": i.item_id, "quantidade": _f(qtd), "receita": _f(rec), "custo": _f(cst), "margem": _f(rec - cst),
                       "margem_pct": _f((rec - cst) / rec * 100) if rec > 0 else None})
    return {"pedido_id": p.id, "numero": p.numero, "estimado": not any(i.quantidade_atendida > 0 for i in p.itens),
            "receita": _f(receita), "custo": _f(custo), "margem": _f(receita - custo),
            "margem_pct": _f((receita - custo) / receita * 100) if receita > 0 else None, "linhas": linhas}
