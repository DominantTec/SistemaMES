from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import ItemIn, PessoaIn
from api.domains.comercial import service as pv
from api.domains.estoque import service as est
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.suprimentos import service as pc


@pytest.fixture()
def base(db):
    cliente = cad.criar_pessoa(db, PessoaIn(razao_social="Cliente Teste", eh_cliente=True, condicao_pagamento_dias=45))
    forn = cad.criar_pessoa(db, PessoaIn(razao_social="Fornecedor Teste", eh_fornecedor=True))
    prod = cad.criar_item(db, ItemIn(codigo="CS-PROD", descricao="Produto", tipo="acabado", preco_venda=D("100")))
    mp = cad.criar_item(db, ItemIn(codigo="CS-MP", descricao="Matéria-prima", tipo="materia_prima", custo_padrao=D("7.5")))
    db.execute(text("DELETE FROM core.outbox_evento"))
    return dict(cliente=cliente, forn=forn, prod=prod, mp=mp)


# ── vendas ────────────────────────────────────────────────────────────────────
def test_pedido_venda_total_numero_e_condicao(db, base):
    p = pv.criar(db, cliente_id=base["cliente"].id, itens=[
        {"item_id": base["prod"].id, "quantidade": 10},                                    # preço do cadastro
        {"item_id": base["prod"].id, "quantidade": 2, "preco_unitario": 50, "desconto_pct": 10}])
    assert p.numero.startswith("PV-") and p.status == "rascunho"
    assert p.condicao_pagamento_dias == 45                                                 # herdada do cliente
    assert p.total == D("1000") + D("90")                                                  # 10*100 + 2*50*0,9
    assert [i.linha for i in p.itens] == [1, 2]


def test_so_cliente_ativo_pode_comprar(db, base):
    with pytest.raises(RegraViolada):
        pv.criar(db, cliente_id=base["forn"].id, itens=[{"item_id": base["prod"].id, "quantidade": 1}])
    with pytest.raises(RegraViolada):
        pv.criar(db, cliente_id=base["cliente"].id, itens=[])


def test_aprovar_reserva_o_que_ha_em_estoque_e_publica_evento(db, base):
    est.registrar_movimento(db, item_id=base["prod"].id, quantidade=D(6), tipo="entrada_producao")
    p = pv.criar(db, cliente_id=base["cliente"].id, entrega_prometida=date(2026, 12, 1),
                 itens=[{"item_id": base["prod"].id, "quantidade": 10}])
    pv.aprovar(db, p.id)
    pos = est.posicao(db, base["prod"].id)
    assert (pos.fisico, pos.reservado, pos.disponivel) == (D(6), D(6), D(0))               # reserva parcial
    tipo, payload = db.execute(text("select tipo, payload from core.outbox_evento where tipo like '%PedidoVendaAprovado'")).one()
    assert payload["numero"] == p.numero and payload["itens"][0]["pendente"] == 10.0 and payload["itens"][0]["entrega"] == "2026-12-01"


def test_aprovar_recusa_preco_zero_e_transicao_invalida(db, base):
    zero = cad.criar_item(db, ItemIn(codigo="CS-ZERO", descricao="sem preço", tipo="acabado"))
    p = pv.criar(db, cliente_id=base["cliente"].id, itens=[{"item_id": zero.id, "quantidade": 1}])
    with pytest.raises(RegraViolada):
        pv.aprovar(db, p.id)
    ok = pv.criar(db, cliente_id=base["cliente"].id, itens=[{"item_id": base["prod"].id, "quantidade": 1}])
    pv.aprovar(db, ok.id)
    with pytest.raises(Conflito):
        pv.aprovar(db, ok.id)
    with pytest.raises(Conflito):
        pv.atualizar(db, ok.id, observacoes="tarde demais")


def test_expedicao_parcial_e_total(db, base):
    est.registrar_movimento(db, item_id=base["prod"].id, quantidade=D(20), tipo="entrada_producao")
    p = pv.criar(db, cliente_id=base["cliente"].id, itens=[{"item_id": base["prod"].id, "quantidade": 10}])
    pv.aprovar(db, p.id)
    pv.expedir(db, p.id, [{"linha": 1, "quantidade": 4}])
    assert p.status == "parcial" and p.itens[0].quantidade_atendida == D(4)
    assert est.saldo(db, base["prod"].id) == D(16)
    assert est.posicao(db, base["prod"].id).reservado == D(6)                              # reserva refeita para o pendente
    with pytest.raises(RegraViolada):
        pv.expedir(db, p.id, [{"linha": 1, "quantidade": 7}])                              # passa do pendente
    pv.expedir(db, p.id, [{"linha": 1, "quantidade": 6}])
    assert p.status == "atendido" and est.posicao(db, base["prod"].id).reservado == 0
    with pytest.raises(Conflito):
        pv.expedir(db, p.id, [{"linha": 1, "quantidade": 1}])


