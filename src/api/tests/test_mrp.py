from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from api.domains.cadastros.bom import BomDados, CicloNaBom, LinhaBom
from api.domains.pcp.mrp import Demanda, EntradaMRP, ItemMRP, Recebimento, dimensionar_lote, rodar_mrp

HOJE = date(2026, 9, 24)


def L(c, q, p=0):
    return LinhaBom(c, D(str(q)), D(str(p)))


def entrada(itens, boms=(), estoque=None, demandas=(), receb=(), reposicao=(), horizonte=90):
    m = {b.item_id: b for b in boms}
    return EntradaMRP(hoje=HOJE, horizonte_dias=horizonte, itens={i.id: i for i in itens}, obter_bom=lambda i: m.get(i),
                      estoque={k: D(str(v)) for k, v in (estoque or {}).items()}, demandas=list(demandas),
                      recebimentos=list(receb), itens_reposicao=tuple(reposicao))


def dem(item, dias, q, o="PV-1"):
    return Demanda(item, HOJE + timedelta(days=dias), D(str(q)), o)


def test_compra_liquida_contra_estoque_e_desloca_pelo_lead_time():
    r = rodar_mrp(entrada([ItemMRP(1, "MP", lead_time_dias=5)], estoque={1: 30}, demandas=[dem(1, 10, 100)]))
    (s,) = r.sugestoes
    assert (s.tipo, s.quantidade, s.necessario_em, s.liberar_em, s.atrasada) == \
        ("compra", D(70), HOJE + timedelta(10), HOJE + timedelta(5), False)
    assert s.origens == ["PV-1"]


def test_estoque_suficiente_nao_gera_sugestao():
    assert rodar_mrp(entrada([ItemMRP(1)], estoque={1: 100}, demandas=[dem(1, 3, 100)])).sugestoes == []


def test_recebimento_programado_reduz_a_necessidade():
    r = rodar_mrp(entrada([ItemMRP(1, lead_time_dias=2)], estoque={1: 10}, demandas=[dem(1, 10, 50)],
                          receb=[Recebimento(1, HOJE + timedelta(5), D(30), "PC-9")]))
    assert r.sugestoes[0].quantidade == D(10)                              # 50 - 10 - 30


def test_recebimento_depois_da_demanda_nao_ajuda():
    r = rodar_mrp(entrada([ItemMRP(1, lead_time_dias=2)], demandas=[dem(1, 5, 50)],
                          receb=[Recebimento(1, HOJE + timedelta(20), D(50))]))
    assert r.sugestoes[0].quantidade == D(50)


def test_estoque_de_seguranca_eleva_a_necessidade_e_repoe_sem_demanda():
    it = ItemMRP(1, lead_time_dias=1, estoque_seguranca=D(20))
    r = rodar_mrp(entrada([it], estoque={1: 5}, demandas=[dem(1, 10, 10)]))
    # o saldo projetado nunca pode ficar abaixo da segurança: já hoje (5 < 20) falta 15 (atrasado: lead time 1d),
    # e após consumir 10 em D+10 falta mais 10
    assert [(s.quantidade, s.necessario_em, s.atrasada) for s in r.sugestoes] ==         [(D(15), HOJE, True), (D(10), HOJE + timedelta(10), False)]
    r2 = rodar_mrp(entrada([it], estoque={1: 5}, reposicao=[1]))
    assert r2.sugestoes[0].quantidade == D(15) and r2.sugestoes[0].necessario_em == HOJE


def test_lote_minimo_e_multiplo():
    it = ItemMRP(1, lote_minimo=D(100), lote_multiplo=D(25))
    assert dimensionar_lote(D(10), it) == D(100)
    assert dimensionar_lote(D(130), it) == D(150)
    assert dimensionar_lote(D(150), it) == D(150)
    assert dimensionar_lote(D(7), ItemMRP(1, lote_minimo=D(100), politica="sob_encomenda")) == D(7)   # lote a lote


def test_lote_maior_que_a_necessidade_cobre_demandas_seguintes():
    it = ItemMRP(1, lote_minimo=D(100))
    r = rodar_mrp(entrada([it], demandas=[dem(1, 5, 30), dem(1, 15, 30)]))
    assert len(r.sugestoes) == 1 and r.sugestoes[0].quantidade == D(100)  # sobra 70 cobre os 30 da segunda demanda


