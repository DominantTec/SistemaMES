"""Camada de dados do gêmeo digital da Bausano: estado ao vivo, cenários, previsão, saúde,
otimização e calibração — tudo sobre o modelo de `fisica_bausano` e o histórico de telemetria.

Fica separado do router para poder ser testado sem HTTP e reaproveitado (por ex. por jobs).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from api.services.db import run_query, run_query_telemetria
from api.services.queries._core import get_bausano_snapshot
from api.services.twin import comandos, fisica_bausano as fb

# Parâmetros calibrados por máquina (em memória): {machine_id: {"overrides": {...}, "r2":..., "n":..., "em": iso}}
_CALIBRACAO: Dict[int, Dict[str, Any]] = {}


# ── estado ao vivo ───────────────────────────────────────────────────────────────

def _ihm(machine_id: int) -> Optional[Dict[str, str]]:
    df = run_query("""
        SELECT i.tx_name, COALESCE(i.tx_tipo_maquina, '') AS tipo_maquina, i.tx_ip_address
        FROM dbo.tb_ihm i WHERE i.id_ihm = :id
    """, {"id": machine_id})
    if df.empty:
        return None
    return {"nome": str(df.iloc[0]["tx_name"]), "tipo_maquina": str(df.iloc[0]["tipo_maquina"]),
            "demo": comandos.demo_permitida_para_ip(str(df.iloc[0]["tx_ip_address"]))}


def estado(machine_id: int, ihm: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Payload leve do twin — mesma forma que o frontend já entende (`data.bausano`).

    Substitui o /detail (≈10 s de consulta) por só o necessário (≈0,15 s com o cache do banco).
    """
    ihm = ihm or _ihm(machine_id)
    if ihm is None:
        return {"erro": f"Máquina {machine_id} não encontrada"}
    snap = get_bausano_snapshot(machine_id, com_alarmes=False) if "bausano" in ihm["tipo_maquina"].lower() else None
    return {"nome": ihm["nome"], "tipo_maquina": ihm["tipo_maquina"], "bausano": snap,
            "demo": ihm["demo"],                                          # máquina virtual: ações de demonstração liberadas
            "pode_aplicar": bool(snap and "rpm_pct" in snap["atual"])}    # CLP publica o eco do ajuste


# ── parâmetros / estado inicial a partir do snapshot ─────────────────────────────

def params_para(machine_id: int, snap: Dict[str, Any]) -> fb.Params:
    a = snap["atual"]
    p = replace(fb.DEFAULT, n_motores=int(a.get("num_motores") or 4), n_zonas=int(a.get("num_zonas") or 18))
    cal = _CALIBRACAO.get(machine_id)
    if cal:
        p = replace(p, **cal["overrides"])
    return p


def _estado0(snap: Dict[str, Any], p: fb.Params) -> Dict[str, Any]:
    a = snap["atual"]
    rpms = a.get("rpms")
    if not rpms:
        rpms = [fb.rpm_de_corrente(c, p) for c in snap["motores"]]
    return {
        "pv": [z["pv"] for z in snap["zonas"]],
        "rpm": list(rpms) + [0.0] * (p.n_motores - len(rpms)),
        "etapa": a["etapa"], "parada": a["parada"], "tempo": a.get("tempo_s", 0.0),
    }


def _config_atual(snap: Dict[str, Any]) -> Dict[str, float]:
    """Ajustes que a máquina está rodando AGORA (ecos publicados pelo CLP)."""
    a = snap["atual"]
    return {
        "rpm_pct": float(a.get("rpm_pct") or 100.0),
        "offset_c": float(a.get("offset_c") or 0.0),
        "offset_fer_c": float(a.get("offset_fer_c") or 0.0),
        "alim_pct": float(a.get("alimentacao_pct") or 100.0),
    }


def _sp_base(snap: Dict[str, Any]) -> List[float]:
    """Setpoints "de projeto": o que o CLP publica menos os ajustes já aplicados (geral e da ferramenta)."""
    c = _config_atual(snap)
    n_cil = fb.DEFAULT.n_zonas_cilindro
    return [z["sp"] - c["offset_c"] - (c["offset_fer_c"] if i >= n_cil else 0.0) for i, z in enumerate(snap["zonas"])]


