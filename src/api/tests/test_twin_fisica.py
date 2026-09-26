"""Testes do modelo físico do gêmeo digital da Bausano (Python puro, sem banco).

Carrega o módulo pelo caminho — o mesmo que o mock do CLP faz — para não depender do pacote
`api` (que puxa SQLAlchemy/pyodbc). Rodar:  pytest src/api/tests/test_twin_fisica.py
"""
import importlib.util
import sys
from pathlib import Path

import pytest

_CAMINHO = Path(__file__).resolve().parents[1] / "services" / "twin" / "fisica_bausano.py"
_spec = importlib.util.spec_from_file_location("fisica_bausano", _CAMINHO)
fb = importlib.util.module_from_spec(_spec)
sys.modules["fisica_bausano"] = fb
_spec.loader.exec_module(fb)

P = fb.DEFAULT
SP = [140.0] + [round(155.0 + i * 3.2, 1) for i in range(17)]   # setpoints do mock


def test_corrente_e_inversa_sao_consistentes():
    for rpm in (10.0, 30.0, 45.0, 55.0):
        assert fb.rpm_de_corrente(fb.corrente(rpm, P), P) == pytest.approx(rpm, rel=1e-6)
    assert fb.corrente(0.0, P) == 0.0
    assert fb.rpm_de_corrente(0.0, P) == 0.0


def test_regime_nominal_bate_com_o_mock():
    r = fb.regime(P, SP)
    assert r["vazao"] == pytest.approx(468.0, abs=0.1)         # 2,6 kg/h/RPM · 4 · 45
    assert r["pressao"] == pytest.approx(170.0, abs=0.1)
    assert r["forca"] == pytest.approx(480.0, abs=0.1)
    assert r["corrente_max"] == pytest.approx(126.0, abs=0.1)  # 18 + 2,4·45
    assert r["kw"] == pytest.approx(316.0, abs=1.0)            # motores + resistências


def test_vazao_proporcional_a_rotacao_e_pressao_sobe():
    base = fb.regime(P, SP)
    mais = fb.regime(P, SP, rpm_pct=110.0)
    assert mais["vazao"] == pytest.approx(base["vazao"] * 1.10, rel=1e-3)
    assert mais["pressao"] > base["pressao"]
    assert mais["corrente_max"] > base["corrente_max"]


def test_temperatura_maior_reduz_pressao():
    frio = fb.regime(P, SP, rpm_pct=110.0, offset_c=0.0)
    quente = fb.regime(P, SP, rpm_pct=110.0, offset_c=10.0)
    assert quente["pressao"] < frio["pressao"]
    assert quente["pressao"] == pytest.approx(frio["pressao"] * (1 - P.beta_visc * 10.0), rel=1e-3)
    assert quente["kw"] > frio["kw"]   # resistências gastam mais


def test_menos_motores_reduz_vazao_proporcionalmente():
    tres = fb.regime(P, SP, n_ativos=3)
    assert tres["vazao"] == pytest.approx(468.0 * 3 / 4, rel=1e-3)
    assert tres["motores"][3]["a"] == 0.0


def test_risco_classifica_pressao_e_temperatura():
    assert fb.avaliar_risco(P, fb.regime(P, SP), 0.0)["nivel"] == "baixo"
    perto = fb.regime(P, SP, rpm_pct=112.0)
    assert fb.avaliar_risco(P, perto, 0.0)["nivel"] == "medio"
    trava = fb.regime(P, SP, rpm_pct=125.0)
    assert fb.avaliar_risco(P, trava, 0.0)["nivel"] == "alto"
    assert fb.avaliar_risco(P, fb.regime(P, SP), 20.0)["nivel"] == "medio"   # degradação térmica


