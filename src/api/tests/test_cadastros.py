from decimal import Decimal as D

import pytest

from api.domains.cadastros import service as svc
from api.domains.cadastros.schemas import (BomIn, BomLinhaIn, CentroIn, ItemIn, OperacaoIn, PessoaIn, RoteiroIn)
from api.domains.nucleo.erros import Conflito, RegraViolada


def item(db, codigo, tipo="materia_prima", custo=0, **kw):
    return svc.criar_item(db, ItemIn(codigo=codigo, descricao=f"Item {codigo}", tipo=tipo, custo_padrao=D(str(custo)), **kw))


def test_pessoa_precisa_de_papel_e_documento_e_unico(db):
    with pytest.raises(RegraViolada):
        svc.criar_pessoa(db, PessoaIn(razao_social="Sem papel"))
    p = svc.criar_pessoa(db, PessoaIn(razao_social="ACME", documento="11.111.111/0001-11", eh_cliente=True))
    assert p.id and p.eh_cliente
    with pytest.raises(Conflito):
        svc.criar_pessoa(db, PessoaIn(razao_social="ACME 2", documento="11.111.111/0001-11", eh_fornecedor=True))


def test_item_codigo_unico_e_unidade_valida(db):
    item(db, "T-100")
    with pytest.raises(Conflito):
        item(db, "T-100")
    with pytest.raises(RegraViolada):
        item(db, "T-101", unidade="XX")


def test_bom_publicar_troca_revisao_vigente(db):
    pai, a, b = item(db, "T-PAI", "acabado"), item(db, "T-A", custo=2), item(db, "T-B", custo=5)
    b1 = svc.criar_bom(db, pai.id, BomIn(linhas=[BomLinhaIn(componente_id=a.id, quantidade=D(2))]))
    assert b1.revisao == 1 and b1.status == "rascunho"
    svc.publicar_bom(db, b1.id)
    b2 = svc.criar_bom(db, pai.id, BomIn(linhas=[BomLinhaIn(componente_id=a.id, quantidade=D(1)), BomLinhaIn(componente_id=b.id, quantidade=D(1))]))
    assert b2.revisao == 2
    svc.publicar_bom(db, b2.id)
    db.refresh(b1)
    assert (b1.status, b2.status) == ("obsoleta", "vigente")
    assert svc.bom_vigente(db, pai.id).id == b2.id
    assert svc.custo_unitario(db, pai.id) == D(7)
    with pytest.raises(RegraViolada):
        svc.publicar_bom(db, b1.id)          # obsoleta não volta


def test_bom_regras(db):
    pai, mp = item(db, "T-P2", "acabado"), item(db, "T-MP")
    with pytest.raises(RegraViolada):
        svc.criar_bom(db, mp.id, BomIn(linhas=[BomLinhaIn(componente_id=pai.id, quantidade=D(1))]))     # MP não tem BOM
    with pytest.raises(RegraViolada):
        svc.criar_bom(db, pai.id, BomIn(linhas=[BomLinhaIn(componente_id=pai.id, quantidade=D(1))]))    # auto-referência
    with pytest.raises(RegraViolada):
        svc.criar_bom(db, pai.id, BomIn(linhas=[BomLinhaIn(componente_id=mp.id, quantidade=D(1)), BomLinhaIn(componente_id=mp.id, quantidade=D(2))]))


def test_ciclo_na_publicacao_e_recusado(db):
    a, b = item(db, "T-CA", "semiacabado"), item(db, "T-CB", "semiacabado")
    svc.publicar_bom(db, svc.criar_bom(db, a.id, BomIn(linhas=[BomLinhaIn(componente_id=b.id, quantidade=D(1))])).id)
    ciclo = svc.criar_bom(db, b.id, BomIn(linhas=[BomLinhaIn(componente_id=a.id, quantidade=D(1))]))
    with pytest.raises(RegraViolada):
        svc.publicar_bom(db, ciclo.id)


def test_explosao_pelo_servico(db):
    pai, semi, mp = item(db, "T-E1", "acabado"), item(db, "T-E2", "semiacabado"), item(db, "T-E3")
    svc.publicar_bom(db, svc.criar_bom(db, semi.id, BomIn(linhas=[BomLinhaIn(componente_id=mp.id, quantidade=D(3))])).id)
    svc.publicar_bom(db, svc.criar_bom(db, pai.id, BomIn(linhas=[BomLinhaIn(componente_id=semi.id, quantidade=D(2))])).id)
    exp, itens = svc.explodir_item(db, pai.id, D(10))
    assert exp.consolidada() == {semi.id: D(20), mp.id: D(60)}
    assert itens[mp.id].codigo == "T-E3"


def test_roteiro_valida_centros_e_sequencias(db):
    pai = item(db, "T-R1", "acabado")
    c = svc.criar_centro(db, CentroIn(codigo="CT-T1", nome="Prensa"))
    with pytest.raises(RegraViolada):
        svc.criar_roteiro(db, pai.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=1, centro_trabalho_id=c.id), OperacaoIn(sequencia=1, centro_trabalho_id=c.id)]))
    with pytest.raises(RegraViolada):
        svc.criar_roteiro(db, pai.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=1, centro_trabalho_id=999999)]))
    r = svc.criar_roteiro(db, pai.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=20, centro_trabalho_id=c.id, ciclo_seg=D(30)),
                                                           OperacaoIn(sequencia=10, centro_trabalho_id=c.id, setup_min=D(15))]))
    assert [o.sequencia for o in r.operacoes] == [10, 20]
    svc.publicar_roteiro(db, r.id)
    assert svc.roteiro_vigente(db, pai.id).id == r.id