def _snapshot_ou_erro(machine_id: int) -> Dict[str, Any]:
    snap = get_bausano_snapshot(machine_id, com_alarmes=False)
    if not snap:
        raise LookupError("Sem telemetria desta máquina.")
    return snap


# ── cenário (what-if) ─────────────────────────────────────────────────────────────

def _resumo(p: fb.Params, sp_base: List[float], cen: Dict[str, Any], sim: Dict[str, Any],
            atual: Dict[str, float]) -> Dict[str, Any]:
    reg = fb.regime(p, sp_base, rpm_pct=cen["rpm_pct"], offset_c=cen["offset_c"], n_ativos=cen["n_ativos"],
                    offset_fer_c=cen["offset_fer_c"], alim_pct=cen["alim_pct"], visc_pct=cen["visc_pct"])
    # a comparação é sempre com o que a máquina roda AGORA (não com o nominal): depois de aplicar um
    # ajuste, "= atual" significa "igual ao que está rodando"
    base = fb.regime(p, sp_base, rpm_pct=atual["rpm_pct"], offset_c=atual["offset_c"],
                     offset_fer_c=atual["offset_fer_c"], alim_pct=atual["alim_pct"])
    risco = fb.avaliar_risco(p, reg, max(cen["offset_c"], cen["offset_c"] + cen["offset_fer_c"]))
    if sim["t_parada_s"] is not None:
        risco = {"nivel": "alto", "motivos": ["a máquina é travada pelo alarme de parada durante o cenário"] + risco["motivos"]}
    pct = lambda a, b: round((a / b - 1.0) * 100.0, 1) if b else 0.0
    return {
        "regime": reg,
        "base": base,
        "delta": {
            "vazao_pct": pct(reg["vazao"], base["vazao"]),
            "kw_pct": pct(reg["kw"], base["kw"]),
            "pressao_pct": pct(reg["pressao"], base["pressao"]),
        },
        "kwh_por_ton": round(reg["kw"] / (reg["vazao"] / 1000.0), 1) if reg["vazao"] else None,
        "kwh_por_ton_base": round(base["kw"] / (base["vazao"] / 1000.0), 1) if base["vazao"] else None,
        "margem_pressao_pct": round((1 - reg["pressao"] / p.pressao_parada) * 100.0, 1),
        "margem_corrente_pct": round((1 - reg["corrente_max"] / p.i_nom) * 100.0, 1) if reg["corrente_max"] else None,
        "risco": risco,
        "t_parada_s": sim["t_parada_s"],
        "producao": {
            "kg": sim["producao_kg"],
            "kg_base": round(base["vazao"] * sim["horizonte_s"] / 3600.0, 1),
            "delta_pct": pct(sim["producao_kg"], base["vazao"] * sim["horizonte_s"] / 3600.0),
            "horizonte_min": round(sim["horizonte_s"] / 60.0, 1),
        },
    }


def simular_cenario(machine_id: int, *, rpm_pct: float = 100.0, offset_c: float = 0.0,
                    motores_ativos: Optional[int] = None, horizonte_min: float = 30.0,
                    partida: bool = False, offset_ferramenta_c: float = 0.0,
                    alimentacao_pct: float = 100.0, viscosidade_pct: float = 100.0) -> Dict[str, Any]:
    snap = _snapshot_ou_erro(machine_id)
    p = params_para(machine_id, snap)
    sp = _sp_base(snap)
    n = p.n_motores if motores_ativos is None else max(0, min(int(motores_ativos), p.n_motores))
    horizonte_min = max(1.0, min(float(horizonte_min), 240.0))
    sim = fb.simular(p, sp, _estado0(snap, p), rpm_pct=rpm_pct, offset_c=offset_c, n_ativos=n,
                     horizonte_s=horizonte_min * 60.0, partida=partida, offset_fer_c=offset_ferramenta_c,
                     alim_pct=alimentacao_pct, visc_pct=viscosidade_pct)
    cen = {"rpm_pct": rpm_pct, "offset_c": offset_c, "n_ativos": n, "offset_fer_c": offset_ferramenta_c,
           "alim_pct": alimentacao_pct, "visc_pct": viscosidade_pct}
    atual = _config_atual(snap)
    return {
        "cenario": {**cen, "horizonte_min": horizonte_min, "partida": partida},
        "atual": atual,
        "frames": sim["frames"],
        "eventos": sim["eventos"],
        "resumo": _resumo(p, sp, cen, sim, atual),
        "premissas": premissas(p, machine_id),
    }


