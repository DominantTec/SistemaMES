"""MRP sobre os dados reais: monta a entrada (estoque, demanda, recebimentos), roda o motor puro e persiste as sugestões.
Converter uma sugestão cria a OP (planejada) ou o pedido de compra (rascunho) — o planejador decide, o MRP propõe."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros import service as cadastros
from api.domains.cadastros.bom import quantidade_componente
from api.domains.cadastros.models import Item
from api.domains.comercial.models import PedidoVenda
from api.domains.estoque.models import MovimentoEstoque
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada
from api.domains.pcp import service as ops
from api.domains.pcp.models import STATUS_ABERTOS, MrpExecucao, MrpSugestao, OrdemProducao
from api.domains.pcp.mrp import Demanda, EntradaMRP, ItemMRP, Recebimento, ResultadoMRP, rodar_mrp
from api.domains.suprimentos import service as compras
from api.domains.suprimentos.models import PedidoCompra

D = Decimal


def montar_entrada(s: Session, hoje: date, horizonte_dias: int) -> EntradaMRP:
    itens_db = s.scalars(select(Item).where(Item.ativo, Item.tipo != "servico")).all()
    itens = {}
    for it in itens_db:
        seguranca = max(it.estoque_seguranca, it.estoque_minimo) if it.politica == "min_max" else it.estoque_seguranca
        itens[it.id] = ItemMRP(it.id, it.codigo, it.lead_time_dias, it.lote_minimo, it.lote_multiplo, seguranca, it.politica)
    obter_bom = cadastros.obter_bom_dados(s)

    estoque = {i: q for i, q in s.execute(select(MovimentoEstoque.item_id, func.sum(MovimentoEstoque.quantidade))
                                         .group_by(MovimentoEstoque.item_id)).all()}

    demandas: list[Demanda] = []
    for pv in s.scalars(select(PedidoVenda).options(selectinload(PedidoVenda.itens))
                        .where(PedidoVenda.status.in_(("aprovado", "em_producao", "parcial")))).all():
        for i in pv.itens:
            if i.pendente > 0 and i.item_id in itens:
                demandas.append(Demanda(i.item_id, i.entrega or pv.entrega_prometida or hoje, i.pendente, pv.numero))

    recebimentos: list[Recebimento] = []
    for pc in s.scalars(select(PedidoCompra).options(selectinload(PedidoCompra.itens)).where(PedidoCompra.status.in_(("enviado", "parcial")))).all():
        for i in pc.itens:
            if i.pendente > 0:
                recebimentos.append(Recebimento(i.item_id, i.previsao or pc.previsao_entrega or hoje, i.pendente, pc.numero))

    # OPs em aberto: a saída pendente é recebimento programado; o material ainda não consumido é demanda dependente
    for op in s.scalars(select(OrdemProducao).options(selectinload(OrdemProducao.operacoes)).where(OrdemProducao.status.in_(STATUS_ABERTOS))).all():
        if op.restante <= 0:
            continue
        fim = (op.fim_planejado.date() if op.fim_planejado else None) or op.necessario_em or hoje
        inicio = (op.inicio_planejado.date() if op.inicio_planejado else None) or hoje
        recebimentos.append(Recebimento(op.item_id, fim, op.restante, op.numero))
        bom = cadastros.bom_dados_por_id(s, op.bom_id) if op.bom_id else obter_bom(op.item_id)   # BOM congelada da OP
        if bom is not None:
            for l in bom.linhas:
                demandas.append(Demanda(l.componente_id, inicio, quantidade_componente(l, bom, op.restante), f"{op.numero} (material)"))

    reposicao = tuple(i.id for i in itens.values() if i.estoque_seguranca > 0 and i.politica != "sob_encomenda")
    return EntradaMRP(hoje=hoje, horizonte_dias=horizonte_dias, itens=itens, obter_bom=obter_bom, estoque=estoque,
                      demandas=[d for d in demandas if d.item_id in itens], recebimentos=[r for r in recebimentos if r.item_id in itens],
                      itens_reposicao=reposicao)


def executar(s: Session, *, horizonte_dias: int = 90, hoje: Optional[date] = None, usuario: Optional[str] = None) -> tuple[MrpExecucao, list[MrpSugestao], ResultadoMRP]:
    if not 1 <= horizonte_dias <= 730:
        raise RegraViolada("Horizonte deve ficar entre 1 e 730 dias")
    hoje = hoje or date.today()
    entrada = montar_entrada(s, hoje, horizonte_dias)
    res = rodar_mrp(entrada)
    ex = MrpExecucao(usuario=usuario, horizonte_dias=horizonte_dias, parametros={"hoje": hoje.isoformat()},
                     resumo={"sugestoes": len(res.sugestoes), "producao": sum(1 for x in res.sugestoes if x.tipo == "producao"),
                             "compra": sum(1 for x in res.sugestoes if x.tipo == "compra"),
                             "atrasadas": sum(1 for x in res.sugestoes if x.atrasada), "alertas": res.alertas})
    s.add(ex)
    s.flush()
    # a nova execução substitui as sugestões antigas que ninguém converteu
    s.execute(update(MrpSugestao).where(MrpSugestao.status == "sugerida", MrpSugestao.execucao_id != ex.id).values(status="descartada"))
    sugs = [MrpSugestao(execucao_id=ex.id, item_id=x.item_id, tipo=x.tipo, quantidade=x.quantidade, liberar_em=x.liberar_em,
                        necessario_em=x.necessario_em, atrasada=x.atrasada, detalhes={"origens": x.origens}) for x in res.sugestoes]
    s.add_all(sugs)
    s.flush()
    return ex, sugs, res


def listar_sugestoes(s: Session, *, status: Optional[str] = "sugerida", tipo: Optional[str] = None, limit: int = 500) -> list[MrpSugestao]:
    stmt = select(MrpSugestao).order_by(MrpSugestao.liberar_em, MrpSugestao.id).limit(limit)
    if status:
        stmt = stmt.where(MrpSugestao.status == status)
    if tipo:
        stmt = stmt.where(MrpSugestao.tipo == tipo)
    return list(s.scalars(stmt).all())


def _sugestao(s: Session, sugestao_id: int) -> MrpSugestao:
    sg = s.get(MrpSugestao, sugestao_id, with_for_update=True)     # duas conversões simultâneas não geram duas OPs/compras
    if sg is None:
        raise NaoEncontrado(f"Sugestão {sugestao_id} não encontrada")
    if sg.status != "sugerida":
        raise Conflito(f"Sugestão já está '{sg.status}'")
    return sg


def converter(s: Session, sugestao_id: int, *, fornecedor_id: Optional[int] = None, preco_unitario: Optional[Decimal] = None) -> dict:
    sg = _sugestao(s, sugestao_id)
    if sg.tipo == "producao":
        op = ops.criar(s, item_id=sg.item_id, quantidade=sg.quantidade, necessario_em=sg.necessario_em, origem="mrp",
                       observacoes=f"MRP #{sg.execucao_id}")
        sg.documento_id, resultado = op.id, {"tipo": "ordem_producao", "id": op.id, "numero": op.numero}
    else:
        if fornecedor_id is None:
            raise RegraViolada("Informe o fornecedor para converter uma sugestão de compra")
        pc = compras.criar(s, fornecedor_id=fornecedor_id, previsao_entrega=sg.necessario_em,
                           itens=[{"item_id": sg.item_id, "quantidade": sg.quantidade, "preco_unitario": preco_unitario}],
                           observacoes=f"MRP #{sg.execucao_id}")
        sg.documento_id, resultado = pc.id, {"tipo": "pedido_compra", "id": pc.id, "numero": pc.numero}
    sg.status = "convertida"
    s.flush()
    return resultado


def descartar(s: Session, sugestao_id: int) -> MrpSugestao:
    sg = _sugestao(s, sugestao_id)
    sg.status = "descartada"
    s.flush()
    return sg
