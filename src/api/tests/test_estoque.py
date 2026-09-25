from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import ItemIn
from api.domains.estoque import service as est
from api.domains.nucleo.erros import RegraViolada


def item(db, codigo, controla_lote=False):
    return cad.criar_item(db, ItemIn(codigo=codigo, descricao=codigo, tipo="materia_prima", controla_lote=controla_lote))


def test_entrada_saida_e_saldo(db):
    it = item(db, "E-1")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(100), tipo="entrada_compra")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(30), tipo="saida_producao", doc_tipo="op", doc_id=1)
    assert est.saldo(db, it.id) == D(70)
    assert est.posicao(db, it.id).disponivel == D(70)


def test_saida_sem_saldo_e_recusada(db):
    it = item(db, "E-2")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(5), tipo="entrada_compra")
    with pytest.raises(est.SaldoInsuficiente):
        est.registrar_movimento(db, item_id=it.id, quantidade=D(6), tipo="saida_venda")
    assert est.saldo(db, it.id) == D(5)
    est.registrar_movimento(db, item_id=it.id, quantidade=D(6), tipo="saida_venda", permitir_negativo=True)
    assert est.saldo(db, it.id) == D(-1)


def test_sinal_pelo_tipo(db):
    it = item(db, "E-3")
    with pytest.raises(RegraViolada):
        est.registrar_movimento(db, item_id=it.id, quantidade=D(-1), tipo="entrada_compra")
    with pytest.raises(RegraViolada):
        est.registrar_movimento(db, item_id=it.id, quantidade=D(0), tipo="ajuste")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="ajuste")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(-4), tipo="ajuste")
    assert est.saldo(db, it.id) == D(6)


def test_ledger_e_imutavel_no_banco(db):
    it = item(db, "E-4")
    m = est.registrar_movimento(db, item_id=it.id, quantidade=D(5), tipo="entrada_compra")[0]
    with pytest.raises(DBAPIError, match="imutável"):
        db.execute(text("UPDATE erp.movimento_estoque SET quantidade = 999 WHERE id = :i"), {"i": m.id})
    db.rollback()


def test_reserva_reduz_disponivel_mas_nao_o_fisico(db):
    it = item(db, "E-5")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="entrada_compra")
    r = est.reservar(db, item_id=it.id, quantidade=D(7), doc_tipo="pedido_venda", doc_id=1)
    p = est.posicao(db, it.id)
    assert (p.fisico, p.reservado, p.disponivel) == (D(10), D(7), D(3))
    with pytest.raises(est.SaldoInsuficiente):
        est.reservar(db, item_id=it.id, quantidade=D(4), doc_tipo="pedido_venda", doc_id=2)
    est.cancelar_reserva(db, r.id)
    assert est.posicao(db, it.id).disponivel == D(10)
    assert est.cancelar_reservas(db, "pedido_venda", 1) == 0


def test_lote_obrigatorio_e_fefo(db):
    it = item(db, "E-6", controla_lote=True)
    with pytest.raises(RegraViolada):
        est.registrar_movimento(db, item_id=it.id, quantidade=D(1), tipo="entrada_compra")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="entrada_compra", lote_codigo="L-NOVO", validade=date(2027, 12, 1))
    est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="entrada_compra", lote_codigo="L-VELHO", validade=date(2026, 12, 1))
    est.registrar_movimento(db, item_id=it.id, quantidade=D(5), tipo="entrada_compra", lote_codigo="L-SEMVAL")
    # sai 14: 10 do mais próximo de vencer + 4 do seguinte; lote sem validade fica por último
    ms = est.registrar_movimento(db, item_id=it.id, quantidade=D(14), tipo="saida_producao")
    assert [m.quantidade for m in ms] == [D(-10), D(-4)]
    por_lote = {l["lote_id"]: l["saldo"] for l in est.saldos_por_local(db, it.id)}
    assert sorted(por_lote.values()) == [D(5), D(6)]
    with pytest.raises(est.SaldoInsuficiente):
        est.registrar_movimento(db, item_id=it.id, quantidade=D(12), tipo="saida_producao")


def test_lote_bloqueado_nao_e_consumido_por_fefo(db):
    it = item(db, "E-7", controla_lote=True)
    m = est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="entrada_compra", lote_codigo="L1")[0]
    est.alterar_status_lote(db, m.lote_id, "bloqueado")
    with pytest.raises(est.SaldoInsuficiente):
        est.registrar_movimento(db, item_id=it.id, quantidade=D(1), tipo="saida_producao")


def test_transferencia_entre_depositos_preserva_lote(db):
    it = item(db, "E-8", controla_lote=True)
    principal = est.deposito_padrao(db)
    outro = est.criar_deposito(db, "E8-B", "Depósito B")
    est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="entrada_compra", lote_codigo="LT", deposito_id=principal.id)
    est.transferir(db, item_id=it.id, quantidade=D(4), origem_id=principal.id, destino_id=outro.id)
    assert est.saldo(db, it.id, principal.id) == D(6)
    assert est.saldo(db, it.id, outro.id) == D(4)
    assert est.saldo(db, it.id) == D(10)
    with pytest.raises(RegraViolada):
        est.transferir(db, item_id=it.id, quantidade=D(1), origem_id=principal.id, destino_id=principal.id)


def test_inventario_ajusta_para_a_contagem(db):
    it = item(db, "E-9")
    dep = est.deposito_padrao(db)
    est.registrar_movimento(db, item_id=it.id, quantidade=D(10), tipo="entrada_compra")
    assert est.inventario(db, item_id=it.id, deposito_id=dep.id, contado=D(10)) is None
    est.inventario(db, item_id=it.id, deposito_id=dep.id, contado=D(7))
    assert est.saldo(db, it.id, dep.id) == D(7)
    est.inventario(db, item_id=it.id, deposito_id=dep.id, contado=D(12))
    assert est.saldo(db, it.id, dep.id) == D(12)


def test_posicoes_filtra_abaixo_do_minimo(db):
    a = cad.criar_item(db, ItemIn(codigo="E-10", descricao="a", tipo="materia_prima", estoque_minimo=D(10)))
    b = cad.criar_item(db, ItemIn(codigo="E-11", descricao="b", tipo="materia_prima", estoque_minimo=D(10)))
    est.registrar_movimento(db, item_id=a.id, quantidade=D(3), tipo="entrada_compra")
    est.registrar_movimento(db, item_id=b.id, quantidade=D(50), tipo="entrada_compra")
    codigos = {p["item"].codigo for p in est.posicoes(db, abaixo_minimo=True, limit=500)}
    assert "E-10" in codigos and "E-11" not in codigos


def test_movimento_grava_evento_na_outbox(db):
    it = item(db, "E-12")
    db.execute(text("DELETE FROM core.outbox_evento"))
    est.registrar_movimento(db, item_id=it.id, quantidade=D(2), tipo="entrada_compra", doc_tipo="pedido_compra", doc_id=9)
    tipo, payload = db.execute(text("select tipo, payload from core.outbox_evento")).one()
    assert tipo.endswith("EstoqueMovimentado") and payload["doc_id"] == 9 and payload["quantidade"] == 2.0