def premissas(p: fb.Params, machine_id: Optional[int] = None) -> Dict[str, Any]:
    cal = _CALIBRACAO.get(machine_id) if machine_id is not None else None
    return {
        "origem": "calibrado com o histórico" if cal else "parâmetros de projeto (sem calibração)",
        "calibrado_em": cal["em"] if cal else None,
        "itens": [
            {"k": "Vazão", "v": f"{p.kq:g} kg/h por RPM de rosca (estimativa)"},
            {"k": "Corrente do motor", "v": f"{p.i0:g} A em vazio + {p.k_i:g} A/RPM"},
            {"k": "Pressão nominal", "v": f"{p.pressao_max:g} bar a {p.rpm_nom:g} RPM"},
            {"k": "Efeito da temperatura", "v": f"−{p.beta_visc * 100:.1f}% de pressão por °C acima do regime"},
            {"k": "Potência elétrica", "v": f"{p.tensao_v:g} V, cos φ {p.cos_phi:g} + resistências {p.perda_kw_por_c * 1000:.0f} W/°C por zona"},
            {"k": "Limite de parada", "v": f"{p.pressao_parada:g} bar"},
            {"k": "Alimentação (dosador)", "v": "abaixo de 100 % a rosca gira mas não enche: vazão, pressão e força caem na mesma proporção"},
            {"k": "Ferramenta", "v": f"zonas {p.n_zonas_cilindro + 1} a {p.n_zonas}: recebem o ajuste geral mais o ajuste extra"},
            {"k": "Viscosidade do material", "v": "escala a pressão e a força de regime (só na simulação: não se aplica na máquina)"},
            {"k": "Inversor / alarme", "v": f"rampa de {p.rampa_rpm_por_s:g} RPM/s; parada por pressão após {p.atraso_parada_s:g} s acima do limite"},
        ],
    }


def otimizar_cenario(machine_id: int, motores_ativos: Optional[int] = None) -> Dict[str, Any]:
    snap = _snapshot_ou_erro(machine_id)
    p = params_para(machine_id, snap)
    sp = _sp_base(snap)
    r = fb.otimizar(p, sp, n_ativos=motores_ativos)
    atual = _config_atual(snap)
    # vazão/potência "de referência" = o que a máquina roda agora (não o nominal)
    base = fb.regime(p, sp, rpm_pct=atual["rpm_pct"], offset_c=atual["offset_c"],
                     offset_fer_c=atual["offset_fer_c"], alim_pct=atual["alim_pct"], n_ativos=motores_ativos)

    def pacote(c):
        reg = c["regime"]
        return {
            "rpm_pct": c["rpm_pct"], "offset_c": c["offset_c"],
            "vazao": reg["vazao"], "kw": reg["kw"], "pressao": reg["pressao"], "corrente_max": reg["corrente_max"],
            "vazao_pct": round((reg["vazao"] / base["vazao"] - 1) * 100, 1) if base["vazao"] else 0.0,
            "kw_pct": round((reg["kw"] / base["kw"] - 1) * 100, 1) if base["kw"] else 0.0,
            "kwh_por_ton": round(reg["kw"] / (reg["vazao"] / 1000.0), 1) if reg["vazao"] else None,
            "margem_pressao_pct": round((1 - reg["pressao"] / p.pressao_parada) * 100, 1),
            "risco": fb.avaliar_risco(p, reg, c["offset_c"]),
        }

    return {
        "base": {"vazao": base["vazao"], "kw": base["kw"], "pressao": base["pressao"], "corrente_max": base["corrente_max"]},
        "otimo": pacote(r["otimo"]) if r["otimo"] else None,
        "alternativas": [pacote(c) for c in r["alternativas"]],
        "restricoes": {
            "pressao_max_bar": round(p.frac_pressao_seguro * p.pressao_parada, 1),
            "corrente_max_a": p.i_nom,
            "offset_max_c": 10.0,
        },
        "premissas": premissas(p, machine_id),
    }


# ── séries históricas ─────────────────────────────────────────────────────────────

