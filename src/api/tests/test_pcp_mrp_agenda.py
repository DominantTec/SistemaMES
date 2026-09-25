from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import BomIn, BomLinhaIn, CentroIn, ItemIn, OperacaoIn, PessoaIn, RoteiroIn
from api.domains.comercial import service as pv
from api.domains.estoque import service as est
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.pcp import agenda_service as ags, mrp_service as mrp, service as ops
from api.domains.suprimentos import service as pc

HOJE = date(2026, 9, 24)                       # quinta-feira


@pytest.fixture()
def cena(db):
    """FG = 2 x MP-A + 1 x SA;  SA = 3 x MP-B.  Lead times: FG 2d, SA 3d, MP-A 5d, MP-B 6d."""
    it = lambda cod, tipo, lt=0, **kw: cad.criar_item(db, ItemIn(codigo=cod, descricao=cod, tipo=tipo, lead_time_dias=lt, **kw))
    mp_a, mp_b = it("MR-MPA", "materia_prima", 5, custo_padrao=D(2)), it("MR-MPB", "materia_prima", 6, custo_padrao=D(1))
    sa, fg = it("MR-SA", "semiacabado", 3), it("MR-FG", "acabado", 2, preco_venda=D(100))
    cad.publicar_bom(db, cad.criar_bom(db, sa.id, BomIn(linhas=[BomLinhaIn(componente_id=mp_b.id, quantidade=D(3))])).id)
    cad.publicar_bom(db, cad.criar_bom(db, fg.id, BomIn(linhas=[BomLinhaIn(componente_id=mp_a.id, quantidade=D(2)),
                                                                BomLinhaIn(componente_id=sa.id, quantidade=D(1))])).id)
    prensa = cad.criar_centro(db, CentroIn(codigo="MR-PRENSA", nome="Prensa", capacidade_horas_dia=D(8), eficiencia_pct=D(100)))
    for item, ciclo in ((fg, 360), (sa, 180)):                      # FG: 6 min/peça · SA: 3 min/peça
        r = cad.criar_roteiro(db, item.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=prensa.id, ciclo_seg=D(ciclo))]))
        cad.publicar_roteiro(db, r.id)
    cliente = cad.criar_pessoa(db, PessoaIn(razao_social="Cliente MR", eh_cliente=True))
    forn = cad.criar_pessoa(db, PessoaIn(razao_social="Forn MR", eh_fornecedor=True))
    return dict(mp_a=mp_a, mp_b=mp_b, sa=sa, fg=fg, prensa=prensa, cliente=cliente, forn=forn)


def pedido(db, c, qtd, dias=30):
    p = pv.criar(db, cliente_id=c["cliente"].id, entrega_prometida=HOJE + timedelta(days=dias), itens=[{"item_id": c["fg"].id, "quantidade": qtd}])
    return pv.aprovar(db, p.id)


def por_codigo(db, sugs):
    out = {}
    for s in sugs:
        out.setdefault(cad.obter_item(db, s.item_id).codigo, []).append(s)
    return out


# ── MRP ───────────────────────────────────────────────────────────────────────
def test_mrp_explode_pedido_em_producao_e_compras(db, cena):
    p = pedido(db, cena, 10)
    ex, sugs, res = mrp.executar(db, hoje=HOJE, horizonte_dias=90)
    s = por_codigo(db, [x for x in sugs])
    fg, sa, a, b = s["MR-FG"][0], s["MR-SA"][0], s["MR-MPA"][0], s["MR-MPB"][0]
    assert (fg.tipo, fg.quantidade, fg.necessario_em, fg.liberar_em) == ("producao", D(10), HOJE + timedelta(30), HOJE + timedelta(28))
    assert (sa.tipo, sa.quantidade, sa.necessario_em) == ("producao", D(10), HOJE + timedelta(28))
    assert (a.tipo, a.quantidade, a.liberar_em) == ("compra", D(20), HOJE + timedelta(23))     # 28 - 5
    assert (sa.liberar_em, b.tipo, b.quantidade, b.liberar_em) == (HOJE + timedelta(25), "compra", D(30), HOJE + timedelta(19))   # SA em D+25; MP-B: 25 - 6
    assert p.numero in fg.detalhes["origens"]
    assert ex.resumo["sugestoes"] == 4 and ex.resumo["atrasadas"] == 0


