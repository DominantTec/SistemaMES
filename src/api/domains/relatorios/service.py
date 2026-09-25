"""Relatórios exportáveis (CSV e XLSX). Cada relatório = uma função que devolve (colunas, linhas). O acesso segue a permissão do módulo dono."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.cadastros.models import Item, Pessoa
from api.domains.nucleo.erros import NaoEncontrado, RegraViolada

Relatorio = tuple[list[str], list[list]]


def _n(v):
    return float(v) if isinstance(v, Decimal) else v


def producao(s: Session) -> Relatorio:
    from api.domains.pcp import service as ops
    itens = {i.id: i for i in s.scalars(select(Item))}
    cols = ["OP", "Item", "Descrição", "Status", "Quantidade", "Produzido", "Refugo", "Prioridade", "Necessário em", "Início planejado", "Fim planejado"]
    return cols, [[o.numero, itens[o.item_id].codigo, itens[o.item_id].descricao, o.status, _n(o.quantidade), _n(o.quantidade_produzida), _n(o.quantidade_refugo), o.prioridade,
                   o.necessario_em, o.inicio_planejado.replace(tzinfo=None) if o.inicio_planejado else None, o.fim_planejado.replace(tzinfo=None) if o.fim_planejado else None]
                  for o in ops.listar(s, limit=5000)]


def estoque(s: Session) -> Relatorio:
    from api.domains.estoque import service as est
    cols = ["Código", "Descrição", "Tipo", "Unidade", "Físico", "Reservado", "Disponível", "Mínimo", "Abaixo do mínimo"]
    return cols, [[l["item"].codigo, l["item"].descricao, l["item"].tipo, l["item"].unidade, _n(l["fisico"]), _n(l["reservado"]), _n(l["disponivel"]), _n(l["item"].estoque_minimo),
                   "sim" if l["abaixo_minimo"] else "não"] for l in est.posicoes(s, limit=10000)]


def vendas(s: Session) -> Relatorio:
    from api.domains.comercial import service as pv
    clientes = {p.id: p.razao_social for p in s.scalars(select(Pessoa))}
    cols = ["Pedido", "Cliente", "Status", "Emissão", "Entrega prometida", "Itens", "Total"]
    return cols, [[p.numero, clientes.get(p.cliente_id), p.status, p.emissao, p.entrega_prometida, len(p.itens), _n(p.total)] for p in pv.listar(s, limit=5000)]


def compras(s: Session) -> Relatorio:
    from api.domains.suprimentos import service as pc
    forn = {p.id: p.razao_social for p in s.scalars(select(Pessoa))}
    cols = ["Pedido", "Fornecedor", "Status", "Emissão", "Previsão", "Itens", "Total"]
    return cols, [[p.numero, forn.get(p.fornecedor_id), p.status, p.emissao, p.previsao_entrega, len(p.itens), _n(p.total)] for p in pc.listar(s, limit=5000)]


def financeiro(s: Session) -> Relatorio:
    from api.domains.financeiro import service as fin
    pes = {p.id: p.razao_social for p in s.scalars(select(Pessoa))}
    cols = ["Tipo", "Pessoa", "Descrição", "Categoria", "Vencimento", "Status", "Valor", "Pago", "Saldo"]
    return cols, [[t.tipo, pes.get(t.pessoa_id), t.descricao, t.categoria, t.vencimento, t.status, _n(t.valor), _n(t.valor_pago), _n(t.saldo)] for t in fin.listar(s, limit=10000)]


def qualidade(s: Session) -> Relatorio:
    from api.domains.qualidade import service as q
    itens = {i.id: i.codigo for i in s.scalars(select(Item))}
    cols = ["Inspeção", "Quando", "Item", "Lote", "OP", "Inspetor", "Resultado", "Medições reprovadas"]
    return cols, [[i.id, i.ocorrido_em.replace(tzinfo=None), itens.get(i.item_id), i.lote_id, i.ordem_id, i.inspetor, i.resultado, sum(1 for m in i.medicoes if not m.conforme)]
                  for i in q.listar_inspecoes(s, limit=5000)]


def custos(s: Session) -> Relatorio:
    from api.domains.custos import service as c
    cols = ["OP", "Boas", "Refugo", "Padrão unitário", "Real unitário", "Variação (R$)", "Variação (%)", "Custo do refugo"]
    return cols, [[x["numero"], x["quantidade_boa"], x["quantidade_refugo"], x["padrao"]["unitario"], x["real"]["unitario"], x["variacao"]["valor"], x["variacao"]["pct"], x["custo_do_refugo"]]
                  for x in c.ordens(s, limite=1000)]


# nome -> (função, permissão exigida, título)
RELATORIOS: dict[str, tuple[Callable[[Session], Relatorio], str, str]] = {
    "producao": (producao, "pcp:ver", "Ordens de produção"),
    "estoque": (estoque, "estoque:ver", "Posição de estoque"),
    "vendas": (vendas, "comercial:ver", "Pedidos de venda"),
    "compras": (compras, "suprimentos:ver", "Pedidos de compra"),
    "financeiro": (financeiro, "financeiro:ver", "Títulos a receber e a pagar"),
    "qualidade": (qualidade, "qualidade:ver", "Inspeções de qualidade"),
    "custos": (custos, "financeiro:ver", "Custo padrão × real das OPs"),
}


def gerar(s: Session, nome: str) -> Relatorio:
    if nome not in RELATORIOS:
        raise NaoEncontrado(f"Relatório '{nome}' não existe", disponiveis=sorted(RELATORIOS))
    return RELATORIOS[nome][0](s)


def _texto(v):
    if v is None:
        return ""
    if isinstance(v, (date, datetime)):
        return v.strftime("%d/%m/%Y %H:%M") if isinstance(v, datetime) else v.strftime("%d/%m/%Y")
    if isinstance(v, float):
        return f"{v:.4f}".rstrip("0").rstrip(".").replace(".", ",")
    return str(v)


def para_csv(colunas: list[str], linhas: list[list]) -> bytes:
    """CSV para Excel em português: separador `;`, decimais com vírgula, UTF-8 com BOM."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(colunas)
    for l in linhas:
        w.writerow([_texto(v) for v in l])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def para_xlsx(titulo: str, colunas: list[str], linhas: list[list]) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except ImportError as e:  # pragma: no cover
        raise RegraViolada("Exportação XLSX indisponível (openpyxl não instalado); use CSV") from e
    wb = Workbook()
    ws = wb.active
    ws.title = titulo[:31]
    ws.append(colunas)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F6FEB")
    for l in linhas:
        ws.append([v if not isinstance(v, (datetime, date)) or isinstance(v, datetime) else v for v in l])
    for i, col in enumerate(colunas, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = max(12, min(40, len(col) + 6))
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