def _serie(machine_id: int, tags: List[str], minutos: int, passo_s: int = 5) -> pd.DataFrame:
    """Série reamostrada (ffill; o coletor grava só quando o valor muda) de várias tags — colunas = tags.

    O ponto anterior à janela usa LATERAL + LIMIT 1: DISTINCT ON varre a hypertable inteira
    (≈18 s contra 0,01 s em 25 M de linhas)."""
    df_regs = run_query("SELECT id_registrador, tx_descricao FROM tb_registrador WHERE id_ihm = :id", {"id": machine_id})
    if df_regs.empty:
        return pd.DataFrame()
    mapa = {int(i): d for i, d in zip(df_regs["id_registrador"], df_regs["tx_descricao"]) if d in tags}
    if not mapa:
        return pd.DataFrame()
    inicio = datetime.now() - timedelta(minutes=minutos)
    df = run_query_telemetria("""
        (SELECT id_registrador, dt_created_at, nu_valor_bruto FROM tb_log_registrador
          WHERE id_ihm = :id AND id_registrador = ANY(:ids) AND dt_created_at >= :ini)
        UNION ALL
        (SELECT r.id_registrador, x.dt_created_at, x.nu_valor_bruto
           FROM unnest(CAST(:ids AS int[])) AS r(id_registrador)
           CROSS JOIN LATERAL (SELECT dt_created_at, nu_valor_bruto FROM tb_log_registrador
                                WHERE id_ihm = :id AND id_registrador = r.id_registrador AND dt_created_at < :ini
                                ORDER BY dt_created_at DESC LIMIT 1) x)
        ORDER BY dt_created_at
    """, {"id": machine_id, "ids": list(mapa.keys()), "ini": inicio})
    if df.empty:
        return pd.DataFrame()
    df["tag"] = df["id_registrador"].astype(int).map(mapa)
    piv = df.pivot_table(index="dt_created_at", columns="tag", values="nu_valor_bruto", aggfunc="last").sort_index()
    piv.index = pd.to_datetime(piv.index)
    grade = pd.date_range(max(piv.index.min(), pd.Timestamp(inicio)), datetime.now(), freq=f"{passo_s}s")
    if len(grade) < 2:
        return pd.DataFrame()
    return piv.reindex(piv.index.union(grade)).ffill().reindex(grade).dropna(how="all")


def _theil_sen(y: np.ndarray, x: np.ndarray, max_pts: int = 120) -> Optional[float]:
    """Inclinação robusta (mediana das inclinações) — resiste aos picos e ao ruído do processo."""
    if len(y) < 6:
        return None
    if len(y) > max_pts:
        idx = np.linspace(0, len(y) - 1, max_pts).astype(int)
        x, y = x[idx], y[idx]
    dx = x[None, :] - x[:, None]
    dy = y[None, :] - y[:, None]
    mask = dx > 0
    if not mask.any():
        return None
    return float(np.median(dy[mask] / dx[mask]))


# ── previsão: tempo até o limite ───────────────────────────────────────────────────

def _tendencia(serie: pd.Series, limite: float, rotulo: str, un: str, janela_min: int) -> Dict[str, Any]:
    s = serie.dropna()
    atual = float(s.iloc[-1]) if len(s) else None
    out = {"rotulo": rotulo, "un": un, "atual": atual, "limite": limite, "janela_min": janela_min,
           "inclinacao_por_min": None, "minutos_ate_limite": None, "estado": "sem_dados"}
    if len(s) < 12:
        return out
    x = (s.index - s.index[0]).total_seconds().to_numpy()
    sl = _theil_sen(s.to_numpy(dtype=float), x)
    if sl is None:
        return out
    por_min = sl * 60.0
    out["inclinacao_por_min"] = round(por_min, 3)
    faixa = float(s.max() - s.min())
    # ruído: tendência só é confiável se a variação ao longo da janela supera a oscilação típica
    variacao = abs(sl) * float(x[-1])
    if variacao < 0.02 * max(abs(atual), 1.0) or variacao < 0.25 * faixa:
        out["estado"] = "estavel"
    elif por_min > 0:
        falta = limite - atual
        out["estado"] = "subindo"
        out["minutos_ate_limite"] = round(falta / por_min, 1) if falta > 0 else 0.0
    else:
        out["estado"] = "caindo"
    return out


