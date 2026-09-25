from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.nucleo import auditoria
from api.domains.nucleo.db import SessaoDB
from api.domains.nucleo.tipos import Num
from api.domains.pcp import agenda as ag, agenda_service as ags, legado, mrp_service as mrp, service as ops
from api.domains.pcp.models import STATUS_ABERTOS, OrdemProducao
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/pcp", tags=["pcp"])
_ver = [Depends(exige_permissao("pcp:ver"))]
_ger = Depends(exige_permissao("pcp:gerenciar"))


class _Saida(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OperacaoOut(_Saida):
    id: int
    sequencia: int
    centro_trabalho_id: int
    descricao: str
    quantidade_boa: Num
    quantidade_refugo: Num
    fator_item: Num
    medida_boa: Num
    medida_refugo: Num
    status: str
    inicio_planejado: Optional[datetime]
    fim_planejado: Optional[datetime]


class OrdemOut(_Saida):
    id: int
    numero: str
    item_id: int
    quantidade: Num
    quantidade_produzida: Num
    quantidade_refugo: Num
    status: str
    prioridade: int
    origem: str
    pedido_venda_id: Optional[int]
    necessario_em: Optional[date]
    inicio_planejado: Optional[datetime]
    fim_planejado: Optional[datetime]
    id_ordem_legado: Optional[int]
    operacoes: list[OperacaoOut]


class OrdemIn(BaseModel):
    item_id: int
    quantidade: Num = Field(ge=Decimal("0.0001"))
    necessario_em: Optional[date] = None
    prioridade: int = 0
    pedido_venda_id: Optional[int] = None
    observacoes: Optional[str] = None


class ApontamentoIn(BaseModel):
    sequencia: int
    quantidade_boa: Num = Field(default=Decimal(0), ge=0)
    quantidade_refugo: Num = Field(default=Decimal(0), ge=0)
    observacao: Optional[str] = None
    # em que grandeza vieram as quantidades: "maquina" (padrão — a unidade de saída do centro: m, kg, m², peça…) ou "item"
    unidade: Literal["maquina", "item"] = "maquina"


class MrpIn(BaseModel):
    horizonte_dias: int = Field(default=90, ge=1, le=730)


class ConverterIn(BaseModel):
    fornecedor_id: Optional[int] = None
    preco_unitario: Optional[Num] = Field(default=None, ge=0)


class AgendaIn(BaseModel):
    regra: str = Field(default="edd", pattern="^(edd|prioridade|spt)$")
    a_partir_de: Optional[datetime] = None
    incluir_planejadas: bool = True
    centros_parados: dict[int, list[date]] = Field(default_factory=dict)
    prioridade_override: dict[int, int] = Field(default_factory=dict)
    excluir: list[int] = Field(default_factory=list)


def _kw(b: AgendaIn) -> dict:
    return dict(regra=b.regra, a_partir_de=b.a_partir_de, incluir_planejadas=b.incluir_planejadas, centros_parados=b.centros_parados or None,
                prioridade_override=b.prioridade_override or None, excluir=tuple(b.excluir))


# ── Ordens de produção ────────────────────────────────────────────────────────
@router.get("/ordens", response_model=list[OrdemOut], dependencies=_ver)
def listar(status: Optional[str] = None, item_id: Optional[int] = None, abertas: bool = False, limit: int = Query(200, le=1000),
           offset: int = 0, s: Session = SessaoDB):
    return ops.listar(s, status=status, item_id=item_id, abertas=abertas, limit=limit, offset=offset)


@router.get("/ordens/{id}", response_model=OrdemOut, dependencies=_ver)
def obter(id: int, s: Session = SessaoDB):
    return ops.obter(s, id)


@router.post("/ordens", response_model=OrdemOut, status_code=201)
def criar(body: OrdemIn, s: Session = SessaoDB, u=_ger):
    o = ops.criar(s, **body.model_dump())
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="ordem_producao", entidade_id=o.id, detalhes={"numero": o.numero})
    return o


@router.post("/ordens/{id}/firmar", response_model=OrdemOut)
def firmar(id: int, s: Session = SessaoDB, u=_ger):
    o = ops.firmar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="firmar", entidade="ordem_producao", entidade_id=id)
    return o


@router.post("/ordens/{id}/liberar")
def liberar(id: int, s: Session = SessaoDB, u=_ger):
    o, faltas = ops.liberar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="liberar", entidade="ordem_producao", entidade_id=id, detalhes={"faltas": faltas})
    return {"ordem": OrdemOut.model_validate(o), "faltas_de_material": faltas}


@router.post("/ordens/{id}/apontar", status_code=201)
def apontar(id: int, body: ApontamentoIn, s: Session = SessaoDB, u=_ger):
    ap = ops.apontar(s, id, body.sequencia, body.quantidade_boa, body.quantidade_refugo, usuario=u["tx_name"], observacao=body.observacao,
                     unidade=body.unidade)
    return {"apontamento_id": ap.id, "ordem": OrdemOut.model_validate(ops.obter(s, id)),
            "apontado": {"unidade_medida": ap.unidade_medida, "medida_boa": ap.medida_boa, "medida_refugo": ap.medida_refugo,
                         "item_boa": ap.quantidade_boa, "item_refugo": ap.quantidade_refugo}}


