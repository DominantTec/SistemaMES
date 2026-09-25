from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.ia import acoes, ferramentas as ftools, llm, runtime, analise_service
from api.domains.ia.models import NIVEIS, Acao, ConfigAgente, Conversa, Licao
from api.domains.nucleo import auditoria
from api.domains.nucleo.db import get_db
from api.modules import registry
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/ia", tags=["ia"])
_ver = Depends(exige_permissao("ia:ver"))
_ger = Depends(exige_permissao("ia:gerenciar"))


def _permissoes(u) -> frozenset[str]:
    return registry.permissoes_do_papel(u["tx_role"])


def _provedor() -> llm.ProvedorLLM:
    p = llm.provedor_padrao()
    if p is None:
        raise HTTPException(503, "IA indisponível: defina ANTHROPIC_API_KEY no servidor (ou remova IA_PROVEDOR=desligado).")
    return p


class ConversaIn(BaseModel):
    agente: str = "copiloto"
    titulo: Optional[str] = None


class MensagemIn(BaseModel):
    texto: str = Field(min_length=1, max_length=4000)


class ConfigIn(BaseModel):
    nivel: Optional[int] = Field(default=None, ge=0, le=3)
    limites: Optional[dict[str, Any]] = None


class CicloIn(BaseModel):
    machine_id: int
    horas: float = Field(default=24, gt=0, le=720)
    descanso_min: Optional[float] = Field(default=None, gt=0)


def _acao(a: Acao) -> dict:
    t = acoes.TIPOS.get(a.tipo)
    return {"id": a.id, "agente": a.agente, "tipo": a.tipo, "descricao_tipo": t.descricao if t else None, "parametros": a.parametros,
            "justificativa": a.justificativa, "previa": a.previa, "risco": a.risco, "status": a.status, "proposta_em": a.proposta_em,
            "decidida_por": a.decidida_por, "decidida_em": a.decidida_em, "automatica": a.automatica, "resultado": a.resultado,
            "permissao_para_aprovar": t.permissao if t else None, "conversa_id": a.conversa_id}


@router.get("/status", dependencies=[_ver])
def status():
    p = llm.provedor_padrao()
    return {"llm_disponivel": p is not None, "modelo": getattr(p, "modelo", None), "niveis": NIVEIS}


@router.get("/agentes", dependencies=[_ver])
def agentes(s: Session = Depends(get_db)):
    return [{"agente": c.agente, "descricao": c.descricao, "nivel": c.nivel_autonomia, "nivel_descricao": NIVEIS[c.nivel_autonomia],
             "limites": c.limites, "atualizado_por": c.atualizado_por} for c in s.scalars(select(ConfigAgente).order_by(ConfigAgente.agente))]


@router.put("/agentes/{agente}")
def configurar(agente: str, body: ConfigIn, s: Session = Depends(get_db), u=_ger):
    c = acoes.configurar(s, agente, nivel=body.nivel, limites=body.limites, usuario=u["tx_name"])
    return {"agente": c.agente, "nivel": c.nivel_autonomia, "limites": c.limites}