def previsao(machine_id: int, janela_min: int = 15) -> Dict[str, Any]:
    snap = _snapshot_ou_erro(machine_id)
    p = params_para(machine_id, snap)
    n = p.n_motores
    tags = ["pressao_cabeca_bar"] + [f"corrente_motor{i + 1}" for i in range(n)]
    df = _serie(machine_id, tags, janela_min)
    itens = []
    if not df.empty:
        if "pressao_cabeca_bar" in df:
            itens.append({"id": "cabeca", **_tendencia(df["pressao_cabeca_bar"], p.pressao_parada, "Pressão da cabeça", "bar", janela_min)})
        for i in range(n):
            tag = f"corrente_motor{i + 1}"
            if tag in df:
                itens.append({"id": f"motor-{i + 1}", **_tendencia(df[tag], 1.15 * p.i_nom, f"Corrente do motor {i + 1}", "A", janela_min)})
    return {"janela_min": janela_min, "itens": itens}


# ── saúde: resíduo físico + comparação entre pares ───────────────────────────────────

def _score(*penalidades: float) -> int:
    return int(round(max(0.0, min(100.0, 100.0 - sum(penalidades)))))


def saude(machine_id: int, janela_min: int = 15) -> Dict[str, Any]:
    snap = _snapshot_ou_erro(machine_id)
    p = params_para(machine_id, snap)
    n = p.n_motores
    tags = ([f"corrente_motor{i + 1}" for i in range(n)] + [f"rpm_motor{i + 1}" for i in range(n)]
            + [f"zona{z + 1}_pv_c" for z in range(p.n_zonas)] + [f"zona{z + 1}_sp_c" for z in range(p.n_zonas)]
            + ["etapa"])
    df = _serie(machine_id, tags, janela_min, passo_s=5)
    pecas: Dict[str, Any] = {}
    if df.empty or "etapa" not in df:
        return {"janela_min": janela_min, "pecas": pecas, "amostras": 0}
    prod = df[df["etapa"] == 3]
    if len(prod) < 6:
        return {"janela_min": janela_min, "pecas": pecas, "amostras": int(len(prod)),
                "aviso": "sem produção suficiente na janela para avaliar"}

    cols = [f"corrente_motor{i + 1}" for i in range(n) if f"corrente_motor{i + 1}" in prod]
    med_pares = prod[cols].median(axis=1) if cols else None
    for i in range(n):
        tag, rpm_tag = f"corrente_motor{i + 1}", f"rpm_motor{i + 1}"
        if tag not in prod:
            continue
        cur = prod[tag]
        media_ref = med_pares if med_pares is not None else cur
        desvio = float(((cur - media_ref) / media_ref.replace(0, np.nan)).mean())
        residuo = None
        if rpm_tag in prod:
            esperado = prod[rpm_tag].map(lambda r: fb.corrente(float(r), p))
            residuo = float(((cur - esperado) / p.i_nom).mean())
        x = (prod.index - prod.index[0]).total_seconds().to_numpy()
        deriva = _theil_sen((cur - media_ref).to_numpy(dtype=float), x)
        pen = [min(60.0, abs(desvio) * 250.0)]
        if residuo is not None:
            pen.append(min(40.0, abs(residuo) * 400.0))
        pecas[f"motor-{i + 1}"] = {
            "saude": _score(*pen),
            "desvio_pares_pct": round(desvio * 100.0, 1),
            "residuo_modelo_pct": round(residuo * 100.0, 1) if residuo is not None else None,
            "deriva_a_por_h": round(deriva * 3600.0, 2) if deriva is not None else None,
            "metodo": "resíduo do modelo + comparação entre motores" if residuo is not None else "comparação entre motores",
        }
    for z in range(p.n_zonas):
        pv, sp = f"zona{z + 1}_pv_c", f"zona{z + 1}_sp_c"
        if pv in prod and sp in prod:
            e = prod[pv] - prod[sp]
            oscil = float(e.std()) if len(e) > 1 else 0.0
            pecas[f"zona-{z + 1}"] = {
                "saude": _score(min(50.0, oscil * 6.0), min(40.0, abs(float(e.mean()) - p.calor_visc) * 4.0)),
                "erro_medio_c": round(float(e.mean()), 1), "oscilacao_c": round(oscil, 1),
                "metodo": "estabilidade do controle de temperatura",
            }
    return {"janela_min": janela_min, "pecas": pecas, "amostras": int(len(prod))}


