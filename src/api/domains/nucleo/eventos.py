"""Barramento de eventos interno.

Um domínio publica um fato consumado (`OPConcluida`); outros domínios reagem sem que o
publicador os conheça. É o que impede o acoplamento "uma ideia por cima da outra".

Nesta fase o barramento é síncrono e em memória. A tabela *outbox* (Fase 0, próximo passo)
entra como `Persistidor` para garantir entrega mesmo se o processo cair no meio.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

log = logging.getLogger("pcp.eventos")


_TIPOS: dict[str, type["Evento"]] = {}


@dataclass(frozen=True)
class Evento:
    """Base de todo evento de domínio. Subclasses são dataclasses imutáveis com o payload (só tipos JSON:
    int/str/float/bool/None/list/dict — datas como ISO string), para poderem ir à outbox e voltar."""
    ocorrido_em: datetime = field(default_factory=lambda: datetime.now(timezone.utc), kw_only=True)

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        _TIPOS[cls.nome()] = cls

    @classmethod
    def nome(cls) -> str:
        return f"{cls.__module__.rsplit('.', 1)[-1]}.{cls.__name__}"

    @property
    def chave(self) -> str:
        """Identificador estável do evento (tipo + conteúdo + instante) — usado por handlers para serem idempotentes na entrega
        'pelo menos uma vez' da outbox."""
        import hashlib
        import json
        base = json.dumps([self.nome(), self.para_dict(), int(self.ocorrido_em.timestamp() * 1_000_000)], sort_keys=True, default=str)
        return hashlib.sha1(base.encode()).hexdigest()

    def para_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("ocorrido_em", None)
        return d

    @classmethod
    def de_dict(cls, nome: str, payload: dict[str, Any], ocorrido_em: datetime) -> "Evento":
        tipo = _TIPOS[nome]
        return tipo(**payload, ocorrido_em=ocorrido_em)


Handler = Callable[[Any], None]


class Persistidor(Protocol):
    """Grava o evento antes de despachar (outbox). Opcional."""
    def gravar(self, evento: Evento) -> None: ...


class BarramentoEventos:
    def __init__(self, persistidor: Persistidor | None = None):
        self._handlers: dict[type[Evento], list[Handler]] = defaultdict(list)
        self._persistidor = persistidor

    def assinar(self, tipo: type[Evento], handler: Handler) -> Handler:
        self._handlers[tipo].append(handler)
        return handler

    def ao_receber(self, tipo: type[Evento]):
        """Decorator: `@bus.ao_receber(OPConcluida)`."""
        def deco(fn: Handler) -> Handler:
            return self.assinar(tipo, fn)
        return deco

    def publicar(self, evento: Evento) -> list[Exception]:
        """Grava (se houver persistidor) e despacha em seguida — uso simples/testes. Domínios com transação
        própria usam `outbox.registrar(sessao, evento)` e deixam o `outbox.processar` despachar."""
        if self._persistidor is not None:
            self._persistidor.gravar(evento)
        return self.despachar(evento)

    def despachar(self, evento: Evento) -> list[Exception]:
        """Chama os handlers do tipo exato e dos tipos-pai.

        Falha de um handler NUNCA impede os outros nem quem publicou: o erro é registrado e
        devolvido na lista (o chamador decide se importa). Com outbox, a falha vira retentativa.
        """
        erros: list[Exception] = []
        for tipo in type(evento).__mro__:
            for handler in self._handlers.get(tipo, ()):
                try:
                    handler(evento)
                except Exception as e:  # noqa: BLE001 — isolamento entre assinantes
                    log.exception("handler %s falhou em %s", getattr(handler, "__name__", handler),
                                  evento.nome())
                    erros.append(e)
        return erros

    def limpar(self) -> None:
        self._handlers.clear()


# Barramento do processo. Testes criam o próprio `BarramentoEventos()`.
bus = BarramentoEventos()
