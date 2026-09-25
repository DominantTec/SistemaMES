"""Provedor de LLM — interface pequena e trocável.

`ProvedorClaude` usa o SDK oficial da Anthropic (Messages API, tool use, prompt caching no system, adaptive thinking).
`ProvedorFake` executa roteiros pré-definidos: é o que os testes usam (e permite demo offline).
A escolha vem de `provedor_padrao()`; sem chave configurada devolve None e a API responde 503 com instrução clara.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol


@dataclass
class Chamada:
    id: str
    nome: str
    entrada: dict


@dataclass
class RespostaLLM:
    texto: str
    chamadas: list[Chamada] = field(default_factory=list)
    parada: str = "end_turn"            # end_turn | tool_use | max_tokens | refusal
    uso: dict = field(default_factory=dict)
    conteudo_bruto: Any = None          # blocos originais (thinking incluso) para reenviar no laço de ferramentas


class ProvedorLLM(Protocol):
    modelo: str

    def turno(self, *, sistema: str, mensagens: list[dict], ferramentas: list[dict], max_tokens: int = 16000) -> RespostaLLM: ...


class LLMIndisponivel(RuntimeError):
    pass


class ProvedorClaude:
    def __init__(self, modelo: Optional[str] = None, esforco: str = "medium", client: Any = None):
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise LLMIndisponivel("Pacote 'anthropic' não instalado") from e
        self._anthropic = anthropic
        self.client = client or anthropic.Anthropic()
        self.modelo = modelo or os.getenv("IA_MODELO", "claude-opus-5")
        self.esforco = os.getenv("IA_ESFORCO", esforco)

    def turno(self, *, sistema: str, mensagens: list[dict], ferramentas: list[dict], max_tokens: int = 16000) -> RespostaLLM:
        a = self._anthropic
        # `system` como bloco com cache_control: o prefixo (ferramentas + system) é estável entre turnos e conversas.
        kw: dict[str, Any] = dict(
            model=self.modelo, max_tokens=max_tokens,
            system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
            messages=mensagens, thinking={"type": "adaptive"},
            extra_body={"output_config": {"effort": self.esforco}})
        if ferramentas:
            kw["tools"] = ferramentas
        try:
            r = self.client.messages.create(**kw)
        except a.AuthenticationError as e:
            raise LLMIndisponivel("Chave da API da Anthropic inválida (ANTHROPIC_API_KEY)") from e
        except a.RateLimitError as e:
            raise LLMIndisponivel("Limite de uso da API atingido; tente novamente em instantes") from e
        except a.APIConnectionError as e:
            raise LLMIndisponivel("Sem conexão com a API da Anthropic") from e
        texto = "".join(b.text for b in r.content if b.type == "text")
        chamadas = [Chamada(b.id, b.name, dict(b.input)) for b in r.content if b.type == "tool_use"]
        u = r.usage
        return RespostaLLM(texto, chamadas, r.stop_reason or "end_turn",
                           {"entrada": u.input_tokens, "saida": u.output_tokens, "cache_leitura": getattr(u, "cache_read_input_tokens", 0),
                            "cache_escrita": getattr(u, "cache_creation_input_tokens", 0), "modelo": self.modelo},
                           conteudo_bruto=r.content)


class ProvedorFake:
    """Roteiro: lista de `RespostaLLM` devolvidas em ordem; guarda as chamadas recebidas em `recebido` (para asserts)."""
    modelo = "fake"

    def __init__(self, roteiro: list[RespostaLLM]):
        self.roteiro = list(roteiro)
        self.recebido: list[dict] = []

    def turno(self, *, sistema: str, mensagens: list[dict], ferramentas: list[dict], max_tokens: int = 16000) -> RespostaLLM:
        self.recebido.append({"sistema": sistema, "mensagens": [dict(m) for m in mensagens], "ferramentas": [f["name"] for f in ferramentas]})
        if not self.roteiro:
            return RespostaLLM("(roteiro do fake esgotado)")
        return self.roteiro.pop(0)


def provedor_padrao() -> Optional[ProvedorLLM]:
    if os.getenv("IA_PROVEDOR", "").lower() == "desligado":
        return None
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return ProvedorClaude()
    return None
