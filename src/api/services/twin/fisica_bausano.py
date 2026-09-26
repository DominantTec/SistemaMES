"""Modelo físico reduzido da Extrusora Bausano — o "cérebro" do gêmeo digital.

Python puro (sem pandas/numpy/banco): é carregado tanto pela API do PCP quanto pelo mock do
CLP (virtualizacao/extrusora_bausano/clp/mock_clp_bausano.py), então as duas pontas usam
EXATAMENTE as mesmas equações. Na máquina real, os parâmetros (`Params`) passam a vir da
calibração sobre o histórico (ver `telemetria.calibrar`) — as equações continuam as mesmas.

É um modelo de ordem reduzida (não CFD): balanço de 1ª ordem por zona térmica, corrente do
motor em função da rotação, pressão/força proporcionais à vazão e reduzidas pela viscosidade
(mais quente → menos pressão), vazão proporcional à rotação. Tudo que é PREMISSA está em
`Params`, com unidade e comentário — o painel mostra como "estimativa do modelo".

Convenções: tempo em SEGUNDOS REAIS; temperatura em °C; pressão em bar; corrente em A.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional

T_AMB = 25.0
KN_POR_TON = 9.80665
TOL_ZONA = 3.0            # °C — zona "no setpoint"
SQRT3 = math.sqrt(3.0)


@dataclass(frozen=True)
class Params:
    # ── configuração da máquina ────────────────────────────────────────────────
    n_motores: int = 4
    n_zonas: int = 18
    # ── acionamento ────────────────────────────────────────────────────────────
    rpm_nom: float = 45.0        # RPM de regime de cada rosca
    i0: float = 18.0             # A — corrente de vazio por motor
    k_i: float = 2.4             # A por RPM
    i_nom: float = 150.0         # A — corrente nominal de placa por motor
    tensao_v: float = 380.0
    cos_phi: float = 0.85
    # ── processo ───────────────────────────────────────────────────────────────
    pressao_max: float = 170.0   # bar — pressão de cabeça em regime nominal
    forca_max_kn: float = 480.0  # kN — força na cabeça em regime nominal
    pressao_parada: float = 205.0  # bar — acima disso o CLP trava a máquina
    kq: float = 2.6              # kg/h por RPM de rosca (vazão ≈ kq · Σ RPM)
    beta_visc: float = 0.004     # fração de pressão perdida por °C acima do regime (viscosidade)
    calor_visc: float = 5.0      # °C acima do SP que o cisalhamento empurra em produção
    # ── térmica (por segundo REAL) ─────────────────────────────────────────────
    k_aquec: float = 0.24        # 1/s — aproximação do PV ao SP aquecendo
    k_resfria: float = 0.072     # 1/s — aproximação à ambiente com aquecimento desligado
    perda_kw_por_c: float = 0.012  # kW por °C acima da ambiente, por zona (potência das resistências)
    aviso_zona_delta: float = 12.0  # °C acima do SP → alarme de aviso do CLP
    # ── critérios de operação segura (usados por otimizar / risco) ─────────────
    frac_pressao_seguro: float = 0.90  # otimizador não passa de 90% da pressão de parada
    delta_offset_max: float = 15.0     # °C — acima disso há risco de degradação do material
    # ── atuadores (o que separa "regime" de "transitório") ─────────────────────
    # ── dosador e zonas ────────────────────────────────────────────────────────
    dosador_rpm_nom: float = 30.0      # RPM do dosador com as roscas em regime nominal
    n_zonas_cilindro: int = 10         # zonas 1..10 = cilindro; 11.. = ferramenta (matriz)
    rampa_rpm_por_s: float = 2.0       # RPM/s — rampa de aceleração/desaceleração do inversor
    atraso_parada_s: float = 3.0       # s — pressão precisa ficar acima do limite por este tempo p/ o CLP travar


DEFAULT = Params()


def com_material(p: Params, visc_pct: float = 100.0) -> Params:
    """Lote de material mais (ou menos) viscoso: escala a pressão e a força de regime."""
    v = max(0.5, float(visc_pct)) / 100.0
    if abs(v - 1.0) < 1e-9:
        return p
    return replace(p, pressao_max=p.pressao_max * v, forca_max_kn=p.forca_max_kn * v)


def perfil_sp(p: Params, sp_base: List[float], offset_c: float = 0.0, offset_fer_c: float = 0.0) -> List[float]:
    """Setpoint efetivo de cada zona: base + ajuste geral + ajuste extra da ferramenta (zonas 11..)."""
    return [sp + offset_c + (offset_fer_c if i >= p.n_zonas_cilindro else 0.0) for i, sp in enumerate(sp_base)]


def offset_medio(p: Params, offset_c: float = 0.0, offset_fer_c: float = 0.0) -> float:
    """Ajuste médio sobre todas as zonas — é o que a viscosidade do material "enxerga"."""
    n = max(1, p.n_zonas)
    n_fer = max(0, n - p.n_zonas_cilindro)
    return offset_c + offset_fer_c * n_fer / n


# ── relações estáticas ──────────────────────────────────────────────────────────

def corrente(rpm: float, p: Params = DEFAULT) -> float:
    """Corrente (A) de um motor à rotação `rpm`. Zero se parado."""
    if rpm <= 0.5:
        return 0.0
    carga = rpm / p.rpm_nom
    return p.i0 + p.k_i * rpm * (0.85 + 0.15 * carga)


def rpm_de_corrente(a: float, p: Params = DEFAULT) -> float:
    """Inversa de `corrente()` (resolve 0,15·r² + 0,85·r = x)."""
    if a <= 1.0:
        return 0.0
    x = max(0.0, (a - p.i0) / (p.k_i * p.rpm_nom))
    r = (-0.85 + math.sqrt(0.7225 + 0.6 * x)) / 0.3
    return max(0.0, r * p.rpm_nom)


def frac_rpm(rpms: List[float], p: Params = DEFAULT) -> float:
    """Fração da vazão nominal: Σ RPM / (N · RPM_nom)."""
    return sum(rpms) / (p.n_motores * p.rpm_nom) if p.rpm_nom else 0.0


def fator_visc(dt_rel: float, p: Params = DEFAULT) -> float:
    """Redução de pressão/força pela viscosidade. `dt_rel` = °C acima da condição de regime."""
    return max(0.2, 1.0 - p.beta_visc * dt_rel)


def pressao(frac: float, dt_rel: float = 0.0, p: Params = DEFAULT) -> float:
    return max(0.0, p.pressao_max * frac * fator_visc(dt_rel, p))


def forca_kn(frac: float, dt_rel: float = 0.0, p: Params = DEFAULT) -> float:
    return max(0.0, p.forca_max_kn * frac * fator_visc(dt_rel, p))


def vazao_kg_h(rpms: List[float], p: Params = DEFAULT) -> float:
    return p.kq * sum(rpms)


def potencia_motores_kw(correntes: List[float], p: Params = DEFAULT) -> float:
    return SQRT3 * p.tensao_v * p.cos_phi * sum(correntes) / 1000.0


def potencia_aquecimento_kw(pvs: List[float], ligado: bool, p: Params = DEFAULT) -> float:
    if not ligado:
        return 0.0
    return p.perda_kw_por_c * sum(max(0.0, pv - T_AMB) for pv in pvs)


# ── frame (mesma forma que o frontend consome — ver machines/bausano/manifest.jsx) ──

def montar_frame(p: Params, *, etapa: int, aviso: bool, parada: bool, n_ativos: int,
                 rpms: List[float], pvs: List[float], sps: List[float],
                 tempo: float, ligado: bool, dt_rel: float, alim: float = 1.0) -> Dict[str, Any]:
    """`alim` (0..1) = fração da alimentação que o dosador entrega: com o silo raso a rosca gira mas
    não enche, e a vazão, a pressão e a força caem na mesma proporção."""
    rp = list(rpms) + [0.0] * (p.n_motores - len(rpms))
    fr = frac_rpm(rp, p) * alim
    correntes = [corrente(r, p) for r in rp]
    kw_mot = potencia_motores_kw(correntes, p)
    kw = kw_mot + potencia_aquecimento_kw(pvs, ligado, p)
    f = forca_kn(fr, dt_rel, p)
    return {
        "etapa": etapa,
        "produzindo": etapa == 3,
        "aviso": aviso,
        "parada": parada,
        "nMotores": p.n_motores,
        "nZonas": p.n_zonas,
        "pressao": round(pressao(fr, dt_rel, p), 2),
        "forca": round(f, 1),
        "ton": round(f / KN_POR_TON, 2),
        "tempo": round(tempo, 1),
        "motores": [{"a": round(c, 2), "rpm": round(r, 2)} for c, r in zip(correntes, rp)],
        "zonas": [{"pv": round(pv, 2), "sp": round(sp, 2)} for pv, sp in zip(pvs, sps)],
        "tMedia": round(sum(pvs) / len(pvs), 2) if pvs else T_AMB,
        "vazao": round(vazao_kg_h(rp, p) * alim, 1),
        "kw": round(kw, 2),
        "dosador": round(p.dosador_rpm_nom * fr, 1),
    }


# ── regime permanente (analítico) ────────────────────────────────────────────────

def regime(p: Params, sp_base: List[float], *, rpm_pct: float = 100.0, offset_c: float = 0.0,
           n_ativos: Optional[int] = None, offset_fer_c: float = 0.0, alim_pct: float = 100.0,
           visc_pct: float = 100.0) -> Dict[str, Any]:
    """Estado de regime permanente em produção para um ajuste (rpm %, offset térmico, motores)."""
    p = com_material(p, visc_pct)
    n_ativos = p.n_motores if n_ativos is None else max(0, min(int(n_ativos), p.n_motores))
    rpm = p.rpm_nom * rpm_pct / 100.0
    rpms = [rpm] * n_ativos + [0.0] * (p.n_motores - n_ativos)
    sps = perfil_sp(p, sp_base, offset_c, offset_fer_c)
    pvs = [sp + p.calor_visc for sp in sps]
    frame = montar_frame(p, etapa=3, aviso=False, parada=False, n_ativos=n_ativos, rpms=rpms,
                         pvs=pvs, sps=sps, tempo=0.0, ligado=True,
                         dt_rel=offset_medio(p, offset_c, offset_fer_c), alim=alim_pct / 100.0)
    frame["corrente_max"] = max((m["a"] for m in frame["motores"]), default=0.0)
    return frame


def avaliar_risco(p: Params, reg: Dict[str, Any], offset_c: float) -> Dict[str, Any]:
    """Classifica o ajuste e lista os motivos (usado pelo /simular e /otimizar)."""
    motivos: List[str] = []
    nivel = 0
    if reg["pressao"] >= p.pressao_parada:
        nivel = 2; motivos.append(f"pressão de regime {reg['pressao']:.0f} bar ≥ limite de parada ({p.pressao_parada:.0f} bar)")
    elif reg["pressao"] >= p.frac_pressao_seguro * p.pressao_parada:
        nivel = max(nivel, 1); motivos.append(f"pressão {reg['pressao']:.0f} bar perto do limite de parada")
    if reg["corrente_max"] > 1.15 * p.i_nom:
        nivel = 2; motivos.append(f"corrente {reg['corrente_max']:.0f} A > 115% da nominal")
    elif reg["corrente_max"] > 1.05 * p.i_nom:
        nivel = max(nivel, 1); motivos.append(f"corrente {reg['corrente_max']:.0f} A acima da nominal")
    if offset_c > p.delta_offset_max:
        nivel = max(nivel, 1); motivos.append(f"+{offset_c:.0f} °C no setpoint: risco de degradação do material")
    return {"nivel": ["baixo", "medio", "alto"][nivel], "motivos": motivos}


# ── simulação dinâmica ───────────────────────────────────────────────────────────

def grade_tempo(horizonte_s: float) -> List[float]:
    """Instantes dos frames: denso no início (transitório térmico) e espaçado depois."""
    ts = [0.0]
    t, passo = 0.0, 2.0
    while t < horizonte_s - 1e-9:
        t = min(horizonte_s, t + passo)
        ts.append(round(t, 3))
        if len(ts) % 8 == 0:
            passo *= 1.6
    return ts


def simular(p: Params, sp_base: List[float], estado0: Dict[str, Any], *, rpm_pct: float = 100.0,
            offset_c: float = 0.0, n_ativos: Optional[int] = None, horizonte_s: float = 1800.0,
            partida: bool = False, offset_fer_c: float = 0.0, alim_pct: float = 100.0,
            visc_pct: float = 100.0) -> Dict[str, Any]:
    """Integra o modelo a partir de `estado0` ({pv:[..], rpm:[..], etapa, parada}) e devolve frames.

    `partida=True` liga a máquina mesmo que esteja parada (para "e se eu der partida agora?").
    """
    p = com_material(p, visc_pct)
    alim = max(0.0, alim_pct) / 100.0
    n_ativos = p.n_motores if n_ativos is None else max(0, min(int(n_ativos), p.n_motores))
    sps = perfil_sp(p, sp_base, offset_c, offset_fer_c)
    pvs = list(estado0.get("pv") or [T_AMB] * p.n_zonas)
    rpms = list(estado0.get("rpm") or [0.0] * p.n_motores)
    rpms += [0.0] * (p.n_motores - len(rpms))
    parada = bool(estado0.get("parada"))
    etapa0 = int(estado0.get("etapa", 0))
    ligado = (etapa0 >= 1 or partida) and not parada
    produzindo = etapa0 == 3 and ligado
    alvo_rpm = p.rpm_nom * rpm_pct / 100.0
    tempo0 = float(estado0.get("tempo", 0.0))

    grade = grade_tempo(horizonte_s)
    frames: List[Dict[str, Any]] = []
    eventos: List[Dict[str, Any]] = []
    t_parada: Optional[float] = None
    dt = 0.5
    t = 0.0
    idx = 0

    def aviso_atual() -> bool:
        return any(pv - sp > p.aviso_zona_delta for pv, sp in zip(pvs, sps))

    aviso_prev = False
    t_acima = 0.0          # há quanto tempo a pressão está acima do limite (filtro do alarme de parada)
    while idx < len(grade):
        # registra todos os instantes da grade já alcançados
        while idx < len(grade) and grade[idx] <= t + 1e-9:
            etapa = 4 if parada else 3 if produzindo else (2 if ligado and all(abs(pv - sp) <= TOL_ZONA for pv, sp in zip(pvs, sps)) else 1 if ligado else 0)
            av = aviso_atual() and ligado
            fr = montar_frame(p, etapa=etapa, aviso=av, parada=parada, n_ativos=n_ativos, rpms=rpms, pvs=pvs,
                              sps=sps, tempo=tempo0 + t, ligado=ligado, alim=alim,
                              dt_rel=(sum(pvs) / len(pvs) - sum(sp_base) / len(sp_base) - p.calor_visc) if produzindo else 0.0)
            fr["t"] = grade[idx]
            frames.append(fr)
            if av and not aviso_prev:
                eventos.append({"t": grade[idx], "tipo": "aviso", "msg": "alguma zona escapou do setpoint"})
            aviso_prev = av
            idx += 1
        if idx >= len(grade):
            break

        # passo de integração
        for i in range(len(pvs)):
            if ligado:
                extra = p.calor_visc if produzindo else 0.0
                pvs[i] += (sps[i] + extra - pvs[i]) * min(p.k_aquec * dt, 1.0)
            else:
                pvs[i] += (T_AMB - pvs[i]) * min(p.k_resfria * dt, 1.0)
        if ligado and not parada and all(abs(pv - sp) <= TOL_ZONA for pv, sp in zip(pvs, sps)):
            produzindo = True
        for i in range(p.n_motores):
            alvo = alvo_rpm if (produzindo and i < n_ativos) else 0.0
            if produzindo and not parada:
                # inversor com rampa: a rotação sobe/desce no máximo `rampa_rpm_por_s` — a temperatura tem
                # tempo de acompanhar (viscosidade cai) em vez de a pressão disparar num degrau
                passo_max = p.rampa_rpm_por_s * dt
                rpms[i] += max(-passo_max, min(passo_max, alvo - rpms[i]))
            else:
                rpms[i] += (alvo - rpms[i]) * min(4.8 * dt, 1.0)   # parada/desligada: freia rápido
            if rpms[i] < 0.05:
                rpms[i] = 0.0
        if produzindo and not parada:
            dt_rel = sum(pvs) / len(pvs) - sum(sp_base) / len(sp_base) - p.calor_visc
            pr = pressao(frac_rpm(rpms, p) * alim, dt_rel, p)
            t_acima = t_acima + dt if pr > p.pressao_parada else 0.0
            if t_acima >= p.atraso_parada_s:
                parada, ligado, produzindo = True, False, False
                t_parada = t
                eventos.append({"t": round(t, 1), "tipo": "parada",
                                "msg": f"pressão {pr:.0f} bar acima do limite de {p.pressao_parada:.0f} bar por mais de "
                                       f"{p.atraso_parada_s:.0f} s — CLP trava a máquina"})
        t += dt

    # produção acumulada (kg) ao longo do cenário: integral da vazão (regra do trapézio)
    kg = 0.0
    for i, fr in enumerate(frames):
        if i:
            dt_h = (fr["t"] - frames[i - 1]["t"]) / 3600.0
            kg += (frames[i - 1]["vazao"] + fr["vazao"]) / 2.0 * dt_h
        fr["kg"] = round(kg, 2)

    return {"frames": frames, "eventos": eventos, "t_parada_s": t_parada,
            "horizonte_s": horizonte_s, "instantes": grade, "producao_kg": round(kg, 1)}


# ── otimização (prescritiva) ─────────────────────────────────────────────────────

def otimizar(p: Params, sp_base: List[float], *, n_ativos: Optional[int] = None,
             rpm_faixa=(60.0, 130.0), offset_faixa=(-10.0, 10.0)) -> Dict[str, Any]:
    """Maximiza a vazão respeitando pressão segura, corrente nominal e limite térmico.

    Busca em grade sobre (rpm %, offset °C) usando o regime analítico. Devolve o ótimo, a
    linha-base (100 %, 0 °C) e alternativas.
    """
    n_ativos = p.n_motores if n_ativos is None else n_ativos
    base = regime(p, sp_base, rpm_pct=100.0, offset_c=0.0, n_ativos=n_ativos)
    candidatos = []
    rpm_pct = rpm_faixa[0]
    while rpm_pct <= rpm_faixa[1] + 1e-9:
        off = offset_faixa[0]
        while off <= offset_faixa[1] + 1e-9:
            reg = regime(p, sp_base, rpm_pct=rpm_pct, offset_c=off, n_ativos=n_ativos)
            ok = (reg["pressao"] <= p.frac_pressao_seguro * p.pressao_parada
                  and reg["corrente_max"] <= p.i_nom and off <= p.delta_offset_max)
            if ok:
                candidatos.append({"rpm_pct": round(rpm_pct, 1), "offset_c": off, "regime": reg})
            off += 5.0
        rpm_pct += 2.0
    if not candidatos:
        return {"base": base, "otimo": None, "alternativas": []}
    # maior vazão; desempate = menor potência e menor |offset| (mexer pouco no processo)
    candidatos.sort(key=lambda c: (-c["regime"]["vazao"], c["regime"]["kw"], abs(c["offset_c"])))
    melhor = candidatos[0]
    alternativas = []
    vistos = {(melhor["rpm_pct"], melhor["offset_c"])}
    for c in candidatos[1:]:
        if len(alternativas) >= 2:
            break
        chave = (c["rpm_pct"], c["offset_c"])
        if chave in vistos or c["regime"]["vazao"] < 0.9 * melhor["regime"]["vazao"]:
            continue
        # alternativa útil: menos agressiva no offset
        if abs(c["offset_c"]) < abs(melhor["offset_c"]) or c["regime"]["kw"] < melhor["regime"]["kw"]:
            alternativas.append(c); vistos.add(chave)
    return {"base": base, "otimo": melhor, "alternativas": alternativas}


def com_ativos(p: Params, n: int) -> Params:
    return replace(p, n_motores=n)
