from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import BomIn, BomLinhaIn, CentroIn, ItemIn, OperacaoIn, RoteiroIn
from api.domains.estoque import service as est
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.pcp import legado, service as ops


@pytest.fixture()
def fabrica(db):
    """FG (acabado) = 2 x MP-A + 1 x SA;  SA (semiacabado) = 3 x MP-B.   Roteiro FG: corte → montagem."""
    it = lambda cod, tipo, **kw: cad.criar_item(db, ItemIn(codigo=cod, descricao=cod, tipo=tipo, **kw))
    mp_a, mp_b = it("PO-MPA", "materia_prima", custo_padrao=D(2)), it("PO-MPB", "materia_prima", custo_padrao=D(1))
    sa, fg = it("PO-SA", "semiacabado"), it("PO-FG", "acabado", preco_venda=D(50))
    cad.publicar_bom(db, cad.criar_bom(db, sa.id, BomIn(linhas=[BomLinhaIn(componente_id=mp_b.id, quantidade=D(3))])).id)
    cad.publicar_bom(db, cad.criar_bom(db, fg.id, BomIn(linhas=[BomLinhaIn(componente_id=mp_a.id, quantidade=D(2)),
                                                                BomLinhaIn(componente_id=sa.id, quantidade=D(1))])).id)
    corte = cad.criar_centro(db, CentroIn(codigo="PO-CORTE", nome="Corte"))
    monta = cad.criar_centro(db, CentroIn(codigo="PO-MONTA", nome="Montagem"))
    for item, ops_ in ((fg, [(10, corte, 30), (20, monta, 60)]), (sa, [(10, corte, 20)])):
        r = cad.criar_roteiro(db, item.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=s_, centro_trabalho_id=c.id, ciclo_seg=D(cy)) for s_, c, cy in ops_]))
        cad.publicar_roteiro(db, r.id)
    return dict(mp_a=mp_a, mp_b=mp_b, sa=sa, fg=fg, corte=corte, monta=monta)


def abastecer(db, f, a=100, b=100, sa=0):
    est.registrar_movimento(db, item_id=f["mp_a"].id, quantidade=D(a), tipo="entrada_compra")
    est.registrar_movimento(db, item_id=f["mp_b"].id, quantidade=D(b), tipo="entrada_compra")
    if sa:
        est.registrar_movimento(db, item_id=f["sa"].id, quantidade=D(sa), tipo="entrada_producao")


def test_criar_op_congela_bom_e_roteiro(db, fabrica):
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    assert o.numero.startswith("OP-") and o.status == "planejada"
    assert o.bom_id and o.roteiro_id and [(x.sequencia, x.ciclo_seg) for x in o.operacoes] == [(10, D(30)), (20, D(60))]


def test_criar_op_exige_roteiro_e_item_produzivel(db, fabrica):
    sem_rot = cad.criar_item(db, ItemIn(codigo="PO-SEMROT", descricao="x", tipo="acabado"))
    with pytest.raises(RegraViolada, match="roteiro"):
        ops.criar(db, item_id=sem_rot.id, quantidade=D(1))
    with pytest.raises(RegraViolada):
        ops.criar(db, item_id=fabrica["mp_a"].id, quantidade=D(1))
    with pytest.raises(RegraViolada):
        ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(0))


def test_liberar_reserva_material_e_devolve_as_faltas(db, fabrica):
    abastecer(db, fabrica, a=15, b=100, sa=4)                         # faltam MP-A (precisa 20) e SA (precisa 10)
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    o, faltas = ops.liberar(db, o.id)
    assert o.status == "liberada"
    assert {f["codigo"]: (f["reservado"], f["falta"]) for f in faltas} == {"PO-MPA": (15.0, 5.0), "PO-SA": (4.0, 6.0)}
    assert est.posicao(db, fabrica["mp_a"].id).reservado == D(15)


def test_producao_completa_faz_backflush_e_encerra(db, fabrica):
    abastecer(db, fabrica, a=100, b=100, sa=20)
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(11))                                # corte faz 1 a mais para cobrir o refugo da montagem
    assert o.status == "em_execucao" and est.saldo(db, fabrica["fg"].id) == 0    # ainda não chegou ao fim do roteiro
    ops.apontar(db, o.id, 20, boa=D(4), refugo=D(1))                    # montagem: 5 peças passaram (4 boas + 1 refugo)
    assert o.quantidade_produzida == D(4) and o.quantidade_refugo == D(1)
    assert est.saldo(db, fabrica["fg"].id) == D(4)
    assert est.saldo(db, fabrica["mp_a"].id) == D(100) - D(2) * 5       # refugo também gastou material
    assert est.saldo(db, fabrica["sa"].id) == D(20) - 5
    ops.apontar(db, o.id, 20, boa=D(5))                                 # segunda parte: completa 9 boas...
    ops.apontar(db, o.id, 20, boa=D(1))                                 # ...e a 10ª
    assert o.status == "encerrada" and o.quantidade_produzida == D(10)
    assert est.saldo(db, fabrica["fg"].id) == D(10)
    assert est.posicao(db, fabrica["mp_a"].id).reservado == 0           # reservas liberadas no encerramento
    m = est.movimentos(db, item_id=fabrica["fg"].id)[0]
    assert m.tipo == "entrada_producao" and m.custo_unitario == D(7)     # 2 x MP-A(2) + SA(3 x MP-B(1)) — custo rolado pela BOM


