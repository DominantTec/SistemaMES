from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import BomIn, BomLinhaIn, CentroIn, ItemIn, OperacaoIn, PessoaIn, RoteiroIn
from api.domains.comercial import service as pv
from api.domains.comercial.eventos import PedidoVendaExpedido
from api.domains.custos import service as custos
from api.domains.estoque import service as est
from api.domains.financeiro import reacoes, service as fin
from api.domains.nucleo import outbox
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.pcp import service as ops
from api.domains.suprimentos import service as pc

HOJE = date(2026, 9, 24)


@pytest.fixture()
def cena(db):
    cli = cad.criar_pessoa(db, PessoaIn(razao_social="Cli Fin", eh_cliente=True, condicao_pagamento_dias=45))
    forn = cad.criar_pessoa(db, PessoaIn(razao_social="Forn Fin", eh_fornecedor=True, condicao_pagamento_dias=28))
    mp = cad.criar_item(db, ItemIn(codigo="FN-MP", descricao="MP", tipo="materia_prima", custo_padrao=D(2)))
    fg = cad.criar_item(db, ItemIn(codigo="FN-FG", descricao="FG", tipo="acabado", preco_venda=D(30)))
    cad.publicar_bom(db, cad.criar_bom(db, fg.id, BomIn(linhas=[BomLinhaIn(componente_id=mp.id, quantidade=D(3))])).id)
    ct = cad.criar_centro(db, CentroIn(codigo="FN-CT", nome="CT", eficiencia_pct=D(100), custo_hora=D(120)))
    cad.publicar_roteiro(db, cad.criar_roteiro(db, fg.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=ct.id, setup_min=D(30), ciclo_seg=D(36))])).id)
    db.execute(text("DELETE FROM core.outbox_evento"))
    return dict(cli=cli, forn=forn, mp=mp, fg=fg)


# ── títulos ───────────────────────────────────────────────────────────────────
def test_titulo_baixa_parcial_e_total(db, cena):
    t = fin.criar(db, tipo="receber", valor=D(1000), vencimento=HOJE + timedelta(10), descricao="Venda X", pessoa_id=cena["cli"].id)
    fin.baixar(db, t.id, valor=D(400), forma="pix")
    assert t.status == "parcial" and t.saldo == D(600)
    with pytest.raises(RegraViolada, match="saldo"):
        fin.baixar(db, t.id, valor=D(601))
    fin.baixar(db, t.id)
    assert t.status == "pago" and t.saldo == 0
    with pytest.raises(Conflito):
        fin.baixar(db, t.id)
    with pytest.raises(Conflito):
        fin.cancelar(db, t.id)


def test_titulo_valida_papel_da_pessoa_e_valor(db, cena):
    with pytest.raises(RegraViolada, match="cliente"):
        fin.criar(db, tipo="receber", valor=D(10), vencimento=HOJE, descricao="x", pessoa_id=cena["forn"].id)
    with pytest.raises(RegraViolada, match="fornecedor"):
        fin.criar(db, tipo="pagar", valor=D(10), vencimento=HOJE, descricao="x", pessoa_id=cena["cli"].id)
    with pytest.raises(RegraViolada):
        fin.criar(db, tipo="pagar", valor=D(0), vencimento=HOJE, descricao="x")
    t = fin.criar(db, tipo="pagar", valor=D(10), vencimento=HOJE, descricao="Energia elétrica", categoria="utilidades")
    assert fin.cancelar(db, t.id).status == "cancelado"


def test_aging_e_vencidos(db, cena):
    fin.criar(db, tipo="receber", valor=D(100), vencimento=HOJE + timedelta(5), descricao="a vencer")
    fin.criar(db, tipo="receber", valor=D(200), vencimento=HOJE - timedelta(10), descricao="1-30")
    fin.criar(db, tipo="receber", valor=D(300), vencimento=HOJE - timedelta(45), descricao="31-60")
    fin.criar(db, tipo="receber", valor=D(400), vencimento=HOJE - timedelta(90), descricao="61+")
    fin.criar(db, tipo="pagar", valor=D(250), vencimento=HOJE + timedelta(3), descricao="fornecedor")
    r = fin.resumo(db, hoje=HOJE)["receber"]
    assert r["aging"] == {"a_vencer": 100.0, "1_30": 200.0, "31_60": 300.0, "61_mais": 400.0} and r["vencido"] == 900.0
    assert fin.resumo(db, hoje=HOJE)["saldo_liquido"] == 1000.0 - 250.0
    assert {t.descricao for t in fin.listar(db, tipo="receber", vencidos=True, hoje=HOJE)} == {"1-30", "31-60", "61+"}


def test_fluxo_de_caixa_por_janelas_com_saldo_acumulado(db, cena):
    fin.criar(db, tipo="receber", valor=D(1000), vencimento=HOJE + timedelta(3), descricao="r1")
    fin.criar(db, tipo="pagar", valor=D(400), vencimento=HOJE + timedelta(9), descricao="p1")
    fin.criar(db, tipo="receber", valor=D(500), vencimento=HOJE - timedelta(2), descricao="atrasado entra na 1ª janela")
    f = fin.fluxo_caixa(db, dias=21, passo=7, saldo_inicial=D(100), hoje=HOJE)
    assert [(j["entradas"], j["saidas"], j["saldo_acumulado"]) for j in f] == [(1500.0, 0.0, 1600.0), (0.0, 400.0, 1200.0), (0.0, 0.0, 1200.0)]
    with pytest.raises(RegraViolada):
        fin.fluxo_caixa(db, dias=0)