# ── calibração ──────────────────────────────────────────────────────────────────────

def calibrar(machine_id: int, horas: float = 6.0) -> Dict[str, Any]:
    """Ajusta i0 / k_i (corrente × rotação) e pressao_max ao histórico. Precisa dos
    registradores de rotação (`rpm_motorN`) — sem eles não há como separar carga de rotação."""
    snap = _snapshot_ou_erro(machine_id)
    p = params_para(machine_id, snap)
    n = p.n_motores
    tags = [f"corrente_motor{i + 1}" for i in range(n)] + [f"rpm_motor{i + 1}" for i in range(n)] + ["pressao_cabeca_bar", "etapa"]
    df = _serie(machine_id, tags, int(horas * 60), passo_s=10)
    if df.empty or not all(f"rpm_motor{i + 1}" in df for i in range(n)):
        return {"ok": False, "motivo": "a máquina ainda não publica a rotação dos motores (registradores rpm_motorN)"}
    prod = df[(df["etapa"] == 3)]
    if len(prod) < 30:
        return {"ok": False, "motivo": f"poucas amostras em produção ({len(prod)}; mínimo 30)"}

    # Ajusta sobre a MEDIANA dos motores (um motor com falha não contamina) e só em regime:
    # descarta os instantes em que a rotação ainda está mudando (transitório).
    rpm_med = pd.concat([prod[f"rpm_motor{i + 1}"] for i in range(n)], axis=1).median(axis=1)
    cur_med = pd.concat([prod[f"corrente_motor{i + 1}"] for i in range(n)], axis=1).median(axis=1)
    estavel = (rpm_med.diff().abs() < 0.2) & (rpm_med.diff().shift(-1).abs() < 0.2)
    r = rpm_med[estavel & (rpm_med > 5.0)].to_numpy(dtype=float)
    a = cur_med[estavel & (rpm_med > 5.0)].to_numpy(dtype=float)
    if r.size < 20:
        return {"ok": False, "motivo": f"poucas amostras em regime estável ({r.size}; mínimo 20)"}
    if np.ptp(r) < 1.0:
        return {"ok": False, "motivo": "a rotação não variou o bastante no histórico (rode em pelo menos duas rotações diferentes)"}
    rr = r / p.rpm_nom
    X = np.column_stack([np.ones(rr.size), rr * (0.85 + 0.15 * rr)])
    coef, *_ = np.linalg.lstsq(X, a, rcond=None)
    i0, b = float(coef[0]), float(coef[1])
    pred = X @ coef
    ss_res = float(np.sum((a - pred) ** 2)); ss_tot = float(np.sum((a - a.mean()) ** 2)) or 1.0
    r2 = 1 - ss_res / ss_tot
    k_i = b / p.rpm_nom
    if r2 < 0.9:
        return {"ok": False, "motivo": f"o ajuste ficou ruim (R² = {r2:.2f}); dados insuficientes ou inconsistentes"}
    if not (0.0 <= i0 <= 80.0 and 0.5 <= k_i <= 6.0):
        return {"ok": False, "motivo": f"parâmetros fora da faixa física (i0 = {i0:.1f} A, k = {k_i:.2f} A/RPM)"}

    overrides = {"i0": round(i0, 3), "k_i": round(k_i, 4)}
    if "pressao_cabeca_bar" in prod:
        frac = (sum(prod[f"rpm_motor{i + 1}"] for i in range(n)) / (n * p.rpm_nom)).to_numpy(dtype=float)
        pr = prod["pressao_cabeca_bar"].to_numpy(dtype=float)
        mm = (frac > 0.1) & estavel.to_numpy()
        if mm.sum() >= 20:
            overrides["pressao_max"] = round(float(np.sum(pr[mm] * frac[mm]) / np.sum(frac[mm] ** 2)), 2)
    _CALIBRACAO[machine_id] = {"overrides": overrides, "r2": round(r2, 4), "n": int(r.size),
                               "em": datetime.now().isoformat(timespec="seconds")}
    return {"ok": True, "parametros": overrides, "r2": round(r2, 4), "amostras": int(r.size),
            "em": _CALIBRACAO[machine_id]["em"]}


def limpar_calibracao(machine_id: int) -> None:
    _CALIBRACAO.pop(machine_id, None)

