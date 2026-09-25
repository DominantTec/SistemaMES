"""Análise de histórico de processo: episódios de operação e ciclo de trabalho ótimo — lógica PURA (pandas/numpy).

1. `segmentar(df)` corta a telemetria em EPISÓDIOS: períodos contínuos num mesmo regime (produzindo ou não, faixa de rotação)
   e resume cada um (duração, rotação, vazão, kg, pressão inicial/máxima/tendência, o que o encerrou).
2. `analisar_ciclos(episodios, ...)` aprende com os episódios como a pressão se comporta em função da rotação e responde:
   "vale operar contínuo na rotação segura ou em ciclos (opera X min, descansa Y min) numa rotação mais alta?"

Honestidade estatística: isto é CORRELAÇÃO observada no histórico — a resposta traz o modelo, o ajuste (R²), quantos episódios
sustentam e avisos. A recomendação deve ser validada no gêmeo digital / em experimento controlado antes de virar processo.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

RPM_NOMINAL_PCT = 100.0


@dataclass
class Episodio:
    inicio: pd.Timestamp
    fim: pd.Timestamp
    produzindo: bool
    rpm_medio: float                 # % da rotação nominal
    vazao_media: float               # kg/h
    kg: float
    pressao_inicial: float
    pressao_max: float
    pressao_fim: float
    tendencia_bar_min: float         # inclinação da pressão (bar/min) ao longo do episódio
    temp_media: Optional[float]
    causa_fim: str                   # 'parada_alarme' | 'aviso' | 'mudanca_regime' | 'em_andamento'
    amostras: int = 0

    @property
    def duracao_min(self) -> float:
        return (self.fim - self.inicio).total_seconds() / 60.0

    def para_dict(self) -> dict:
        d = asdict(self)
        d.update(inicio=self.inicio.isoformat(), fim=self.fim.isoformat(), duracao_min=round(self.duracao_min, 2))
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()}


def _inclinacao_por_min(t: pd.Series, y: pd.Series) -> float:
    if len(y) < 3:
        return 0.0
    x = (t - t.iloc[0]).dt.total_seconds().to_numpy() / 60.0
    if x[-1] <= 0:
        return 0.0
    return float(np.polyfit(x, y.to_numpy(dtype=float), 1)[0])


def segmentar(df: pd.DataFrame, *, tol_rpm: float = 4.0, min_duracao_s: float = 120.0) -> list[Episodio]:
    """`df` indexado por tempo, colunas: rpm_pct, pressao, vazao, etapa (3 = produzindo) e opcionais
    alarme_parada, alarme_aviso, temp_media. Episódios mais curtos que `min_duracao_s` (transitórios) são descartados."""
    if df.empty:
        return []
    d = df.sort_index().copy()
    for c, padrao in (("alarme_parada", 0), ("alarme_aviso", 0), ("temp_media", np.nan)):
        if c not in d:
            d[c] = padrao
    d["produzindo"] = d["etapa"] == 3
    faixa = np.where(d["produzindo"], np.round(d["rpm_pct"] / tol_rpm), -1)
    d["grupo"] = (pd.Series(faixa, index=d.index).diff().fillna(0) != 0).cumsum()

    eps: list[Episodio] = []
    grupos = list(d.groupby("grupo", sort=True))
    for k, (_, g) in enumerate(grupos):
        dur = (g.index[-1] - g.index[0]).total_seconds()
        if dur < min_duracao_s:
            continue
        ultimo = k == len(grupos) - 1
        if g["alarme_parada"].iloc[-3:].max() > 0:
            causa = "parada_alarme"
        elif g["alarme_aviso"].iloc[-3:].max() > 0:
            causa = "aviso"
        else:
            causa = "em_andamento" if ultimo else "mudanca_regime"
        t = g.index.to_series()
        horas = np.diff(t.astype("int64").to_numpy() / 1e9, prepend=np.nan)
        kg = float(np.nansum(g["vazao"].to_numpy() * np.nan_to_num(horas, nan=0.0)) / 3600.0)
        p = g["pressao"]
        eps.append(Episodio(
            inicio=g.index[0], fim=g.index[-1], produzindo=bool(g["produzindo"].iloc[0]),
            rpm_medio=float(g["rpm_pct"].mean()), vazao_media=float(g["vazao"].mean()), kg=kg,
            pressao_inicial=float(p.iloc[: max(3, len(p) // 20)].mean()), pressao_max=float(p.max()), pressao_fim=float(p.iloc[-3:].mean()),
            tendencia_bar_min=_inclinacao_por_min(t, p), temp_media=None if g["temp_media"].isna().all() else float(g["temp_media"].mean()),
            causa_fim=causa, amostras=len(g)))
    return eps


# ── ciclo de trabalho ótimo ──────────────────────────────────────────────────────

@dataclass
class ResultadoCiclo:
    suficiente: bool
    mensagem: str
    modelo: dict = field(default_factory=dict)
    continuo: Optional[dict] = None
    ciclo: Optional[dict] = None
    recomendacao: str = ""
    avisos: list[str] = field(default_factory=list)

    def para_dict(self) -> dict:
        return asdict(self)


def _reta(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    """y = a·x + b  →  (a, b, R²)."""
    a, b = np.polyfit(x, y, 1)
    pred = a * x + b
    ss_res, ss_tot = float(((y - pred) ** 2).sum()), float(((y - y.mean()) ** 2).sum())
    return float(a), float(b), (1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 1.0


def analisar_ciclos(episodios: list[Episodio], *, pressao_parada: float, frac_seguro: float = 0.90, descanso_min: Optional[float] = None,
                    max_operando_min: float = 240.0, min_niveis_rpm: int = 3, min_duracao_ep_min: float = 5.0) -> ResultadoCiclo:
    p_seguro = pressao_parada * frac_seguro
    prod = [e for e in episodios if e.produzindo and e.duracao_min >= min_duracao_ep_min]
    niveis = sorted({round(e.rpm_medio / 5.0) * 5.0 for e in prod})
    if len(prod) < min_niveis_rpm or len(niveis) < min_niveis_rpm:
        return ResultadoCiclo(False, f"Dados insuficientes: {len(prod)} episódio(s) produzindo em {len(niveis)} nível(is) de rotação "
                                     f"(preciso de ao menos {min_niveis_rpm} níveis distintos). Varie a rotação em experimento controlado "
                                     f"(no gêmeo digital ou em faixa segura) para o histórico ensinar algo.",
                              avisos=["Sem variação de rotação no histórico não há como separar o efeito da rotação do resto."])

    rpm = np.array([e.rpm_medio for e in prod])
    # Crescimento de pressão: só existe acima de certa rotação (função "joelho"). Ajusta a reta nos episódios COM crescimento;
    # os que ficaram estáveis apenas delimitam onde o crescimento começa.
    tend = np.array([e.tendencia_bar_min for e in prod])
    com = tend > 0.02
    if com.sum() >= 2 and np.ptp(rpm[com]) > 1e-6:
        a_s, b_s, r2_s = _reta(rpm[com], tend[com])
    elif com.sum() >= 1:
        r0 = float(rpm[~com].max()) if (~com).any() else float(rpm[com].min()) - 10.0
        a_s = float(tend[com].mean() / max(rpm[com].mean() - r0, 1.0))
        b_s, r2_s = -a_s * r0, 0.0
    else:
        a_s, b_s, r2_s = 0.0, 0.0, 1.0                     # nenhum episódio com crescimento: pressão estável em toda a faixa
    a_p, b_p, r2_p = _reta(rpm, np.array([e.pressao_inicial for e in prod]))                    # pressão de regime x rotação
    k_v = float(np.sum(rpm * np.array([e.vazao_media for e in prod])) / np.sum(rpm ** 2))       # vazão = k · rotação (reta pela origem)

    # descanso observado: tempo parado/lento entre dois episódios produzindo consecutivos
    ordenados = sorted(episodios, key=lambda e: e.inicio)
    descansos = []
    for i, e in enumerate(ordenados):
        if not e.produzindo and 0 < i < len(ordenados) - 1 and ordenados[i - 1].produzindo and ordenados[i + 1].produzindo:
            descansos.append(e.duracao_min)
    t_rest = float(descanso_min if descanso_min is not None else (np.median(descansos) if descansos else 5.0))
    avisos = []
    if descanso_min is None and not descansos:
        avisos.append("Nenhum descanso observado no histórico: assumi 5 min para recuperar a pressão — confirme na máquina.")
    if r2_s < 0.5:
        avisos.append(f"A relação rotação → crescimento de pressão explica pouco (R²={r2_s:.2f}): confiança baixa.")

    def creep(r):  # bar/min; nunca negativo
        return max(0.0, a_s * r + b_s)

    grade = np.arange(max(50.0, rpm.min() * 0.9), rpm.max() * 1.15, 1.0)
    melhor_cont = melhor_ciclo = None
    for r in grade:
        p_ss = a_p * r + b_p
        if p_ss >= p_seguro:
            continue
        vaz = k_v * r
        s = creep(r)
        if s < 1e-3:
            if melhor_cont is None or vaz > melhor_cont["vazao_media_kg_h"]:
                melhor_cont = {"rpm_pct": round(float(r), 1), "vazao_media_kg_h": round(float(vaz), 1), "pressao_regime_bar": round(float(p_ss), 1)}
            continue
        t_op = min((p_seguro - p_ss) / s, max_operando_min)
        if t_op < 1.0:
            continue
        media = vaz * t_op / (t_op + t_rest)
        if melhor_ciclo is None or media > melhor_ciclo["vazao_media_kg_h"]:
            melhor_ciclo = {"rpm_pct": round(float(r), 1), "minutos_operando": round(float(t_op), 1), "minutos_descanso": round(t_rest, 1),
                            "vazao_media_kg_h": round(float(media), 1), "vazao_pico_kg_h": round(float(vaz), 1),
                            "pressao_no_fim_bar": round(float(p_ss + s * t_op), 1)}
    modelo = {"crescimento_pressao": {"bar_min_por_pct_rpm": round(a_s, 4), "intercepto": round(b_s, 3), "r2": round(r2_s, 3)},
              "pressao_regime": {"bar_por_pct_rpm": round(a_p, 4), "intercepto": round(b_p, 2), "r2": round(r2_p, 3)},
              "vazao": {"kg_h_por_pct_rpm": round(k_v, 3)}, "descanso_min": round(t_rest, 1), "pressao_limite_seguro_bar": round(p_seguro, 1),
              "episodios": len(prod), "niveis_rpm": niveis}
    if melhor_cont is None and melhor_ciclo is None:
        return ResultadoCiclo(True, "Nenhuma rotação testada é segura com os dados atuais.", modelo, avisos=avisos,
                              recomendacao="Reduzir a rotação/temperatura e investigar a causa do limite de pressão antes de otimizar.")
    rec, ganho = "", None
    if melhor_ciclo and (melhor_cont is None or melhor_ciclo["vazao_media_kg_h"] > melhor_cont["vazao_media_kg_h"]):
        ganho = None if melhor_cont is None else (melhor_ciclo["vazao_media_kg_h"] / melhor_cont["vazao_media_kg_h"] - 1) * 100
        melhor_ciclo["ganho_pct_vs_continuo"] = None if ganho is None else round(ganho, 1)
        c = melhor_ciclo
        rec = (f"Operar a {c['rpm_pct']}% por ~{c['minutos_operando']:.0f} min e descansar ~{c['minutos_descanso']:.0f} min "
               f"(média {c['vazao_media_kg_h']:.0f} kg/h" + (f", {ganho:+.1f}% vs contínuo a {melhor_cont['rpm_pct']}%)" if melhor_cont else ")"))
    else:
        rec = f"Manter operação contínua a {melhor_cont['rpm_pct']}%: ciclos não superam o regime contínuo seguro."
        melhor_ciclo = None if not melhor_ciclo else melhor_ciclo
    return ResultadoCiclo(True, "ok", modelo, melhor_cont, melhor_ciclo, rec, avisos)
