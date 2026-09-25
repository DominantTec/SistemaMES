import numpy as np
import pandas as pd

from api.domains.ia import episodios as ep

T0 = pd.Timestamp("2026-09-24 08:00:00")


def serie(blocos, passo_s=5):
    """blocos: [(minutos, rpm_pct, produzindo, creep_bar_min, pressao_base, alarme_parada)] → DataFrame de telemetria sintética."""
    linhas, t, ps = [], T0, 0.0
    for minutos, rpm, prod, creep, base, alarme in blocos:
        n = int(minutos * 60 / passo_s)
        for i in range(n):
            tempo = i * passo_s / 60.0
            p = (base + creep * tempo) if prod else 5.0
            linhas.append({"t": t, "rpm_pct": rpm if prod else 0.0, "pressao": p, "vazao": 4.68 * rpm if prod else 0.0,
                           "etapa": 3 if prod else 1, "alarme_parada": int(alarme and i >= n - 3), "alarme_aviso": 0, "temp_media": 190.0})
            t += pd.Timedelta(seconds=passo_s)
    return pd.DataFrame(linhas).set_index("t")


def test_segmenta_por_regime_e_resume_cada_episodio():
    df = serie([(20, 100, True, 0.0, 150, False), (10, 0, False, 0, 0, False), (20, 110, True, 0.3, 160, False)])
    eps = ep.segmentar(df)
    assert [e.produzindo for e in eps] == [True, False, True]
    a, _, c = eps
    assert abs(a.rpm_medio - 100) < 1 and abs(a.duracao_min - 20) < 0.2
    assert abs(a.tendencia_bar_min) < 0.01 and abs(c.tendencia_bar_min - 0.3) < 0.02
    assert abs(c.pressao_inicial - 160) < 2 and c.pressao_max > 160 + 0.3 * 19
    assert a.causa_fim == "mudanca_regime" and c.causa_fim == "em_andamento"
    assert abs(a.kg - 4.68 * 100 * 20 / 60) < 3                        # ∫ vazão dt


def test_alarme_de_parada_marca_a_causa_do_fim():
    eps = ep.segmentar(serie([(15, 100, True, 0.5, 150, True), (10, 0, False, 0, 0, False)]))
    assert eps[0].causa_fim == "parada_alarme"


def test_transitorios_curtos_sao_descartados():
    df = serie([(20, 100, True, 0.0, 150, False), (1, 130, True, 0, 150, False), (20, 100, True, 0.0, 150, False)])
    assert len(ep.segmentar(df)) == 1 or all(e.duracao_min >= 2 for e in ep.segmentar(df))
    assert ep.segmentar(pd.DataFrame()) == []


def historico_com_creep(k=0.01, descanso=3):
    """Pressão de regime = 1,5·rpm; crescimento = k·(rpm−100) bar/min acima de 100%; `descanso` min parado entre os episódios."""
    blocos = []
    for rpm in (90, 100, 110, 120, 105):
        blocos += [(25, rpm, True, max(0.0, k * (rpm - 100)), 1.5 * rpm, False), (descanso, 0, False, 0, 0, False)]
    return ep.segmentar(serie(blocos))


def test_ciclo_otimo_aprende_o_modelo_e_recomenda_ciclar_acima_do_continuo():
    r = ep.analisar_ciclos(historico_com_creep(), pressao_parada=205.0)
    assert r.suficiente
    m = r.modelo["crescimento_pressao"]
    assert abs(m["bar_min_por_pct_rpm"] - 0.01) < 0.004 and m["r2"] > 0.8
    assert abs(r.modelo["descanso_min"] - 3.0) < 0.5
    assert r.continuo is not None and r.continuo["rpm_pct"] <= 101            # sem creep só até ~100%
    assert r.ciclo is not None and r.ciclo["rpm_pct"] > r.continuo["rpm_pct"]
    assert r.ciclo["vazao_media_kg_h"] > r.continuo["vazao_media_kg_h"] and r.ciclo["ganho_pct_vs_continuo"] > 5
    assert r.ciclo["pressao_no_fim_bar"] <= 205.0 * 0.9 + 1                       # nunca passa da pressão segura
    assert "descansar" in r.recomendacao and "vs contínuo" in r.recomendacao


def test_com_crescimento_forte_de_pressao_ciclar_nao_compensa():
    r = ep.analisar_ciclos(historico_com_creep(k=0.12, descanso=6), pressao_parada=205.0)
    assert r.suficiente and "contínua" in r.recomendacao                          # o otimizador não força ciclo que rende menos
    assert r.ciclo is None or r.ciclo["vazao_media_kg_h"] <= r.continuo["vazao_media_kg_h"]


def test_dados_insuficientes_sao_declarados_sem_inventar_recomendacao():
    df = serie([(20, 100, True, 0.0, 150, False), (6, 0, False, 0, 0, False), (20, 100, True, 0.0, 150, False)])
    r = ep.analisar_ciclos(ep.segmentar(df), pressao_parada=205.0)
    assert not r.suficiente and "insuficientes" in r.mensagem and r.ciclo is None


def test_sem_creep_a_recomendacao_e_manter_continuo():
    blocos = []
    for rpm in (90, 100, 110, 115):
        blocos += [(25, rpm, True, 0.0, 1.5 * rpm, False), (6, 0, False, 0, 0, False)]
    r = ep.analisar_ciclos(ep.segmentar(serie(blocos)), pressao_parada=205.0)
    assert r.suficiente and r.ciclo is None and "contínua" in r.recomendacao
    assert r.continuo["rpm_pct"] <= 123                                             # limite: 1,5·r ≤ 184,5 → 123%


def test_descanso_informado_pelo_usuario_prevalece():
    r = ep.analisar_ciclos(historico_com_creep(), pressao_parada=205.0, descanso_min=1.0)
    assert r.modelo["descanso_min"] == 1.0
    r6 = ep.analisar_ciclos(historico_com_creep(), pressao_parada=205.0, descanso_min=20.0)
    assert r.ciclo["vazao_media_kg_h"] > r6.ciclo["vazao_media_kg_h"]              # descanso mais curto rende mais
