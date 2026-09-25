import itertools
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.ativos import service as at
from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import BomIn, BomLinhaIn, CentroIn, ItemIn, OperacaoIn, RoteiroIn
from api.domains.estoque import service as est
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada
from api.domains.pcp import service as ops
from api.domains.pessoas import service as pe

HOJE = date(2026, 9, 24)
_SEQ = itertools.count(1)


@pytest.fixture()
def centro(db):
    return cad.criar_centro(db, CentroIn(codigo="AT-CT", nome="Prensa AT", eficiencia_pct=D(100)))


def produzir_horas(db, centro, horas):
    """Apontamentos que somam `horas` de uso teórico no centro (ciclo 36 s → 100 peças = 1 h)."""
    fg = cad.criar_item(db, ItemIn(codigo=f"AT-FG-{centro.id}-{next(_SEQ)}", descricao="x", tipo="acabado"))
    cad.publicar_roteiro(db, cad.criar_roteiro(db, fg.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=centro.id, ciclo_seg=D(36))])).id)
    o = ops.criar(db, item_id=fg.id, quantidade=D(int(horas * 100)))
    ops.liberar(db, o.id)
    ops.apontar(db, o.id, 10, boa=D(int(horas * 100)))


def test_preventiva_por_calendario(db, centro):
    p = at.criar_plano(db, centro_id=centro.id, nome="Lubrificação", periodicidade_dias=30, ultima_execucao=HOJE - timedelta(days=20))
    (s,) = [x for x in at.situacao(db, HOJE) if x.plano.id == p.id]
    assert s.status == "ok" and round(s.percentual) == 67
    p.ultima_execucao = HOJE - timedelta(days=27)
    assert [x.status for x in at.situacao(db, HOJE) if x.plano.id == p.id] == ["proxima"]
    p.ultima_execucao = HOJE - timedelta(days=31)
    assert [x.status for x in at.situacao(db, HOJE) if x.plano.id == p.id] == ["vencida"]


def test_preventiva_por_horas_de_uso_e_reset_na_execucao(db, centro):
    p = at.criar_plano(db, centro_id=centro.id, nome="Troca de rolamentos", periodicidade_horas=D(100), ultima_execucao=date.today() - timedelta(days=1))
    produzir_horas(db, centro, 90)
    (s,) = [x for x in at.situacao(db) if x.plano.id == p.id]
    assert s.status == "proxima" and round(s.horas_desde) == 90
    produzir_horas(db, centro, 15)
    assert [x.status for x in at.situacao(db) if x.plano.id == p.id] == ["vencida"]
    at.registrar_execucao(db, p.id, data=date.today() + timedelta(days=1), executor="zé")     # depois dos apontamentos: zera a contagem
    assert [x.status for x in at.situacao(db) if x.plano.id == p.id] == ["ok"]
    with pytest.raises(RegraViolada, match="anterior"):
        at.registrar_execucao(db, p.id, data=date.today() - timedelta(days=30))


def test_preventiva_valida_entrada(db, centro):
    with pytest.raises(RegraViolada, match="periodicidade"):
        at.criar_plano(db, centro_id=centro.id, nome="x")
    with pytest.raises(NaoEncontrado):
        at.criar_plano(db, centro_id=999999, nome="x", periodicidade_dias=10)
    p = at.criar_plano(db, centro_id=centro.id, nome="sem base", periodicidade_dias=30)
    assert [x.status for x in at.situacao(db) if x.plano.id == p.id] == ["sem_base"]