def test_mrp_considera_estoque_compras_abertas_e_ops_existentes(db, cena):
    pedido(db, cena, 10)
    est.registrar_movimento(db, item_id=cena["mp_a"].id, quantidade=D(8), tipo="entrada_compra")            # cobre 8 dos 20 de MP-A
    oc = pc.criar(db, fornecedor_id=cena["forn"].id, previsao_entrega=HOJE + timedelta(10), itens=[{"item_id": cena["mp_a"].id, "quantidade": 7}])
    pc.enviar(db, oc.id)                                                                                    # e mais 7 a caminho
    _, sugs, _ = mrp.executar(db, hoje=HOJE)
    assert por_codigo(db, sugs)["MR-MPA"][0].quantidade == D(5)                                             # 20 - 8 - 7
    # já existe uma OP firme de SA para 10 unidades: o MRP não sugere outra
    op_sa = ops.criar(db, item_id=cena["sa"].id, quantidade=D(10), necessario_em=HOJE + timedelta(20))
    ops.firmar(db, op_sa.id)
    _, sugs2, _ = mrp.executar(db, hoje=HOJE)
    cods = por_codigo(db, sugs2)
    assert "MR-SA" not in cods
    assert cods["MR-MPB"][0].quantidade == D(30)                          # a OP existente ainda vai consumir MP-B (demanda dependente)


def test_mrp_marca_atraso_quando_o_prazo_e_impossivel(db, cena):
    pedido(db, cena, 10, dias=4)                                          # 4 dias: não dá para comprar MP-A (5d) nem MP-B
    ex, sugs, res = mrp.executar(db, hoje=HOJE)
    assert ex.resumo["atrasadas"] >= 2 and any("prazo em risco" in a for a in res.alertas)
    assert all(s.liberar_em >= HOJE for s in sugs)


def test_nova_execucao_descarta_sugestoes_antigas_nao_convertidas(db, cena):
    pedido(db, cena, 10)
    _, primeiras, _ = mrp.executar(db, hoje=HOJE)
    mrp.executar(db, hoje=HOJE)
    assert all(s.status == "descartada" for s in primeiras)
    assert len(mrp.listar_sugestoes(db)) == 4


def test_converter_sugestoes_em_op_e_pedido_de_compra(db, cena):
    pedido(db, cena, 10)
    _, sugs, _ = mrp.executar(db, hoje=HOJE)
    s = por_codigo(db, sugs)
    r = mrp.converter(db, s["MR-FG"][0].id)
    op = ops.obter(db, r["id"])
    assert (op.status, op.origem, op.quantidade, op.necessario_em) == ("planejada", "mrp", D(10), HOJE + timedelta(30))
    with pytest.raises(RegraViolada, match="fornecedor"):
        mrp.converter(db, s["MR-MPA"][0].id)
    rc = mrp.converter(db, s["MR-MPA"][0].id, fornecedor_id=cena["forn"].id)
    compra = pc.obter(db, rc["id"])
    assert compra.status == "rascunho" and compra.itens[0].quantidade == D(20) and compra.previsao_entrega == HOJE + timedelta(28)
    with pytest.raises(Conflito):
        mrp.converter(db, s["MR-FG"][0].id)                               # já convertida
    mrp.descartar(db, s["MR-SA"][0].id)
    assert {x.item_id for x in mrp.listar_sugestoes(db)} == {cena["mp_b"].id}


def test_reposicao_por_estoque_de_seguranca_sem_demanda(db, cena):
    cad.atualizar_item(db, cena["mp_b"].id, ItemIn(codigo="MR-MPB", descricao="MR-MPB", tipo="materia_prima", lead_time_dias=6,
                                                   custo_padrao=D(1), estoque_seguranca=D(40)))
    est.registrar_movimento(db, item_id=cena["mp_b"].id, quantidade=D(15), tipo="entrada_compra")
    _, sugs, _ = mrp.executar(db, hoje=HOJE)
    s = por_codigo(db, sugs)["MR-MPB"][0]
    assert s.quantidade == D(25) and s.necessario_em == HOJE


def test_horizonte_invalido(db, cena):
    with pytest.raises(RegraViolada):
        mrp.executar(db, hoje=HOJE, horizonte_dias=0)


# ── Programação de capacidade ────────────────────────────────────────────────
INI = datetime(2026, 9, 21, 8, 0)                                          # segunda 08:00


def op_aberta(db, c, item, qtd, prazo, prioridade=0):
    o = ops.criar(db, item_id=item.id, quantidade=D(qtd), necessario_em=prazo, prioridade=prioridade)
    ops.firmar(db, o.id)
    return o