def test_operacao_nao_processa_mais_que_a_anterior_entregou(db, fabrica):
    abastecer(db, fabrica, sa=50)
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(3))
    with pytest.raises(RegraViolada, match="só tem 3"):
        ops.apontar(db, o.id, 20, boa=D(4))
    ops.apontar(db, o.id, 20, boa=D(3))


def test_apontamento_exige_op_liberada(db, fabrica):
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(1))
    with pytest.raises(Conflito):
        ops.apontar(db, o.id, 10, boa=D(1))
    with pytest.raises(RegraViolada):
        ops.apontar(db, o.id, 10, boa=D(0))


def test_encerramento_manual_e_cancelamento(db, fabrica):
    abastecer(db, fabrica, sa=50)
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    ops.liberar(db, o.id)
    with pytest.raises(Conflito, match="sem produção"):
        ops.encerrar(db, o.id)
    ops.cancelar(db, o.id)
    assert o.status == "cancelada" and est.posicao(db, fabrica["mp_a"].id).reservado == 0
    o2 = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    ops.liberar(db, o2.id)
    ops.apontar(db, o2.id, 10, boa=D(6))
    ops.apontar(db, o2.id, 20, boa=D(6))
    ops.encerrar(db, o2.id)                                             # short close: 6 de 10
    assert o2.status == "encerrada" and o2.quantidade_produzida == D(6)
    with pytest.raises(Conflito):
        ops.cancelar(db, o2.id)


def test_op_publica_eventos_na_outbox(db, fabrica):
    abastecer(db, fabrica, sa=50)
    db.execute(text("DELETE FROM core.outbox_evento"))
    o = ops.criar(db, item_id=fabrica["sa"].id, quantidade=D(2))
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(2))                                 # SA só tem 1 operação: encerra
    tipos = [t.split(".")[-1] for (t,) in db.execute(text("select tipo from core.outbox_evento order by id"))]
    assert "OPLiberada" in tipos and "ProducaoApontada" in tipos and tipos[-1] == "OPConcluida"


# ── ponte com o chão de fábrica legado ────────────────────────────────────────
def test_sombra_no_legado_e_sincronizacao_de_producao(db, fabrica):
    db.execute(text("INSERT INTO tb_linha_producao (tx_name) VALUES ('LINHA-PO')"))
    linha = db.execute(text("SELECT id_linha_producao FROM tb_linha_producao WHERE tx_name='LINHA-PO'")).scalar()
    ihm = db.execute(text("INSERT INTO tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name) VALUES ('10.0.0.9','502',:l,'PO-IHM') RETURNING id_ihm"),
                     {"l": linha}).scalar()
    cad.atualizar_centro(db, fabrica["monta"].id, CentroIn(codigo="PO-MONTA", nome="Montagem", id_ihm=ihm))
    abastecer(db, fabrica, sa=50)
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(10))
    ops.liberar(db, o.id)
    assert o.id_ordem_legado is not None
    assert db.execute(text("select nu_numero_op, id_linha_producao, tx_status from tb_ordem_producao where id_ordem=:i"), {"i": o.id_ordem_legado}).one() \
        == (o.numero, linha, "fila")
    ops.apontar(db, o.id, 10, boa=D(10))
    # o CLP conta 4 boas + 1 refugo na máquina da montagem → o ERP recebe o delta como apontamento 'mes'
    db.execute(text("UPDATE tb_ordem_producao SET nu_produzido=4, nu_refugo=1 WHERE id_ordem=:i"), {"i": o.id_ordem_legado})
    feitos = legado.sincronizar_producao(db)
    assert [{k: f[k] for k in ("ordem_id", "numero", "boa", "refugo")} for f in feitos] == [{"ordem_id": o.id, "numero": o.numero, "boa": 4.0, "refugo": 1.0}]
    assert legado.sincronizar_producao(db) == []                         # idempotente
    db.execute(text("UPDATE tb_ordem_producao SET nu_produzido=7 WHERE id_ordem=:i"), {"i": o.id_ordem_legado})
    assert legado.sincronizar_producao(db)[0]["boa"] == 3.0
    assert o.quantidade_produzida == D(7) and est.saldo(db, fabrica["fg"].id) == D(7)


def test_sem_maquina_fisica_nao_ha_sombra(db, fabrica):
    abastecer(db, fabrica, sa=50)
    o = ops.criar(db, item_id=fabrica["fg"].id, quantidade=D(1))
    ops.liberar(db, o.id)
    assert o.id_ordem_legado is None
