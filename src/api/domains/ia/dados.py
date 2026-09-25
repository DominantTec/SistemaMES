"""Carregamento de telemetria para análise (tb_log_registrador → DataFrame regular de 5 s)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd

from api.services.db import run_query, run_query_telemetria

PASSO = "5s"
TAGS_BAUSANO = ["etapa", "alarme_aviso", "alarme_parada", "pressao_cabeca_bar", "vazao_kg_h", "rpm_pct_aplicado",
                "rpm_motor1", "rpm_motor2", "rpm_motor3", "rpm_motor4", "potencia_kw"] + [f"zona{i}_pv_c" for i in range(1, 19)]
RPM_NOMINAL = 45.0


def maquina(machine_id: int) -> Optional[dict]:
    df = run_query("SELECT id_ihm, tx_name, COALESCE(tx_tipo_maquina,'') AS tipo, id_linha_producao FROM dbo.tb_ihm WHERE id_ihm = :i", {"i": machine_id})
    if df.empty:
        return None
    r = df.iloc[0]
    return {"id": int(r["id_ihm"]), "nome": str(r["tx_name"]), "tipo": str(r["tipo"]), "linha_id": int(r["id_linha_producao"])}


def tags_da_maquina(machine_id: int) -> dict[int, str]:
    df = run_query("SELECT id_registrador, tx_descricao FROM dbo.tb_registrador WHERE id_ihm = :i", {"i": machine_id})
    return {int(a): str(b) for a, b in zip(df["id_registrador"], df["tx_descricao"]) if b}


def ultimos_valores(machine_id: int, tags: Optional[list[str]] = None) -> dict:
    """Último valor conhecido de cada tag (LATERAL: barato mesmo em hypertable grande)."""
    regs = tags_da_maquina(machine_id)
    if tags:
        regs = {i: t for i, t in regs.items() if t in tags}
    if not regs:
        return {}
    df = run_query_telemetria("""
        SELECT r.id AS reg, x.nu_valor_bruto AS valor, x.dt_created_at AS quando
        FROM unnest(CAST(:ids AS int[])) AS r(id)
        CROSS JOIN LATERAL (
            SELECT nu_valor_bruto, dt_created_at FROM tb_log_registrador
            WHERE id_ihm = :ihm AND id_registrador = r.id AND dt_created_at >= now() - interval '2 hours'
            ORDER BY dt_created_at DESC LIMIT 1) x
    """, {"ids": list(regs), "ihm": machine_id})
    return {regs[int(r["reg"])]: {"valor": float(r["valor"]), "quando": r["quando"].isoformat()} for _, r in df.iterrows()}


def serie(machine_id: int, tags: list[str], minutos: float, *, ate: Optional[datetime] = None, passo: str = PASSO) -> pd.DataFrame:
    """DataFrame (índice = tempo, uma coluna por tag) reamostrado a `passo` com preenchimento para frente (valor mantido até mudar)."""
    regs = {i: t for i, t in tags_da_maquina(machine_id).items() if t in tags}
    if not regs:
        return pd.DataFrame()
    fim = ate or datetime.now()
    ini = fim - timedelta(minutes=minutos)
    df = run_query_telemetria("""
        SELECT id_registrador AS reg, nu_valor_bruto AS v, dt_created_at AS t FROM tb_log_registrador
        WHERE id_ihm = :ihm AND id_registrador = ANY(CAST(:ids AS int[])) AND dt_created_at >= :ini AND dt_created_at <= :fim
        ORDER BY dt_created_at
    """, {"ihm": machine_id, "ids": list(regs), "ini": ini, "fim": fim})
    if df.empty:
        return pd.DataFrame()
    df["tag"] = df["reg"].map(regs)
    df["v"] = df["v"].astype(float)
    largo = df.pivot_table(index="t", columns="tag", values="v", aggfunc="last").sort_index()
    return largo.resample(passo).last().ffill()


def serie_processo(machine_id: int, minutos: float, **kw) -> pd.DataFrame:
    """Visão padronizada para `episodios.segmentar`: rpm_pct, pressao, vazao, etapa, alarmes, temp_media."""
    d = serie(machine_id, TAGS_BAUSANO, minutos, **kw)
    if d.empty or "pressao_cabeca_bar" not in d:
        return pd.DataFrame()
    rpm_cols = [c for c in d if c.startswith("rpm_motor")]
    rpm_pct = d["rpm_pct_aplicado"] if "rpm_pct_aplicado" in d else (d[rpm_cols].mean(axis=1) / RPM_NOMINAL * 100.0 if rpm_cols else 0.0)
    zonas = [c for c in d if c.startswith("zona")]
    return pd.DataFrame({
        "rpm_pct": rpm_pct, "pressao": d["pressao_cabeca_bar"], "vazao": d["vazao_kg_h"] if "vazao_kg_h" in d else np.nan,
        "etapa": d["etapa"] if "etapa" in d else 0, "alarme_parada": d["alarme_parada"] if "alarme_parada" in d else 0,
        "alarme_aviso": d["alarme_aviso"] if "alarme_aviso" in d else 0,
        "temp_media": d[zonas].mean(axis=1) if zonas else np.nan}).dropna(subset=["pressao"])


def estatisticas(machine_id: int, tag: str, minutos: float) -> dict:
    d = serie(machine_id, [tag], minutos)
    if d.empty or tag not in d:
        return {"tag": tag, "erro": "sem leituras no período"}
    s = d[tag].dropna()
    x = (s.index - s.index[0]).total_seconds().to_numpy() / 60.0
    tend = float(np.polyfit(x, s.to_numpy(), 1)[0]) if len(s) >= 3 and x[-1] > 0 else 0.0
    return {"tag": tag, "minutos": minutos, "amostras": int(len(s)), "min": float(s.min()), "max": float(s.max()), "media": float(s.mean()),
            "ultimo": float(s.iloc[-1]), "tendencia_por_min": round(tend, 4)}