# ── eventos → títulos ────────────────────────────────────────────────────────
def test_expedicao_gera_conta_a_receber_uma_unica_vez(db, cena):
    est.registrar_movimento(db, item_id=cena["fg"].id, quantidade=D(20), tipo="entrada_producao")
    p = pv.criar(db, cliente_id=cena["cli"].id, itens=[{"item_id": cena["fg"].id, "quantidade": 10, "desconto_pct": 10}])
    pv.aprovar(db, p.id)
    db.execute(text("DELETE FROM core.outbox_evento"))
    pv.expedir(db, p.id, [{"linha": 1, "quantidade": 10}])
    ev = outbox.Evento.de_dict(*db.execute(text("select tipo, payload, ocorrido_em from core.outbox_evento where tipo like '%PedidoVendaExpedido'")).one())
    assert isinstance(ev, PedidoVendaExpedido) and ev.valor == 270.0                 # 10 × 30 × 0,9
    t1 = reacoes.gerar_receber(db, ev, hoje=HOJE)
    assert t1.valor == D(270) and t1.vencimento == HOJE + timedelta(45) and t1.pessoa_id == cena["cli"].id and t1.categoria == "vendas"
    assert reacoes.gerar_receber(db, ev, hoje=HOJE) is None                          # reentrega da outbox: não duplica
    assert len(fin.listar(db, tipo="receber", pessoa_id=cena["cli"].id)) == 1


def test_recebimento_gera_conta_a_pagar_com_prazo_do_fornecedor(db, cena):
    po = pc.criar(db, fornecedor_id=cena["forn"].id, itens=[{"item_id": cena["mp"].id, "quantidade": 100}])         # 100 × 2 = 200
    pc.enviar(db, po.id)
    db.execute(text("DELETE FROM core.outbox_evento"))
    pc.receber(db, po.id, [{"linha": 1, "quantidade": 60}])
    ev = outbox.Evento.de_dict(*db.execute(text("select tipo, payload, ocorrido_em from core.outbox_evento where tipo like '%CompraRecebida'")).one())
    t = reacoes.gerar_pagar(db, ev, hoje=HOJE)
    assert (t.tipo, t.valor, t.vencimento) == ("pagar", D(120), HOJE + timedelta(28))
    assert reacoes.gerar_pagar(db, ev, hoje=HOJE) is None


# ── custos ────────────────────────────────────────────────────────────────────
def produzir(db, cena, qtd=10, boa=None, refugo=0):
    est.registrar_movimento(db, item_id=cena["mp"].id, quantidade=D(1000), tipo="entrada_compra", custo_unitario=D(4))     # MP entrou a R$ 4 (padrão: 2)
    o = ops.criar(db, item_id=cena["fg"].id, quantidade=D(qtd))
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(boa if boa is not None else qtd), refugo=D(refugo))
    return o


def test_custo_real_usa_custo_medio_e_compara_com_o_padrao(db, cena):
    o = produzir(db, cena, qtd=10)
    c = custos.custo_ordem(db, o.id)
    # material: 30 kg × R$ 4 (real) contra 30 × R$ 2 (padrão);  máquina: real = padrão teórico (30 min + 10 × 36 s = 0,6 h × 120)
    assert c["real"]["material"] == 120.0 and c["padrao"]["material"] == 60.0
    assert c["padrao"]["maquina"] == 72.0
    assert c["real"]["total"] == c["real"]["material"] + c["real"]["maquina"]
    assert c["variacao"]["valor"] == round(c["real"]["total"] - c["padrao"]["total"], 2) and c["variacao"]["pct"] > 0
    assert c["real"]["unitario"] == pytest.approx(c["real"]["total"] / 10, abs=1e-3)


def test_refugo_consome_material_e_aparece_no_custo(db, cena):
    o = produzir(db, cena, qtd=10, boa=8, refugo=2)
    c = custos.custo_ordem(db, o.id)
    assert c["real"]["material"] == 10 * 3 * 4.0                         # 10 peças processadas × 3 kg × R$ 4
    assert c["custo_do_refugo"] == pytest.approx(c["real"]["total"] * 0.2, abs=0.01)
    assert c["real"]["unitario"] > c["real"]["total"] / 10                # dividido só pelas 8 boas


def test_custo_sem_producao_e_recusado_e_listagem(db, cena):
    o = ops.criar(db, item_id=cena["fg"].id, quantidade=D(5))
    with pytest.raises(RegraViolada, match="sem produção|ainda não"):
        custos.custo_ordem(db, o.id)
    produzir(db, cena, qtd=4)
    assert len(custos.ordens(db)) >= 1


def test_margem_do_pedido(db, cena):
    o = produzir(db, cena, qtd=10)                                       # entra no estoque a custo real unitário
    p = pv.criar(db, cliente_id=cena["cli"].id, itens=[{"item_id": cena["fg"].id, "quantidade": 10, "preco_unitario": 50}])
    pv.aprovar(db, p.id)
    m = custos.margem_pedido(db, p.id)
    assert m["estimado"] is True and m["receita"] == 500.0
    custo_unit = est.custo_medio(db, cena["fg"].id)
    assert m["custo"] == pytest.approx(float(custo_unit) * 10, abs=0.01) and m["margem_pct"] == pytest.approx((500 - m["custo"]) / 500 * 100, abs=0.1)
    pv.expedir(db, p.id, [{"linha": 1, "quantidade": 10}])
    assert custos.margem_pedido(db, p.id)["estimado"] is False