def test_expedir_sem_estoque_falha_sem_efeito_colateral(db, base):
    p = pv.criar(db, cliente_id=base["cliente"].id, itens=[{"item_id": base["prod"].id, "quantidade": 5}])
    pv.aprovar(db, p.id)
    with pytest.raises(est.SaldoInsuficiente):
        pv.expedir(db, p.id, [{"linha": 1, "quantidade": 5}])


def test_cancelar_libera_reservas_mas_nao_apos_expedicao(db, base):
    est.registrar_movimento(db, item_id=base["prod"].id, quantidade=D(10), tipo="entrada_producao")
    p = pv.criar(db, cliente_id=base["cliente"].id, itens=[{"item_id": base["prod"].id, "quantidade": 10}])
    pv.aprovar(db, p.id)
    assert est.posicao(db, base["prod"].id).reservado == D(10)
    pv.cancelar(db, p.id)
    assert est.posicao(db, base["prod"].id).reservado == 0 and p.status == "cancelado"
    q = pv.criar(db, cliente_id=base["cliente"].id, itens=[{"item_id": base["prod"].id, "quantidade": 3}])
    pv.aprovar(db, q.id)
    pv.expedir(db, q.id, [{"linha": 1, "quantidade": 1}])
    with pytest.raises(Conflito):
        pv.cancelar(db, q.id)


# ── compras ───────────────────────────────────────────────────────────────────
def test_compra_fluxo_completo_alimenta_o_estoque(db, base):
    p = pc.criar(db, fornecedor_id=base["forn"].id, previsao_entrega=date(2026, 10, 10),
                 itens=[{"item_id": base["mp"].id, "quantidade": 100}])              # custo padrão 7,5
    assert p.numero.startswith("PC-") and p.total == D("750")
    pc.enviar(db, p.id)
    assert pc.a_receber(db, base["mp"].id) == D(100)
    pc.receber(db, p.id, [{"linha": 1, "quantidade": 40}], nota_fiscal="NF-1", usuario="ana")
    assert p.status == "parcial" and est.saldo(db, base["mp"].id) == D(40)
    assert pc.a_receber(db, base["mp"].id) == D(60)
    pc.receber(db, p.id, [{"linha": 1, "quantidade": 60}])
    assert p.status == "recebido" and est.saldo(db, base["mp"].id) == D(100)
    m = est.movimentos(db, item_id=base["mp"].id)[0]
    assert (m.tipo, m.custo_unitario, m.doc_tipo, m.doc_id) == ("entrada_compra", D("7.5"), "pedido_compra", p.id)
    with pytest.raises(Conflito):
        pc.receber(db, p.id, [{"linha": 1, "quantidade": 1}])


def test_recebimento_nao_aceita_mais_que_o_pendente_nem_pedido_nao_enviado(db, base):
    p = pc.criar(db, fornecedor_id=base["forn"].id, itens=[{"item_id": base["mp"].id, "quantidade": 10}])
    with pytest.raises(Conflito):
        pc.receber(db, p.id, [{"linha": 1, "quantidade": 1}])                        # ainda rascunho
    pc.enviar(db, p.id)
    with pytest.raises(RegraViolada):
        pc.receber(db, p.id, [{"linha": 1, "quantidade": 11}])
    pc.receber(db, p.id, [{"linha": 1, "quantidade": 10.5}], tolerancia_pct=D(10))   # dentro da tolerância de 10%
    assert p.status == "recebido"


def test_compra_com_lote_e_cancelamento(db, base):
    lote = cad.criar_item(db, ItemIn(codigo="CS-LOTE", descricao="c/ lote", tipo="materia_prima", controla_lote=True, custo_padrao=D(2)))
    p = pc.criar(db, fornecedor_id=base["forn"].id, itens=[{"item_id": lote.id, "quantidade": 5}])
    pc.enviar(db, p.id)
    with pytest.raises(RegraViolada):
        pc.receber(db, p.id, [{"linha": 1, "quantidade": 5}])                         # falta o lote
    pc.receber(db, p.id, [{"linha": 1, "quantidade": 5, "lote_codigo": "L-2026-09", "validade": date(2027, 1, 1)}])
    assert est.saldos_por_local(db, lote.id)[0]["saldo"] == D(5)
    with pytest.raises(Conflito):
        pc.cancelar(db, p.id)                                                          # já recebido
    q = pc.criar(db, fornecedor_id=base["forn"].id, itens=[{"item_id": base["mp"].id, "quantidade": 1}])
    pc.cancelar(db, q.id)
    assert q.status == "cancelado"


def test_so_fornecedor_recebe_pedido_de_compra(db, base):
    with pytest.raises(RegraViolada):
        pc.criar(db, fornecedor_id=base["cliente"].id, itens=[{"item_id": base["mp"].id, "quantidade": 1}])