def test_reprogramar_grava_janelas_respeitando_a_capacidade(db, cena):
    o1 = op_aberta(db, cena, cena["fg"], 100, date(2026, 9, 30))           # 100 x 6 min = 10 h → estoura 1 dia (8 h)
    res = ags.reprogramar(db, a_partir_de=INI)
    assert res["ordens"] == 1 and res["atrasos"] == []
    assert o1.inicio_planejado.replace(tzinfo=None) == INI
    assert o1.fim_planejado.replace(tzinfo=None) == datetime(2026, 9, 22, 10, 0)
    assert o1.operacoes[0].fim_planejado is not None


def test_ordens_competem_e_o_atraso_e_detectado(db, cena):
    a = op_aberta(db, cena, cena["fg"], 80, date(2026, 9, 21))             # 8 h, prazo = segunda (cabe)
    b = op_aberta(db, cena, cena["fg"], 40, date(2026, 9, 21))             # 4 h, mesmo prazo → vai para terça: atrasa 1 dia
    r = ags.reprogramar(db, a_partir_de=INI)
    assert [(x["ordem_id"], x["dias_atraso"]) for x in r["atrasos"]] == [(b.id, 1)]
    assert a.fim_planejado < b.fim_planejado


def test_simular_nao_grava_e_maquina_parada_empurra_o_fim(db, cena):
    o = op_aberta(db, cena, cena["fg"], 80, date(2026, 9, 25))
    base, _ = ags.simular(db, a_partir_de=INI)
    parada, _ = ags.simular(db, a_partir_de=INI, centros_parados={cena["prensa"].id: [date(2026, 9, 21), date(2026, 9, 22)]})
    assert base.fim_da_ordem(o.id).date() == date(2026, 9, 21)
    assert parada.fim_da_ordem(o.id).date() == date(2026, 9, 23)           # segunda e terça paradas
    assert o.inicio_planejado is None                                      # simular não escreve nada


def test_prioridade_override_muda_a_ordem_na_simulacao(db, cena):
    a = op_aberta(db, cena, cena["fg"], 80, date(2026, 9, 21))
    b = op_aberta(db, cena, cena["fg"], 80, date(2026, 9, 22))
    normal, _ = ags.simular(db, a_partir_de=INI, regra="prioridade")
    urgente, _ = ags.simular(db, a_partir_de=INI, regra="prioridade", prioridade_override={b.id: 10})
    assert normal.fim_da_ordem(a.id) < normal.fim_da_ordem(b.id)
    assert urgente.fim_da_ordem(b.id) < urgente.fim_da_ordem(a.id)


def test_carga_mostra_utilizacao_por_dia(db, cena):
    op_aberta(db, cena, cena["fg"], 60, date(2026, 9, 25))                 # 6 h
    linhas = ags.carga(db, date(2026, 9, 21), date(2026, 9, 27), a_partir_de=INI)
    assert len(linhas) == 1 and linhas[0]["horas"] == D(6) and linhas[0]["utilizacao_pct"] == D(75)


# ── Promessa de entrega (ATP/CTP) ────────────────────────────────────────────
def test_promessa_do_estoque_quando_ha_saldo(db, cena):
    est.registrar_movimento(db, item_id=cena["fg"].id, quantidade=D(50), tipo="entrada_producao")
    r = ags.promessa_entrega(db, cena["fg"].id, D(30), hoje=INI)
    assert r["origem"] == "estoque" and r["data_prometida"] == INI.date()


def test_promessa_de_producao_soma_fila_e_espera_de_material(db, cena):
    op_aberta(db, cena, cena["fg"], 80, date(2026, 9, 30))                 # fila: 8 h na segunda
    est.registrar_movimento(db, item_id=cena["mp_a"].id, quantidade=D(1000), tipo="entrada_compra")
    est.registrar_movimento(db, item_id=cena["sa"].id, quantidade=D(1000), tipo="entrada_producao")
    r = ags.promessa_entrega(db, cena["fg"].id, D(40), hoje=INI)           # 4 h: entra na terça
    assert r["origem"] == "producao" and r["data_prometida"] == date(2026, 9, 22) and r["espera_material_dias"] == 0
    # sem MP-A no estoque: espera o lead time de compra (5 dias) antes de começar
    est.registrar_movimento(db, item_id=cena["mp_a"].id, quantidade=D(1000), tipo="ajuste")                 # (mantém saldo alto)
    sem = ags.promessa_entrega(db, cena["fg"].id, D(4000), hoje=INI)       # exige mais MP-A do que há
    assert sem["espera_material_dias"] == 5 and sem["faltas_material"][0]["item"] == "MR-MPA"
    assert sem["data_prometida"] >= (INI + timedelta(days=5)).date()