def test_confiabilidade_mttr_mtbf_das_os_do_chao_de_fabrica(db):
    db.execute(text("INSERT INTO tb_linha_producao (tx_name) VALUES ('L-AT')"))
    linha = db.execute(text("SELECT id_linha_producao FROM tb_linha_producao WHERE tx_name='L-AT'")).scalar()
    ihm = db.execute(text("INSERT INTO tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name) VALUES ('10.9.9.9','502',:l,'IHM-AT') RETURNING id_ihm"), {"l": linha}).scalar()
    assert at.confiabilidade(db, ihm)["leitura"] == "sem chamados na janela"
    for dias_atras, reparo in ((30, 60), (20, 30), (10, 90)):
        db.execute(text("INSERT INTO tb_ordem_servico (id_ihm, tx_status, dt_abertura, nu_tempo_reparo_min) VALUES (:i, 'concluida', LOCALTIMESTAMP - make_interval(days => :d), :r)"),
                   {"i": ihm, "d": dias_atras, "r": reparo})
    r = at.confiabilidade(db, ihm, dias=90)
    assert r["chamados"] == 3 and r["mttr_min"] == 60.0 and r["mtbf_dias"] == 10.0 and r["chamados_por_30_dias"] == 1.0


# ── pessoas ───────────────────────────────────────────────────────────────────
@pytest.fixture()
def equipe(db, centro):
    solda, seg = pe.criar_habilidade(db, "Operar prensa"), pe.criar_habilidade(db, "NR-12")
    ana, beto = pe.criar_colaborador(db, "Ana", "M-100"), pe.criar_colaborador(db, "Beto", "M-101")
    pe.exigir(db, centro.id, solda.id, 3)
    pe.exigir(db, centro.id, seg.id, 2)
    pe.atribuir(db, ana.id, solda.id, 3)
    pe.atribuir(db, ana.id, seg.id, 2, HOJE + timedelta(days=30))
    pe.atribuir(db, beto.id, solda.id, 2)                          # nível insuficiente
    return dict(ana=ana, beto=beto, solda=solda, seg=seg, centro=centro)


def test_escala_exige_habilidade_nivel_e_certificacao_valida(db, equipe):
    with pytest.raises(RegraViolada, match="não está qualificado") as e:
        pe.escalar(db, equipe["beto"].id, equipe["centro"].id, HOJE)
    assert any("nível 2 < mínimo 3" in f for f in e.value.detalhes["faltas"]) and any("NR-12: não possui" in f for f in e.value.detalhes["faltas"])
    pe.escalar(db, equipe["ana"].id, equipe["centro"].id, HOJE)
    with pytest.raises(Conflito, match="já está escalado"):
        pe.escalar(db, equipe["ana"].id, equipe["centro"].id, HOJE)
    with pytest.raises(RegraViolada) as venc:
        pe.escalar(db, equipe["ana"].id, equipe["centro"].id, HOJE + timedelta(days=45))       # certificação vence antes
    assert any("vencida" in f for f in venc.value.detalhes["faltas"])


def test_cobertura_e_matriz_e_vencimentos(db, equipe):
    assert pe.cobertura(db, HOJE)[0]["status"] == "sem_cobertura"
    pe.escalar(db, equipe["ana"].id, equipe["centro"].id, HOJE)
    c = pe.cobertura(db, HOJE)[0]
    assert c["status"] == "ok" and c["qualificados"] == ["Ana"] and "Operar prensa ≥ 3" in c["exige"]
    m = pe.matriz(db)
    ana = next(x for x in m["colaboradores"] if x["nome"] == "Ana")
    assert ana["habilidades"][str(equipe["solda"].id)]["nivel"] == 3 and next(x for x in m["colaboradores"] if x["nome"] == "Beto")["habilidades"][str(equipe["seg"].id)] is None
    v = pe.certificacoes_a_vencer(db, dias=60, hoje=HOJE)
    assert [(x["colaborador"], x["habilidade"], x["dias"]) for x in v] == [("Ana", "NR-12", 30)]


def test_cadastros_de_pessoas_validam(db):
    pe.criar_colaborador(db, "Carla", "M-900")
    with pytest.raises(Conflito):
        pe.criar_colaborador(db, "Outra Carla", "M-900")
    with pytest.raises(RegraViolada):
        pe.atribuir(db, 1, 1, 9)
