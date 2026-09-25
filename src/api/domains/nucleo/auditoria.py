"""Trilha de auditoria (`core.auditoria`): quem fez o quê, em qual entidade. Toda ação de escrita relevante
— e TODA ação de agente de IA — passa por aqui."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def registrar(sessao: Session, *, usuario: str | None, acao: str, entidade: str | None = None,
              entidade_id: Any = None, detalhes: dict | None = None, origem: str = "api") -> None:
    sessao.execute(text(
        "INSERT INTO core.auditoria (usuario, origem, acao, entidade, entidade_id, detalhes) "
        "VALUES (:u, :o, :a, :e, :i, CAST(:d AS JSONB))"),
        {"u": usuario, "o": origem, "a": acao, "e": entidade, "i": None if entidade_id is None else str(entidade_id),
         "d": json.dumps(detalhes, default=str) if detalhes is not None else None})
