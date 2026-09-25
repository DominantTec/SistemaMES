"""Integrações: chaves de API (API pública) e webhooks de saída assinados.

Chaves: `pcp_<prefixo>_<segredo>`; só o SHA-256 do segredo é guardado (a chave completa aparece UMA vez, na criação).
Webhooks: todo evento de domínio gera uma entrega por webhook assinante; o envio é assíncrono, assinado com HMAC-SHA256
(`X-PCP-Signature: sha256=<hex>`) e reenviado com backoff exponencial em caso de falha.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from api.domains.nucleo import auditoria
from api.domains.nucleo.erros import NaoEncontrado, RegraViolada
from api.domains.nucleo.eventos import Evento

ESCOPOS = ("itens:ler", "estoque:ler", "vendas:ler", "vendas:escrever", "producao:ler", "financeiro:ler")
MAX_TENTATIVAS = 8
BACKOFF_BASE_S = 30


def _hash(segredo: str) -> str:
    return hashlib.sha256(segredo.encode()).hexdigest()


# ── chaves ────────────────────────────────────────────────────────────────────
def criar_chave(s: Session, nome: str, escopos: list[str], criado_por: str) -> dict:
    invalidos = [e for e in escopos if e not in ESCOPOS]
    if invalidos or not escopos:
        raise RegraViolada("Escopos inválidos ou vazios", validos=list(ESCOPOS), invalidos=invalidos)
    prefixo, segredo = secrets.token_hex(4), secrets.token_urlsafe(32)
    id_ = s.scalar(text("INSERT INTO core.api_key (nome, prefixo, hash, escopos, criado_por) VALUES (:n, :p, :h, :e, :u) RETURNING id"),
                   {"n": nome, "p": prefixo, "h": _hash(segredo), "e": escopos, "u": criado_por})
    auditoria.registrar(s, usuario=criado_por, acao="api_key:criar", entidade="api_key", entidade_id=id_, detalhes={"nome": nome, "escopos": escopos})
    return {"id": id_, "nome": nome, "escopos": escopos, "chave": f"pcp_{prefixo}_{segredo}",
            "aviso": "Guarde esta chave agora: ela não será exibida de novo."}


def autenticar_chave(s: Session, chave: str) -> Optional[dict]:
    """Devolve {id, nome, escopos} se a chave é válida e ativa (comparação em tempo constante); senão None."""
    partes = (chave or "").split("_", 2)
    if len(partes) != 3 or partes[0] != "pcp":
        return None
    row = s.execute(text("SELECT id, nome, hash, escopos, ativo FROM core.api_key WHERE prefixo = :p"), {"p": partes[1]}).first()
    if row is None or not row[4] or not hmac.compare_digest(row[2], _hash(partes[2])):
        return None
    s.execute(text("UPDATE core.api_key SET ultimo_uso = now() WHERE id = :i"), {"i": row[0]})
    return {"id": row[0], "nome": row[1], "escopos": list(row[3])}


def listar_chaves(s: Session) -> list[dict]:
    return [{"id": i, "nome": n, "prefixo": p, "escopos": list(e), "ativo": a, "criado_por": c, "criado_em": ce, "ultimo_uso": u}
            for i, n, p, e, a, c, ce, u in s.execute(text("SELECT id, nome, prefixo, escopos, ativo, criado_por, criado_em, ultimo_uso FROM core.api_key ORDER BY id DESC")).all()]


def revogar_chave(s: Session, chave_id: int, usuario: str) -> None:
    if not s.execute(text("UPDATE core.api_key SET ativo = FALSE WHERE id = :i"), {"i": chave_id}).rowcount:
        raise NaoEncontrado("Chave não encontrada")
    auditoria.registrar(s, usuario=usuario, acao="api_key:revogar", entidade="api_key", entidade_id=chave_id)


# ── webhooks ──────────────────────────────────────────────────────────────────
def criar_webhook(s: Session, nome: str, url: str, eventos: list[str]) -> dict:
    if not url.startswith(("https://", "http://")):
        raise RegraViolada("A URL do webhook deve começar com http:// ou https://")
    segredo = secrets.token_urlsafe(32)
    id_ = s.scalar(text("INSERT INTO core.webhook (nome, url, segredo, eventos) VALUES (:n, :u, :s, :e) RETURNING id"),
                   {"n": nome, "u": url, "s": segredo, "e": eventos or ["*"]})
    return {"id": id_, "nome": nome, "url": url, "eventos": eventos or ["*"], "segredo": segredo, "aviso": "Use o segredo para validar a assinatura X-PCP-Signature."}


def listar_webhooks(s: Session) -> list[dict]:
    return [{"id": i, "nome": n, "url": u, "eventos": list(e), "ativo": a} for i, n, u, e, a in
            s.execute(text("SELECT id, nome, url, eventos, ativo FROM core.webhook ORDER BY id")).all()]


def alternar_webhook(s: Session, webhook_id: int, ativo: bool) -> None:
    if not s.execute(text("UPDATE core.webhook SET ativo = :a WHERE id = :i"), {"a": ativo, "i": webhook_id}).rowcount:
        raise NaoEncontrado("Webhook não encontrado")


def assinatura(segredo: str, corpo: bytes) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def enfileirar(s: Session, evento: Evento) -> int:
    """Uma entrega pendente por webhook ativo que assina este tipo de evento (ou '*')."""
    nome = evento.nome()
    corpo = {"evento": nome, "ocorrido_em": evento.ocorrido_em.isoformat(), "dados": evento.para_dict()}
    rows = s.execute(text("SELECT id FROM core.webhook WHERE ativo AND (eventos @> ARRAY['*'] OR eventos @> ARRAY[CAST(:e AS text)])"), {"e": nome}).all()
    for (wid,) in rows:
        s.execute(text("INSERT INTO core.webhook_entrega (webhook_id, evento_tipo, payload) VALUES (:w, :t, CAST(:p AS JSONB))"),
                  {"w": wid, "t": nome, "p": json.dumps(corpo, default=str)})
    return len(rows)


def entregar_pendentes(s: Session, enviar: Callable[[str, bytes, dict], int], limite: int = 50) -> dict:
    """`enviar(url, corpo, headers) -> status HTTP` (injetável: httpx em produção, fake nos testes). Backoff: 30 s · 2^tentativa."""
    ok = falhas = 0
    rows = s.execute(text(
        "SELECT e.id, e.payload, e.tentativas, w.url, w.segredo FROM core.webhook_entrega e JOIN core.webhook w ON w.id = e.webhook_id "
        "WHERE e.status = 'pendente' AND e.proxima_tentativa <= now() AND w.ativo ORDER BY e.id LIMIT :l FOR UPDATE OF e SKIP LOCKED"), {"l": limite}).all()
    for id_, payload, tent, url, segredo in rows:
        corpo = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode()
        headers = {"Content-Type": "application/json", "X-PCP-Signature": assinatura(segredo, corpo), "X-PCP-Evento": payload.get("evento", ""), "X-PCP-Entrega": str(id_)}
        try:
            status = enviar(url, corpo, headers)
            erro = None if 200 <= status < 300 else f"HTTP {status}"
        except Exception as e:  # noqa: BLE001
            status, erro = None, f"{type(e).__name__}: {e}"
        if erro is None:
            s.execute(text("UPDATE core.webhook_entrega SET status='enviado', enviado_em=now(), tentativas=:t, http_status=:h, ultimo_erro=NULL WHERE id=:i"),
                      {"t": tent + 1, "h": status, "i": id_})
            ok += 1
        else:
            esgotou = tent + 1 >= MAX_TENTATIVAS
            prox = datetime.now(timezone.utc) + timedelta(seconds=BACKOFF_BASE_S * 2 ** tent)
            s.execute(text("UPDATE core.webhook_entrega SET status=:st, tentativas=:t, http_status=:h, ultimo_erro=:e, proxima_tentativa=:p WHERE id=:i"),
                      {"st": "falhou" if esgotou else "pendente", "t": tent + 1, "h": status, "e": erro, "p": prox, "i": id_})
            falhas += 1
    return {"enviados": ok, "falhas": falhas}


def listar_entregas(s: Session, webhook_id: Optional[int] = None, limite: int = 100) -> list[dict]:
    q = ("SELECT id, webhook_id, evento_tipo, status, tentativas, http_status, ultimo_erro, criado_em, enviado_em FROM core.webhook_entrega "
         + ("WHERE webhook_id = :w " if webhook_id else "") + "ORDER BY id DESC LIMIT :l")
    return [dict(zip(("id", "webhook_id", "evento", "status", "tentativas", "http_status", "erro", "criado_em", "enviado_em"), r))
            for r in s.execute(text(q), {"w": webhook_id, "l": limite}).all()]


def enviar_http(url: str, corpo: bytes, headers: dict) -> int:
    import httpx
    return httpx.post(url, content=corpo, headers=headers, timeout=10).status_code


def registrar_reacoes() -> None:
    """Assina o barramento inteiro (a classe-base `Evento`) para enfileirar webhooks."""
    from api.domains.nucleo.db import sessao
    from api.domains.nucleo.eventos import bus
    if getattr(registrar_reacoes, "_ok", False):
        return

    def _h(ev: Evento) -> None:
        with sessao() as s:
            enfileirar(s, ev)
    bus.assinar(Evento, _h)
    registrar_reacoes._ok = True  # type: ignore[attr-defined]