def test_multinivel_com_lead_times_e_estoque_intermediario():
    # PV: 10 acabados (1) em D+20.  1 = 2xSA(2) + 1xMP1(3).  2 = 3xMP2(4).  estoque de SA: 5
    itens = [ItemMRP(1, "FG", 2), ItemMRP(2, "SA", 3), ItemMRP(3, "MP1", 7), ItemMRP(4, "MP2", 7)]
    boms = [BomDados(1, D(1), (L(2, 2), L(3, 1))), BomDados(2, D(1), (L(4, 3),))]
    r = rodar_mrp(entrada(itens, boms, estoque={2: 5}, demandas=[dem(1, 20, 10)]))
    por_item = {s.item_id: s for s in r.sugestoes}
    d = lambda n: HOJE + timedelta(days=n)
    assert (por_item[1].tipo, por_item[1].quantidade, por_item[1].liberar_em) == ("producao", D(10), d(18))
    assert (por_item[2].tipo, por_item[2].quantidade, por_item[2].liberar_em) == ("producao", D(15), d(15))   # 20 - 5 em estoque
    assert (por_item[3].tipo, por_item[3].quantidade, por_item[3].liberar_em) == ("compra", D(10), d(11))
    assert (por_item[4].tipo, por_item[4].quantidade, por_item[4].liberar_em) == ("compra", D(45), d(8))     # 15 x 3, necessário em D+15, lead time 7
    assert not r.alertas


def test_perda_majora_a_demanda_dos_componentes():
    itens = [ItemMRP(1, "FG"), ItemMRP(2, "MP")]
    r = rodar_mrp(entrada(itens, [BomDados(1, D(1), (L(2, 4, 20),))], demandas=[dem(1, 10, 10)]))
    assert {s.item_id: s.quantidade for s in r.sugestoes}[2] == D(50)      # 10 x 4 / 0,8


def test_prazo_impossivel_sai_atrasado_e_liberado_hoje():
    r = rodar_mrp(entrada([ItemMRP(1, "MP", lead_time_dias=15)], demandas=[dem(1, 5, 10)]))
    s = r.sugestoes[0]
    assert s.atrasada and s.liberar_em == HOJE and s.necessario_em == HOJE + timedelta(5)
    assert r.alertas and "prazo em risco" in r.alertas[0]


def test_demanda_vencida_vai_para_hoje_e_alem_do_horizonte_e_ignorada():
    r = rodar_mrp(entrada([ItemMRP(1)], demandas=[dem(1, -10, 5), dem(1, 200, 99)], horizonte=30))
    assert [s.quantidade for s in r.sugestoes] == [D(5)]
    assert any("além do horizonte" in a for a in r.alertas)


def test_item_sob_encomenda_ignora_seguranca_e_lote():
    it = ItemMRP(1, estoque_seguranca=D(50), lote_minimo=D(100), politica="sob_encomenda")
    r = rodar_mrp(entrada([it], estoque={1: 0}, demandas=[dem(1, 5, 7)]))
    assert r.sugestoes[0].quantidade == D(7)


def test_componente_compartilhado_soma_demandas_de_pais_diferentes():
    itens = [ItemMRP(1, "A"), ItemMRP(2, "B"), ItemMRP(3, "MP")]
    boms = [BomDados(1, D(1), (L(3, 2),)), BomDados(2, D(1), (L(3, 5),))]
    r = rodar_mrp(entrada(itens, boms, demandas=[dem(1, 10, 3, "PV-A"), dem(2, 10, 1, "PV-B")]))
    mp = [s for s in r.sugestoes if s.item_id == 3]
    assert sum(s.quantidade for s in mp) == D(3 * 2 + 1 * 5)
    assert set(mp[0].origens) == {"PV-A", "PV-B"}


def test_ciclo_na_bom_e_detectado():
    itens = [ItemMRP(1), ItemMRP(2)]
    boms = [BomDados(1, D(1), (L(2, 1),)), BomDados(2, D(1), (L(1, 1),))]
    with pytest.raises(CicloNaBom):
        rodar_mrp(entrada(itens, boms, demandas=[dem(1, 5, 1)]))


def test_resultado_ordenado_por_data_de_liberacao():
    itens = [ItemMRP(1, lead_time_dias=1), ItemMRP(2, lead_time_dias=10)]
    r = rodar_mrp(entrada(itens, demandas=[dem(1, 15, 1), dem(2, 15, 1)]))
    assert [s.item_id for s in r.sugestoes] == [2, 1]
