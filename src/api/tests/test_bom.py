from decimal import Decimal as D

import pytest

from api.domains.cadastros import bom


def _boms(*dados):
    m = {b.item_id: b for b in dados}
    return lambda i: m.get(i)


def L(c, q, p=0):
    return bom.LinhaBom(c, D(str(q)), D(str(p)))


def test_explosao_simples_proporcional_a_base():
    # 10 unidades do item 1 usam 2 do item 2 por unidade; base 1
    b = _boms(bom.BomDados(1, D(1), (L(2, 2),)))
    r = bom.explodir(b, 1, D(10))
    assert [(n.item_id, n.quantidade, n.nivel) for n in r.itens] == [(2, D(20), 1)]


def test_base_da_bom_e_perda():
    # BOM produz 10 pais com 5 do componente; perda de 20% majora: 5 / 0,8 = 6,25 para 10 pais
    b = _boms(bom.BomDados(1, D(10), (L(2, 5, 20),)))
    r = bom.explodir(b, 1, D(10))
    assert r.itens[0].quantidade == D("6.25")
    assert bom.explodir(b, 1, D(20)).itens[0].quantidade == D("12.5")


def test_multinivel_e_consolidacao():
    # 1 -> 2 (x2) e 3 (x1); 2 -> 3 (x3), 4 (x1)   => 3 aparece em dois níveis
    b = _boms(bom.BomDados(1, D(1), (L(2, 2), L(3, 1))), bom.BomDados(2, D(1), (L(3, 3), L(4, 1))))
    r = bom.explodir(b, 1, D(5))
    cons = r.consolidada()
    assert cons[2] == D(10)
    assert cons[3] == D(5) + D(30)           # 5 direto + (10 do item 2 * 3)
    assert cons[4] == D(10)
    assert {n.nivel for n in r.itens} == {1, 2}


def test_ciclo_e_detectado():
    b = _boms(bom.BomDados(1, D(1), (L(2, 1),)), bom.BomDados(2, D(1), (L(1, 1),)))
    with pytest.raises(bom.CicloNaBom):
        bom.explodir(b, 1, D(1))


def test_perda_100_e_invalida():
    b = _boms(bom.BomDados(1, D(1), (L(2, 1, 100),)))
    with pytest.raises(Exception):
        bom.explodir(b, 1, D(1))


def test_custo_material_recursivo():
    # item 1 = 2 x item 2 (custo 3) + 1 x item 3 (custo 4)  => 10
    b = _boms(bom.BomDados(1, D(1), (L(2, 2), L(3, 1))))
    custo = {2: D(3), 3: D(4)}
    assert bom.custo_material(b, lambda i: custo[i], 1) == D(10)
    # com perda de 50% no item 2 dobra o consumo: 2/0,5*3 + 4 = 16
    b2 = _boms(bom.BomDados(1, D(1), (L(2, 2, 50), L(3, 1))))
    assert bom.custo_material(b2, lambda i: custo[i], 1) == D(16)
    # custo do semiacabado vem da própria BOM
    b3 = _boms(bom.BomDados(1, D(1), (L(2, 1),)), bom.BomDados(2, D(1), (L(3, 2),)))
    assert bom.custo_material(b3, lambda i: custo[i], 1) == D(8)
