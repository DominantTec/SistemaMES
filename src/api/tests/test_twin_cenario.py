"""Cenários do twin da Bausano: novos parâmetros (ferramenta, alimentação, viscosidade), produção no
horizonte e comparação com o ajuste que a máquina está rodando AGORA. Sem banco: o snapshot é simulado."""
import pytest

from api.services.twin import fisica_bausano as fb
from api.services.twin import telemetria as tw

P = fb.DEFAULT
SP0 = [140.0] + [round(155.0 + i * 3.2, 1) for i in range(17)]


def _snap(rpm_pct=100.0, offset=0.0, fer=0.0, alim=100.0):
    sps = fb.perfil_sp(P, SP0, offset, fer)
    rpm = P.rpm_nom * rpm_pct / 100.0
    return {
        "atual": {"etapa": 3, "parada": False, "aviso": False, "num_motores": 4, "num_zonas": 18, "tempo_s": 600.0,
                  "rpms": [rpm] * 4, "rpm_pct": rpm_pct, "offset_c": offset, "offset_fer_c": fer,
                  "alimentacao_pct": alim},
        "motores": [fb.corrente(rpm, P)] * 4,
        "zonas": [{"n": i + 1, "pv": sp + P.calor_visc, "sp": sp} for i, sp in enumerate(sps)],
    }


@pytest.fixture()
def snap_nominal(monkeypatch):
    s = _snap()
    monkeypatch.setattr(tw, "_snapshot_ou_erro", lambda mid: s)
    return s


def test_alimentacao_menor_reduz_vazao_e_pressao_na_mesma_proporcao():
    base = fb.regime(P, SP0)
    reg = fb.regime(P, SP0, alim_pct=80)
    assert reg["vazao"] == pytest.approx(base["vazao"] * 0.8, rel=1e-3)
    assert reg["pressao"] == pytest.approx(base["pressao"] * 0.8, rel=1e-3)
    assert reg["motores"][0]["rpm"] == base["motores"][0]["rpm"]      # a rosca gira igual, só não enche


def test_alimentacao_permite_rotacao_alta_sem_estourar_a_pressao():
    assert fb.regime(P, SP0, rpm_pct=140)["pressao"] > P.pressao_parada
    assert fb.regime(P, SP0, rpm_pct=140, alim_pct=80)["pressao"] < P.pressao_parada


def test_ajuste_da_ferramenta_so_mexe_nas_zonas_11_em_diante():
    sps = fb.perfil_sp(P, SP0, offset_c=5, offset_fer_c=10)
    assert sps[0] == SP0[0] + 5 and sps[9] == SP0[9] + 5
    assert sps[10] == SP0[10] + 15 and sps[17] == SP0[17] + 15
    assert fb.offset_medio(P, 5, 10) == pytest.approx(5 + 10 * 8 / 18)


def test_material_mais_viscoso_sobe_a_pressao():
    assert fb.regime(P, SP0, visc_pct=110)["pressao"] == pytest.approx(fb.regime(P, SP0)["pressao"] * 1.10, rel=1e-3)


def test_simulacao_integra_a_producao_em_kg():
    est0 = {"pv": [sp + P.calor_visc for sp in SP0], "rpm": [P.rpm_nom] * 4, "etapa": 3, "parada": False}
    sim = fb.simular(P, SP0, est0, horizonte_s=3600)
    assert sim["producao_kg"] == pytest.approx(fb.regime(P, SP0)["vazao"] * 1.0, rel=0.02)   # ~468 kg em 1 h
    assert sim["frames"][-1]["kg"] == pytest.approx(sim["producao_kg"], abs=0.1)


def test_cenario_igual_ao_atual_da_delta_zero(snap_nominal):
    r = tw.simular_cenario(1, horizonte_min=30)
    assert r["resumo"]["delta"]["vazao_pct"] == 0
    assert r["resumo"]["producao"]["delta_pct"] == pytest.approx(0.0, abs=0.5)
    assert r["atual"] == {"rpm_pct": 100.0, "offset_c": 0.0, "offset_fer_c": 0.0, "alim_pct": 100.0}


def test_base_da_comparacao_e_o_que_a_maquina_roda_agora(monkeypatch):
    """Máquina já a 115 %: simular 115 % é "igual ao atual", não +15 % sobre o nominal."""
    s = _snap(rpm_pct=115)
    monkeypatch.setattr(tw, "_snapshot_ou_erro", lambda mid: s)
    r = tw.simular_cenario(1, rpm_pct=115, horizonte_min=10)
    assert r["resumo"]["delta"]["vazao_pct"] == 0
    r2 = tw.simular_cenario(1, rpm_pct=100, horizonte_min=10)
    assert r2["resumo"]["delta"]["vazao_pct"] == pytest.approx(-13.0, abs=0.2)


def test_sp_base_desconta_ajuste_geral_e_da_ferramenta():
    s = _snap(offset=5, fer=10)
    assert tw._sp_base(s) == pytest.approx(SP0)


def test_parametros_novos_chegam_na_simulacao(snap_nominal):
    r = tw.simular_cenario(1, alimentacao_pct=80, offset_ferramenta_c=10, viscosidade_pct=105, horizonte_min=10)
    assert r["cenario"]["alim_pct"] == 80 and r["cenario"]["offset_fer_c"] == 10 and r["cenario"]["visc_pct"] == 105
    assert r["resumo"]["delta"]["vazao_pct"] == pytest.approx(-20.0, abs=0.5)
    assert r["resumo"]["producao"]["kg"] < r["resumo"]["producao"]["kg_base"]