@router.post("/conversas", status_code=201)
def criar_conversa(body: ConversaIn, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    c = runtime.nova_conversa(s, usuario=u["tx_name"], agente=body.agente, titulo=body.titulo)
    return {"id": c.id, "agente": c.agente, "titulo": c.titulo}


@router.get("/conversas")
def listar_conversas(s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    cs = s.scalars(select(Conversa).where(Conversa.usuario == u["tx_name"]).order_by(Conversa.atualizado_em.desc()).limit(50))
    return [{"id": c.id, "agente": c.agente, "titulo": c.titulo, "atualizado_em": c.atualizado_em} for c in cs]


def _minha(s: Session, id_: int, u) -> Conversa:
    c = s.get(Conversa, id_)
    if c is None or c.usuario != u["tx_name"]:
        raise HTTPException(404, "Conversa não encontrada")
    return c


@router.get("/conversas/{id}/mensagens")
def mensagens(id: int, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    c = _minha(s, id, u)
    return [{"id": m.id, "papel": m.papel, "conteudo": m.conteudo, "ferramentas": m.ferramentas, "uso": m.uso, "criado_em": m.criado_em} for m in c.mensagens]


@router.post("/conversas/{id}/mensagens")
def perguntar(id: int, body: MensagemIn, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    c = _minha(s, id, u)
    try:
        r = runtime.responder(s, _provedor(), c, body.texto, papel=u["tx_role"], permissoes=_permissoes(u))
    except llm.LLMIndisponivel as e:
        raise HTTPException(503, str(e)) from e
    return {"resposta": r.resposta, "ferramentas": r.ferramentas, "acoes_propostas": r.acoes, "uso": r.uso, "parada": r.parada}


@router.get("/acoes", dependencies=[_ver])
def listar_acoes(status: Optional[str] = None, agente: Optional[str] = None, limit: int = Query(100, le=300), s: Session = Depends(get_db)):
    acoes.expirar_antigas(s)
    return [_acao(a) for a in acoes.listar(s, status=status, agente=agente, limit=limit)]


@router.post("/acoes/{id}/aprovar")
def aprovar(id: int, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    return _acao(acoes.decidir(s, id, aprovar=True, usuario=u["tx_name"], permissoes=_permissoes(u)))


@router.post("/acoes/{id}/rejeitar")
def rejeitar(id: int, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    return _acao(acoes.decidir(s, id, aprovar=False, usuario=u["tx_name"], permissoes=_permissoes(u)))


@router.get("/licoes", dependencies=[_ver])
def licoes(status: Optional[str] = None, s: Session = Depends(get_db)):
    stmt = select(Licao).order_by(Licao.id.desc()).limit(100)
    if status:
        stmt = stmt.where(Licao.status == status)
    return [{"id": l.id, "agente": l.agente, "texto": l.texto, "evidencia": l.evidencia, "status": l.status, "decidida_por": l.decidida_por} for l in s.scalars(stmt)]


@router.post("/licoes/{id}/{decisao}")
def decidir_licao(id: int, decisao: str, s: Session = Depends(get_db), u=_ger):
    if decisao not in ("aprovar", "rejeitar"):
        raise HTTPException(404)
    l = s.get(Licao, id)
    if l is None:
        raise HTTPException(404, "Lição não encontrada")
    l.status, l.decidida_por = ("aprovada" if decisao == "aprovar" else "rejeitada"), u["tx_name"]
    auditoria.registrar(s, usuario=u["tx_name"], acao=f"ia:licao_{l.status}", entidade="ia_licao", entidade_id=id)
    return {"id": l.id, "status": l.status}


@router.post("/analises/ciclo", dependencies=[Depends(exige_permissao("twin:ver"))])
def analise_ciclo(body: CicloIn, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    """Análise de ciclo de trabalho SEM LLM (determinística) — o mesmo cálculo que o agente usa."""
    ctx = ftools.Contexto(usuario=u["tx_name"], papel=u["tx_role"], agente="processo", permissoes=_permissoes(u))
    try:
        return ftools.analisar_ciclo_operacao(s, body.model_dump(exclude_none=True), ctx)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/episodios/{machine_id}/sincronizar")
def sincronizar_episodios(machine_id: int, horas: float = Query(24, gt=0, le=720), s: Session = Depends(get_db), u=_ger):
    return analise_service.sincronizar_episodios(s, machine_id, horas)


@router.get("/episodios/{machine_id}", dependencies=[_ver])
def episodios(machine_id: int, s: Session = Depends(get_db)):
    return analise_service.listar_episodios(s, machine_id)


@router.get("/briefing")
def briefing(narrativa: bool = False, s: Session = Depends(get_db), u=Depends(exige_permissao("ia:ver"))):
    """Briefing de turno. Sempre traz os DADOS (sem LLM); com `narrativa=true` e IA disponível, o Copiloto escreve o resumo executivo."""
    ctx = ftools.Contexto(usuario=u["tx_name"], papel=u["tx_role"], agente="copiloto", permissoes=_permissoes(u))
    dados_ = {}
    for nome in ("resumo_fabrica", "sugestoes_mrp"):
        f = ftools.FERRAMENTAS[nome]
        if f.permissao in ctx.permissoes:
            dados_[nome] = f.fn(s, {"limite": 10}, ctx)
    out: dict = {"dados": dados_, "narrativa": None}
    p = llm.provedor_padrao() if narrativa else None
    if p is not None:
        conv = runtime.nova_conversa(s, usuario=u["tx_name"], agente="copiloto", titulo="Briefing de turno")
        r = runtime.responder(s, p, conv, "Faça o briefing do turno: situação geral, riscos de prazo, faltas de material e o que exige decisão hoje. Máximo 10 linhas.",
                              papel=u["tx_role"], permissoes=_permissoes(u))
        out["narrativa"] = r.resposta
    return out
