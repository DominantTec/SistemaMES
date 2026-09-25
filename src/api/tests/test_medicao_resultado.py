"""Resultado da máquina parametrizável (peça/m/kg/m²), contador reiniciado, WIP no encerramento, BOM congelada, tolerância de excesso."""
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import BomIn, BomLinhaIn, CentroIn, ItemIn, OperacaoIn, RoteiroIn
from api.domains.estoque import service as est
from api.domains.nucleo.db import SessaoDB
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.pcp import legado, service as ops


def _ihm(db, nome):
    db.execute(text("INSERT INTO tb_linha_producao (tx_name) VALUES (:n) ON CONFLICT DO NOTHING"), {"n": "LINHA-" + nome})
    linha = db.execute(text("SELECT id_linha_producao FROM tb_linha_producao WHERE tx_name=:n"), {"n": "LINHA-" + nome}).scalar()
    return db.execute(text("INSERT INTO tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name) VALUES ('10.9.9.9','502',:l,:n) RETURNING id_ihm"),
                      {"l": linha, "n": "IHM-" + nome}).scalar()


@pytest.fixture()
def barra(db):
    """Extrusora com encoder de 1 mm (unidade M, pulso 0,001); item 'barra de 6 m' em UN (1 m = 1/6 peça); 2 kg de resina por barra."""
    resina = cad.criar_item(db, ItemIn(codigo="MR-RESINA", descricao="r", tipo="materia_prima", unidade="KG"))
    item = cad.criar_item(db, ItemIn(codigo="MR-BARRA", descricao="barra", tipo="acabado", unidade="UN"))
    cad.publicar_bom(db, cad.criar_bom(db, item.id, BomIn(linhas=[BomLinhaIn(componente_id=resina.id, quantidade=D(2))])).id)
    ext = cad.criar_centro(db, CentroIn(codigo="MR-EXT", nome="Extrusora", id_ihm=_ihm(db, "MR"), unidade_saida="M", fator_contador=D("0.001")))
    ins = cad.criar_centro(db, CentroIn(codigo="MR-INS", nome="Inspeção"))
    r = cad.criar_roteiro(db, item.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=ext.id, fator_item=D(1) / D(6)),
                                                            OperacaoIn(sequencia=20, centro_trabalho_id=ins.id)]))
    cad.publicar_roteiro(db, r.id)
    est.registrar_movimento(db, item_id=resina.id, quantidade=D(1000), tipo="entrada_compra")
    return dict(item=item, resina=resina, ext=ext)


def test_centro_valida_unidade(db):
    with pytest.raises(RegraViolada, match="inexistente"):
        cad.criar_centro(db, CentroIn(codigo="MR-X", nome="x", unidade_saida="XX"))
    with pytest.raises(ValueError):
        CentroIn(codigo="MR-X", nome="x", fator_contador=D(0))


def test_contador_em_pulsos_vira_barras_do_item(db, barra):
    o = ops.criar(db, item_id=barra["item"].id, quantidade=D(100))
    ops.liberar(db, o.id)
    meta = db.execute(text("SELECT nu_quantidade FROM tb_ordem_producao WHERE id_ordem=:i"), {"i": o.id_ordem_legado}).scalar()
    assert meta == 600_000                                     # 100 barras × 6 m ÷ 0,001 m/pulso
    db.execute(text("UPDATE tb_ordem_producao SET nu_produzido=60000 WHERE id_ordem=:i"), {"i": o.id_ordem_legado})   # 60 m
    (feito,) = legado.sincronizar_producao(db)
    assert round(feito["boa"], 3) == 10.0 and feito["medida_boa"] == 60.0 and feito["unidade"] == "M"
    assert legado.sincronizar_producao(db) == []               # idempotente
    op10 = o.operacoes[0]
    assert round(op10.medida_boa, 2) == D("60.00")


