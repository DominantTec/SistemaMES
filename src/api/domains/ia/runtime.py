"""Laço do agente: pergunta → (modelo ⇄ ferramentas)* → resposta. Cada chamada de ferramenta passa por permissão, é
cronometrada, truncada e registrada no rastro da mensagem (auditável na tela)."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.ia import acoes, ferramentas as ftools
from api.domains.ia.llm import LLMIndisponivel, ProvedorLLM
from api.domains.ia.models import Conversa, Licao, Mensagem
from api.domains.nucleo.erros import NaoEncontrado, RegraViolada

MAX_ITERACOES = 12
MAX_CHARS_RESULTADO = 14000
HISTORICO = 24                       # mensagens anteriores enviadas ao modelo

PERSONAS = {
    "copiloto": "Você é o Copiloto da fábrica: responde perguntas cruzando produção, estoque, vendas, compras e máquinas.",
    "planejador": "Você é o Planejador: cuida de MRP, programação de capacidade, prazos e promessa de entrega, e propõe replanejamentos.",
    "processo": "Você é o Engenheiro de Processo: analisa parâmetros e histórico das máquinas, simula no gêmeo digital e propõe ajustes e ciclos de trabalho.",
    "manutencao": "Você é o agente de Manutenção: acompanha saúde dos equipamentos, tendências e riscos de falha, e propõe ordens de serviço.",
}

REGRAS = """Regras de trabalho (invioláveis):
- Toda afirmação numérica vem de uma FERRAMENTA. Não invente dados, ids, prazos nem números de documentos; se não conseguir obter, diga.
- Comece por `resumo_fabrica` em perguntas amplas; use as demais ferramentas para aprofundar e cite documentos (PV-000123, OP-000045) e números.
- Distinga fato (dado medido), estimativa (modelo/simulação) e hipótese. Correlação do histórico não é causalidade: valide no gêmeo digital antes de recomendar mudança de processo.
- Nunca recomende operar acima dos limites de segurança da máquina; a segurança real está no CLP e não depende de você.
- Para mudar algo no mundo (reprogramar, priorizar, converter sugestão, ajustar máquina, abrir OS) use `propor_acao` com justificativa completa. Você NÃO executa nada diretamente.
- Ao propor, primeiro simule o efeito (simular_agenda / simular_twin) e resuma o resultado esperado e o risco.
- Responda em português do Brasil, direto e curto: conclusão primeiro, depois evidências em poucos itens. Sem enrolação."""

DESCRICAO_NIVEL = {
    0: "DESLIGADO", 1: "SUGERE: você só recomenda no texto; não pode criar ações.",
    2: "APROVA-E-EXECUTA: suas ações ficam propostas até um humano com permissão aprovar.",
    3: "AUTÔNOMO EM FAIXA SEGURA: ações de baixo risco marcadas como automáticas executam sozinhas; o resto espera aprovação."}


@dataclass
class Resultado:
    conversa_id: int
    resposta: str
    ferramentas: list[dict] = field(default_factory=list)
    acoes: list[int] = field(default_factory=list)
    uso: dict = field(default_factory=dict)
    parada: str = "end_turn"


def _json(o) -> str:
    return json.dumps(o, ensure_ascii=False, default=lambda x: float(x) if isinstance(x, Decimal) else (x.isoformat() if hasattr(x, "isoformat") else str(x)))


def _sistema(s: Session, ctx: ftools.Contexto, agora: datetime) -> str:
    licoes = s.scalars(select(Licao).where(Licao.status == "aprovada", Licao.agente.in_((ctx.agente, "copiloto"))).order_by(Licao.id).limit(30)).all()
    bloco = ""
    if licoes:
        bloco = "\nLições aprendidas (aprovadas por gestores — trate como conhecimento da casa):\n" + "\n".join(f"- {l.texto}" for l in licoes)
    return (f"{PERSONAS.get(ctx.agente, PERSONAS['copiloto'])}\n\n{REGRAS}\n\n"
            f"Contexto: hoje é {agora:%d/%m/%Y} ({agora:%A}); usuário '{ctx.usuario}' (perfil {ctx.papel}). "
            f"Seu nível de autonomia: {ctx.nivel} — {DESCRICAO_NIVEL[ctx.nivel]}{bloco}")


def executar_ferramenta(s: Session, nome: str, entrada: dict, ctx: ftools.Contexto) -> tuple[dict, bool]:
    """Devolve (conteúdo do tool_result, erro?). Nunca levanta: erro de ferramenta vira resultado para o modelo se corrigir."""
    f = ftools.FERRAMENTAS.get(nome)
    if f is None or f not in ftools.disponiveis(ctx):
        return {"erro": f"Ferramenta '{nome}' indisponível para este usuário/agente"}, True
    try:
        with s.begin_nested():
            saida = f.fn(s, entrada or {}, ctx)
        return {"resultado": saida}, False
    except (RegraViolada, NaoEncontrado) as e:
        return {"erro": e.mensagem, **({"detalhes": e.detalhes} if e.detalhes else {})}, True
    except Exception as e:  # noqa: BLE001 — o modelo recebe o erro e decide o que fazer
        return {"erro": f"{type(e).__name__}: {e}"}, True


def nova_conversa(s: Session, *, usuario: str, agente: str, titulo: Optional[str] = None) -> Conversa:
    acoes.config(s, agente)                                              # valida
    c = Conversa(usuario=usuario, agente=agente, titulo=titulo)
    s.add(c)
    s.flush()
    return c


def responder(s: Session, provedor: ProvedorLLM, conversa: Conversa, pergunta: str, *, papel: str, permissoes: frozenset[str],
              agora: Optional[datetime] = None) -> Resultado:
    cfg = acoes.config(s, conversa.agente)
    if cfg.nivel_autonomia == 0:
        raise RegraViolada(f"O agente '{conversa.agente}' está desligado (nível 0)")
    ctx = ftools.Contexto(usuario=conversa.usuario, papel=papel, agente=conversa.agente, permissoes=permissoes,
                          nivel=cfg.nivel_autonomia, conversa_id=conversa.id, limites=cfg.limites or {})
    defs = [f.definicao() for f in ftools.disponiveis(ctx)]
    sistema = _sistema(s, ctx, agora or datetime.now())

    anteriores = s.scalars(select(Mensagem).where(Mensagem.conversa_id == conversa.id).order_by(Mensagem.id.desc()).limit(HISTORICO)).all()[::-1]
    msgs: list[dict] = [{"role": m.papel, "content": m.conteudo} for m in anteriores]
    msgs.append({"role": "user", "content": pergunta})
    s.add(Mensagem(conversa_id=conversa.id, papel="user", conteudo=pergunta))

    rastro, acoes_ids, uso_total, parada = [], [], {"entrada": 0, "saida": 0, "cache_leitura": 0, "cache_escrita": 0, "turnos": 0}, "end_turn"
    texto = ""
    for _ in range(MAX_ITERACOES):
        r = provedor.turno(sistema=sistema, mensagens=msgs, ferramentas=defs)
        uso_total["turnos"] += 1
        for k in ("entrada", "saida", "cache_leitura", "cache_escrita"):
            uso_total[k] += int(r.uso.get(k, 0) or 0)
        uso_total["modelo"] = r.uso.get("modelo", getattr(provedor, "modelo", ""))
        parada, texto = r.parada, r.texto
        if r.parada != "tool_use" or not r.chamadas:
            break
        msgs.append({"role": "assistant", "content": r.conteudo_bruto if r.conteudo_bruto is not None else
                     [{"type": "tool_use", "id": c.id, "name": c.nome, "input": c.entrada} for c in r.chamadas]})
        resultados = []
        for c in r.chamadas:                                             # todas as chamadas do turno, resultados numa única mensagem
            t0 = time.perf_counter()
            conteudo, erro = executar_ferramenta(s, c.nome, c.entrada, ctx)
            corpo = _json(conteudo)
            if len(corpo) > MAX_CHARS_RESULTADO:
                corpo = corpo[:MAX_CHARS_RESULTADO] + '… [truncado — refine a consulta com filtros/limite]'
            rastro.append({"ferramenta": c.nome, "entrada": c.entrada, "ms": round((time.perf_counter() - t0) * 1000), "erro": erro,
                           "resumo": (conteudo.get("erro") if erro else corpo[:240])})
            if c.nome == "propor_acao" and not erro:
                acoes_ids.append(conteudo["resultado"]["acao_id"])
            resultados.append({"type": "tool_result", "tool_use_id": c.id, "content": corpo, "is_error": erro})
        msgs.append({"role": "user", "content": resultados})
    else:
        texto = (texto or "") + "\n\n(Interrompi a investigação: muitas etapas. Peça para eu continuar de onde parei.)"
        parada = "max_iteracoes"

    if parada == "refusal":
        texto = texto or "Não posso ajudar com este pedido."
    elif parada == "max_tokens":
        texto = (texto or "") + "\n\n(Resposta cortada por limite de tamanho.)"
    s.add(Mensagem(conversa_id=conversa.id, papel="assistant", conteudo=texto or "(sem resposta)", ferramentas=rastro, uso=uso_total))
    conversa.atualizado_em = datetime.now().astimezone()
    if not conversa.titulo:
        conversa.titulo = pergunta.strip()[:80]
    s.flush()
    return Resultado(conversa.id, texto, rastro, acoes_ids, uso_total, parada)