def test_otimizador_respeita_restricoes_e_melhora_a_vazao():
    o = fb.otimizar(P, SP)
    reg = o["otimo"]["regime"]
    assert reg["vazao"] > o["base"]["vazao"]
    assert reg["pressao"] <= P.frac_pressao_seguro * P.pressao_parada
    assert reg["corrente_max"] <= P.i_nom
    assert o["otimo"]["offset_c"] <= P.delta_offset_max
    # nenhum candidato ligeiramente mais agressivo pode ser válido
    mais = fb.regime(P, SP, rpm_pct=o["otimo"]["rpm_pct"] + 2.0, offset_c=o["otimo"]["offset_c"])
    assert (mais["pressao"] > P.frac_pressao_seguro * P.pressao_parada or mais["corrente_max"] > P.i_nom
            or mais["vazao"] <= reg["vazao"] + 1e-9 or o["otimo"]["rpm_pct"] + 2.0 > 130.0)


def test_partida_a_frio_entra_em_producao_sem_travar():
    frio = {"pv": [25.0] * 18, "rpm": [0.0] * 4, "etapa": 0}
    s = fb.simular(P, SP, frio, horizonte_s=300, partida=True)
    etapas = [f["etapa"] for f in s["frames"]]
    assert etapas[0] == 1 and etapas[-1] == 3
    assert s["t_parada_s"] is None
    ts = [f["t"] for f in s["frames"]]
    assert ts == sorted(ts) and ts[0] == 0 and ts[-1] == 300
    ultimo = s["frames"][-1]
    assert ultimo["vazao"] == pytest.approx(468.0, rel=0.01)


def test_maquina_parada_sem_partida_so_esfria():
    quente = {"pv": [150.0] * 18, "rpm": [0.0] * 4, "etapa": 0}
    s = fb.simular(P, SP, quente, horizonte_s=600, partida=False)
    assert s["frames"][-1]["tMedia"] < 100.0
    assert all(f["etapa"] == 0 for f in s["frames"])


def test_rotacao_excessiva_dispara_parada_no_cenario():
    prod = {"pv": [sp + 5 for sp in SP], "rpm": [45.0] * 4, "etapa": 3}
    s = fb.simular(P, SP, prod, rpm_pct=125.0, horizonte_s=120)
    assert s["t_parada_s"] is not None
    assert s["frames"][-1]["etapa"] == 4 and s["frames"][-1]["parada"] is True
    assert s["frames"][-1]["vazao"] < 1.0        # motores desligam após a parada
    assert any(e["tipo"] == "parada" for e in s["eventos"])


def _em_producao():
    return {"pv": [sp + P.calor_visc for sp in SP], "rpm": [P.rpm_nom] * P.n_motores, "etapa": 3, "parada": False}


def test_rotacao_e_temperatura_juntas_nao_param_se_o_regime_e_seguro():
    """125 % de rotação com +20 °C dá ~196 bar em regime (limite 205): não pode travar no instante zero."""
    reg = fb.regime(P, SP, rpm_pct=125, offset_c=20)
    assert reg["pressao"] < P.pressao_parada
    sim = fb.simular(P, SP, _em_producao(), rpm_pct=125, offset_c=20, horizonte_s=600)
    assert sim["t_parada_s"] is None


def test_parada_so_depois_do_atraso_do_presostato():
    sim = fb.simular(P, SP, _em_producao(), rpm_pct=150, offset_c=0, horizonte_s=600)
    assert sim["t_parada_s"] is not None and sim["t_parada_s"] >= P.atraso_parada_s
    assert "bar" in sim["eventos"][-1]["msg"]


def test_rotacao_sobe_em_rampa_e_nao_em_degrau():
    sim = fb.simular(P, SP, _em_producao(), rpm_pct=110, offset_c=0, horizonte_s=60)
    rpm_no_inicio = sim["frames"][1]["motores"][0]["rpm"]       # ~2 s depois do pedido
    assert P.rpm_nom < rpm_no_inicio < P.rpm_nom * 1.10


def test_frame_tem_o_formato_que_o_frontend_consome():
    r = fb.regime(P, SP)
    for chave in ("etapa", "produzindo", "aviso", "parada", "nMotores", "nZonas", "pressao", "forca", "ton",
                  "tempo", "motores", "zonas", "tMedia", "vazao", "kw"):
        assert chave in r
    assert len(r["motores"]) == 4 and len(r["zonas"]) == 18
    assert set(r["motores"][0]) == {"a", "rpm"} and set(r["zonas"][0]) == {"pv", "sp"}
