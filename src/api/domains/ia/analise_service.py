"""Fundação de dados do agente: persiste os episódios de operação (`ia.episodio_operacao`) para consulta e para o histórico que
alimenta as análises. Idempotente (UNIQUE id_ihm+inicio)."""
from __future__ import annotations

import json
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from api.domains.ia import dados, episodios


def sincronizar_episodios(s: Session, machine_id: int, horas: float = 24.0) -> dict:
    df = dados.serie_processo(machine_id, horas * 60)
    eps = episodios.segmentar(df) if not df.empty else []
    n = 0
    for e in eps:
        if e.causa_fim == "em_andamento":                # o último ainda está aberto: só grava quando fechar
            continue
        d = e.para_dict()
        s.execute(text(
            "INSERT INTO ia.episodio_operacao (id_ihm, inicio, fim, produzindo, metricas, causa_fim) "
            "VALUES (:i, :ini, :fim, :p, CAST(:m AS JSONB), :c) "
            "ON CONFLICT (id_ihm, inicio) DO UPDATE SET fim = EXCLUDED.fim, metricas = EXCLUDED.metricas, causa_fim = EXCLUDED.causa_fim"),
            {"i": machine_id, "ini": e.inicio.to_pydatetime(), "fim": e.fim.to_pydatetime(), "p": e.produzindo,
             "m": json.dumps({k: v for k, v in d.items() if k not in ("inicio", "fim", "produzindo", "causa_fim")}), "c": e.causa_fim})
        n += 1
    return {"machine_id": machine_id, "episodios_encontrados": len(eps), "gravados": n}


def listar_episodios(s: Session, machine_id: int, limite: int = 50) -> list[dict]:
    rows = s.execute(text("SELECT inicio, fim, produzindo, metricas, causa_fim FROM ia.episodio_operacao WHERE id_ihm = :i "
                          "ORDER BY inicio DESC LIMIT :l"), {"i": machine_id, "l": limite}).all()
    return [{"inicio": r[0].isoformat(), "fim": r[1].isoformat(), "produzindo": r[2], "causa_fim": r[4], **r[3]} for r in rows]