def test_contador_reiniciado_no_clp_nao_perde_pecas(db, barra):
    o = ops.criar(db, item_id=barra["item"].id, quantidade=D(100))
    ops.liberar(db, o.id)
    set_ = lambda v: db.execute(text("UPDATE tb_ordem_producao SET nu_produzido=:v WHERE id_ordem=:i"), {"v": v, "i": o.id_ordem_legado})
    set_(30000); legado.sincronizar_producao(db)               # 30 m
    set_(0); legado.sincronizar_producao(db)                   # CLP zerou
    set_(12000); legado.sincronizar_producao(db)               # +12 m
    assert round(o.operacoes[0].medida_boa, 2) == D("42.00")


def test_apontamento_manual_na_unidade_da_maquina_ou_do_item(db, barra):
    o = ops.criar(db, item_id=barra["item"].id, quantidade=D(100))
    ops.liberar(db, o.id)
    ap = ops.apontar(db, o.id, 10, boa=D(30))                  # 30 m (padrão: unidade da máquina)
    assert round(ap.quantidade_boa, 3) == D("5.000") and ap.medida_boa == D(30) and ap.unidade_medida == "M"
    ap = ops.apontar(db, o.id, 10, boa=D(5), unidade="item")   # 5 barras
    assert ap.quantidade_boa == D(5) and round(ap.medida_boa, 2) == D(30)
    with pytest.raises(RegraViolada, match="unidade"):
        ops.apontar(db, o.id, 10, boa=D(1), unidade="xx")


def test_refugo_em_operacao_intermediaria_consome_material_e_encerrar_baixa_wip(db, barra):
    o = ops.criar(db, item_id=barra["item"].id, quantidade=D(10))
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(9), refugo=D(1), unidade="item")
    assert est.saldo(db, barra["resina"].id) == D(1000) - 2      # 1 peça refugada na op10 já gastou 2 kg
    ops.apontar(db, o.id, 20, boa=D(4), unidade="item")          # 5 peças ficam paradas no meio
    with pytest.raises(Conflito):
        ops.cancelar(db, o.id)                                   # tem produção: só encerra
    ops.encerrar(db, o.id)
    assert o.quantidade_produzida == D(4) and o.quantidade_refugo == D(1 + 5)
    assert est.saldo(db, barra["resina"].id) == D(1000) - 2 * 10  # 4 boas + 1 + 5 em processo = 10 peças de material


def test_op_usa_a_bom_congelada_na_criacao(db, barra):
    o = ops.criar(db, item_id=barra["item"].id, quantidade=D(10))
    cad.publicar_bom(db, cad.criar_bom(db, barra["item"].id, BomIn(linhas=[BomLinhaIn(componente_id=barra["resina"].id, quantidade=D(50))])).id)
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(10), unidade="item")
    ops.apontar(db, o.id, 20, boa=D(10), unidade="item")
    assert est.saldo(db, barra["resina"].id) == D(1000) - 20   # 2 kg/peça (BOM da criação), não 50 kg/peça


def test_tolerancia_de_excesso_barra_erro_de_digitacao_mas_nao_o_contador(db, barra):
    o = ops.criar(db, item_id=barra["item"].id, quantidade=D(10))
    ops.liberar(db, o.id)
    with pytest.raises(RegraViolada, match="passa da quantidade"):
        ops.apontar(db, o.id, 10, boa=D(100), unidade="item")
    ops.apontar(db, o.id, 10, boa=D(11), unidade="item")       # 10 % de tolerância
    ops.apontar(db, o.id, 10, boa=D(500), origem="mes", unidade="item")   # a máquina manda


def test_sessao_db_commita_antes_de_responder():
    """FastAPI ≥ 0.118 roda o pós-yield DEPOIS de enviar a resposta; sem scope='function' o commit vira corrida (perda de atualização)."""
    import inspect
    from fastapi import Depends
    if "scope" in inspect.signature(Depends).parameters:
        assert SessaoDB.scope == "function"
