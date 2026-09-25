from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from api.domains.pcp import agenda as ag

SEG = datetime(2026, 9, 21, 8, 0)             # segunda-feira, 08:00
C1 = ag.Centro(1, D(8), D(100), "Prensa")
C2 = ag.Centro(2, D(8), D(100), "Forno")


def op(seq, centro, setup=0, ciclo=0):
    return ag.OpPlan(seq, centro, D(str(setup)), D(str(ciclo)))


def test_duracao_com_setup_ciclo_e_eficiencia():
    o = op(1, 1, setup=30, ciclo=36)                              # 30 min + 100 un x 36 s = 0,5 h + 1 h
    assert ag.duracao_horas(o, D(100), D(100)) == D("1.5")
    assert ag.duracao_horas(o, D(100), D(50)) == D(3)             # eficiência 50% dobra
    with pytest.raises(ag.SemCapacidade):
        ag.duracao_horas(o, D(1), D(0))


def test_operacao_cabe_no_mesmo_dia():
    a = ag.Agenda([C1])
    (j,) = a.agendar(ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=72)]), SEG)          # 2 h
    assert (j.inicio, j.fim) == (SEG, SEG + timedelta(hours=2))


def test_operacao_longa_atravessa_dias_e_pula_fim_de_semana():
    a = ag.Agenda([C1])
    sexta = datetime(2026, 9, 25, 8, 0)
    (j,) = a.agendar(ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=360)]), sexta)       # 10 h: 8 h sexta + 2 h na segunda
    assert j.inicio == sexta
    assert j.fim == datetime(2026, 9, 28, 10, 0)


def test_operacoes_sequenciais_da_mesma_ordem():
    a = ag.Agenda([C1, C2])
    j1, j2 = a.agendar(ag.OrdemPlan(1, D(100), [op(2, 2, ciclo=36), op(1, 1, ciclo=72)]), SEG)   # ordena por sequência
    assert (j1.centro_id, j2.centro_id) == (1, 2)
    assert j2.inicio == j1.fim == SEG + timedelta(hours=2)


def test_ordens_competem_pelo_mesmo_centro():
    a = ag.Agenda([C1])
    r = ag.sequenciar([ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=72)]), ag.OrdemPlan(2, D(100), [op(1, 1, ciclo=72)])], a, SEG)
    fins = {j.ordem_id: j.fim for j in r.janelas}
    assert fins[1] == SEG + timedelta(hours=2) and fins[2] == SEG + timedelta(hours=4)


def test_regra_edd_prioriza_o_menor_prazo_e_detecta_atraso():
    a = ag.Agenda([C1])
    dia = SEG.date()
    urgente = ag.OrdemPlan(2, D(400), [op(1, 1, ciclo=72)], necessario_em=dia)        # 8 h → termina segunda 16:00, no prazo
    folgada = ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=72)], necessario_em=dia)        # prazo igual: desempata por id
    r = ag.sequenciar([folgada, urgente], a, SEG, "edd")
    assert [j.ordem_id for j in r.janelas] == [1, 2]
    assert r.atrasos and r.atrasos[0]["ordem_id"] == 2 and r.atrasos[0]["dias_atraso"] == 1

    a2 = ag.Agenda([C1])
    r2 = ag.sequenciar([ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=72)], necessario_em=dia + timedelta(days=5)),
                        ag.OrdemPlan(2, D(100), [op(1, 1, ciclo=72)], necessario_em=dia)], a2, SEG, "edd")
    assert [j.ordem_id for j in r2.janelas] == [2, 1] and not r2.atrasos


def test_regra_spt_faz_o_menor_tempo_primeiro():
    a = ag.Agenda([C1])
    longa = ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=360)])
    curta = ag.OrdemPlan(2, D(100), [op(1, 1, ciclo=36)])
    assert [j.ordem_id for j in ag.sequenciar([longa, curta], a, SEG, "spt").janelas] == [2, 1]
    with pytest.raises(ValueError):
        ag.sequenciar([longa], ag.Agenda([C1]), SEG, "xpto")


def test_carga_inicial_ocupa_o_centro():
    a = ag.Agenda([C1], carga_inicial={(1, SEG.date()): D(6)})                          # já há 6 h ocupadas na segunda
    (j,) = a.agendar(ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=108)]), SEG)               # 3 h: 2 h segunda + 1 h terça
    assert j.inicio == SEG + timedelta(hours=6) and j.fim == datetime(2026, 9, 22, 9, 0)


def test_centro_inexistente_e_erro_claro():
    with pytest.raises(ag.SemCapacidade):
        ag.Agenda([C1]).agendar(ag.OrdemPlan(1, D(1), [op(1, 99, ciclo=10)]), SEG)


def test_mapa_de_carga():
    a = ag.Agenda([C1])
    a.agendar(ag.OrdemPlan(1, D(100), [op(1, 1, ciclo=180)]), SEG)                        # 5 h
    (linha,) = ag.carga_por_centro(a, SEG.date(), SEG.date() + timedelta(days=6))
    assert (linha["horas"], linha["capacidade"], linha["utilizacao_pct"]) == (D(5), D(8), D(5) / D(8) * 100)