@router.post("/ordens/{id}/encerrar", response_model=OrdemOut)
def encerrar(id: int, s: Session = SessaoDB, u=_ger):
    o = ops.encerrar(s, id, usuario=u["tx_name"])
    auditoria.registrar(s, usuario=u["tx_name"], acao="encerrar", entidade="ordem_producao", entidade_id=id)
    return o


@router.post("/ordens/{id}/cancelar", response_model=OrdemOut)
def cancelar(id: int, s: Session = SessaoDB, u=_ger):
    o = ops.cancelar(s, id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="cancelar", entidade="ordem_producao", entidade_id=id)
    return o


# ── MRP ───────────────────────────────────────────────────────────────────────
@router.post("/mrp/executar")
def mrp_executar(body: MrpIn, s: Session = SessaoDB, u=_ger):
    ex, sugs, res = mrp.executar(s, horizonte_dias=body.horizonte_dias, usuario=u["tx_name"])
    auditoria.registrar(s, usuario=u["tx_name"], acao="mrp:executar", entidade="mrp_execucao", entidade_id=ex.id, detalhes=ex.resumo)
    return {"execucao_id": ex.id, "resumo": ex.resumo, "sugestoes": [_sug(x) for x in sugs]}


def _sug(x) -> dict:
    return {"id": x.id, "item_id": x.item_id, "tipo": x.tipo, "quantidade": float(x.quantidade), "liberar_em": x.liberar_em,
            "necessario_em": x.necessario_em, "atrasada": x.atrasada, "status": x.status, "documento_id": x.documento_id,
            "origens": (x.detalhes or {}).get("origens", [])}


@router.get("/mrp/sugestoes", dependencies=_ver)
def mrp_sugestoes(status: Optional[str] = "sugerida", tipo: Optional[str] = Query(None, pattern="^(producao|compra)$"), s: Session = SessaoDB):
    return [_sug(x) for x in mrp.listar_sugestoes(s, status=status, tipo=tipo)]


@router.post("/mrp/sugestoes/{id}/converter")
def mrp_converter(id: int, body: ConverterIn, s: Session = SessaoDB, u=_ger):
    r = mrp.converter(s, id, fornecedor_id=body.fornecedor_id, preco_unitario=body.preco_unitario)
    auditoria.registrar(s, usuario=u["tx_name"], acao="mrp:converter", entidade="mrp_sugestao", entidade_id=id, detalhes=r)
    return r


@router.post("/mrp/sugestoes/{id}/descartar")
def mrp_descartar(id: int, s: Session = SessaoDB, u=_ger):
    return _sug(mrp.descartar(s, id))


# ── Programação ───────────────────────────────────────────────────────────────
@router.post("/agenda/reprogramar")
def reprogramar(body: AgendaIn, s: Session = SessaoDB, u=_ger):
    r = ags.reprogramar(s, **_kw(body))
    auditoria.registrar(s, usuario=u["tx_name"], acao="agenda:reprogramar", detalhes={"regra": body.regra, "atrasos": len(r["atrasos"])})
    return r


@router.post("/agenda/simular", dependencies=_ver)
def simular(body: AgendaIn, s: Session = SessaoDB):
    res, agenda = ags.simular(s, **_kw(body))
    return {"atrasos": res.atrasos,
            "janelas": [{"ordem_id": j.ordem_id, "sequencia": j.sequencia, "centro_id": j.centro_id, "inicio": j.inicio, "fim": j.fim,
                         "horas": float(j.horas)} for j in res.janelas],
            "carga": [{**l, "horas": float(l["horas"]), "capacidade": float(l["capacidade"]), "utilizacao_pct": float(l["utilizacao_pct"])}
                      for l in ag.carga_por_centro(agenda, date.min, date.max)]}


@router.get("/agenda/gantt", dependencies=_ver)
def gantt(s: Session = SessaoDB):
    """Janelas já gravadas (reprogramar) das OPs abertas, prontas para o Gantt."""
    linhas = []
    for o in s.scalars(select(OrdemProducao).where(OrdemProducao.status.in_(STATUS_ABERTOS))):
        for op in o.operacoes:
            if op.inicio_planejado:
                linhas.append({"ordem_id": o.id, "numero": o.numero, "item_id": o.item_id, "status": o.status, "sequencia": op.sequencia,
                               "centro_id": op.centro_trabalho_id, "inicio": op.inicio_planejado, "fim": op.fim_planejado,
                               "necessario_em": o.necessario_em, "prioridade": o.prioridade})
    return sorted(linhas, key=lambda x: (x["centro_id"], x["inicio"]))


@router.get("/agenda/carga", dependencies=_ver)
def carga(desde: date, ate: date, s: Session = SessaoDB):
    return [{**l, "horas": float(l["horas"]), "capacidade": float(l["capacidade"]), "utilizacao_pct": float(l["utilizacao_pct"])}
            for l in ags.carga(s, desde, ate)]


@router.get("/promessa", dependencies=_ver)
def promessa(item_id: int, quantidade: Decimal = Query(gt=0), s: Session = SessaoDB):
    return ags.promessa_entrega(s, item_id, quantidade)


@router.post("/mes/sincronizar")
def sincronizar_mes(s: Session = SessaoDB, u=_ger):
    """Força a leitura dos contadores do chão de fábrica (também roda sozinha em segundo plano)."""
    return {"apontados": legado.sincronizar_producao(s)}
