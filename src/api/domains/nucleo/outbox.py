"""Outbox transacional de eventos (tabela `core.outbox_evento`).

Um serviço de domínio grava o evento **na mesma transação** da mudança de negócio (`registrar`); o
`processar` (tarefa de fundo) lê os pendentes com `FOR UPDATE SKIP LOCKED`, despacha aos handlers e marca
como processados. Entrega pelo menos uma vez → os handlers devem ser idempotentes. Falha = retentativa
(com `tentativas`/`ultimo_erro`), sem bloquear os outros eventos.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from api.domains.nucleo.eventos import BarramentoEventos, Evento, bus as bus_global

log = logging.getLogger("pcp.outbox")
MAX_TENTATIVAS = 10


def registrar(sessao: Session, evento: Evento) -> None:
    sessao.execute(
        text("INSERT INTO core.outbox_evento (tipo, payload, ocorrido_em) VALUES (:t, CAST(:p AS JSONB), :o)"),
        {"t": evento.nome(), "p": json.dumps(evento.para_dict(), default=str), "o": evento.ocorrido_em})


def processar(sessao: Session, bus: BarramentoEventos | None = None, limite: int = 100) -> int:
    """Despacha até `limite` eventos pendentes. Devolve quantos foram concluídos com sucesso."""
    bus = bus or bus_global
    linhas = sessao.execute(text(
        "SELECT id, tipo, payload, ocorrido_em FROM core.outbox_evento "
        "WHERE processado_em IS NULL AND tentativas < :max ORDER BY id LIMIT :lim FOR UPDATE SKIP LOCKED"),
        {"max": MAX_TENTATIVAS, "lim": limite}).all()
    feitos = 0
    for id_, tipo, payload, ocorrido_em in linhas:
        try:
            erros = bus.despachar(Evento.de_dict(tipo, payload, ocorrido_em))
        except Exception as e:  # noqa: BLE001 — ex.: tipo de evento desconhecido nesta versão
            erros = [e]
        if erros:
            sessao.execute(text("UPDATE core.outbox_evento SET tentativas = tentativas + 1, ultimo_erro = :e WHERE id = :i"),
                           {"e": "; ".join(f"{type(x).__name__}: {x}" for x in erros)[:2000], "i": id_})
        else:
            sessao.execute(text("UPDATE core.outbox_evento SET processado_em = :n WHERE id = :i"),
                           {"n": datetime.now(timezone.utc), "i": id_})
            feitos += 1
    return feitos
