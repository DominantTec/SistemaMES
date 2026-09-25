from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.domains.nucleo.db import get_db
from api.domains.nucleo.tipos import Num
from api.domains.qualidade import service as svc
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/qualidade", tags=["qualidade"])
_ver = [Depends(exige_permissao("qualidade:ver"))]
_ger = Depends(exige_permissao("qualidade:gerenciar"))


class CaracIn(BaseModel):
    nome: str = Field(min_length=1)
    tipo: Literal["variavel", "atributo"] = "variavel"
    unidade: Optional[str] = None
    lie: Optional[Num] = None
    lse: Optional[Num] = None
    alvo: Optional[Num] = None


class PlanoIn(BaseModel):
    item_id: int
    nome: str = Field(min_length=2)
    caracteristicas: list[CaracIn] = Field(min_length=1)


class CaracOut(CaracIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class PlanoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    item_id: int
    nome: str
    caracteristicas: list[CaracOut]


class InspecaoIn(BaseModel):
    plano_id: int
    medicoes: dict[int, Num] = Field(description="{id da característica: valor}. Atributo: 1 = conforme, 0 = não conforme")
    ordem_id: Optional[int] = None
    lote_id: Optional[int] = None
    observacao: Optional[str] = None


class NcIn(BaseModel):
    descricao: str = Field(min_length=5)
    item_id: Optional[int] = None
    ordem_id: Optional[int] = None
    lote_id: Optional[int] = None
    quantidade: Num = Field(default=Decimal(0), ge=0)


class NcTratarIn(BaseModel):
    status: Literal["em_analise", "fechada"]
    disposicao: Optional[str] = None
    causa: Optional[str] = None
    acao_corretiva: Optional[str] = None


class LiberarLoteIn(BaseModel):
    justificativa: str = Field(min_length=10)


def _insp(i) -> dict:
    return {"id": i.id, "plano_id": i.plano_id, "item_id": i.item_id, "ordem_id": i.ordem_id, "lote_id": i.lote_id, "ocorrido_em": i.ocorrido_em,
            "inspetor": i.inspetor, "resultado": i.resultado, "observacao": i.observacao,
            "medicoes": [{"carac_id": m.carac_id, "valor": float(m.valor), "conforme": m.conforme} for m in i.medicoes]}


def _nc(n) -> dict:
    return {"id": n.id, "item_id": n.item_id, "ordem_id": n.ordem_id, "lote_id": n.lote_id, "inspecao_id": n.inspecao_id, "descricao": n.descricao, "quantidade": float(n.quantidade),
            "disposicao": n.disposicao, "status": n.status, "causa": n.causa, "acao_corretiva": n.acao_corretiva, "aberta_por": n.aberta_por, "criado_em": n.criado_em, "fechado_em": n.fechado_em}


@router.get("/planos", response_model=list[PlanoOut], dependencies=_ver)
def planos(item_id: Optional[int] = None, s: Session = Depends(get_db)):
    return svc.listar_planos(s, item_id)


@router.post("/planos", response_model=PlanoOut, status_code=201)
def criar_plano(body: PlanoIn, s: Session = Depends(get_db), u=_ger):
    return svc.criar_plano(s, body.item_id, body.nome, [c.model_dump() for c in body.caracteristicas])


@router.get("/inspecoes", dependencies=_ver)
def inspecoes(item_id: Optional[int] = None, resultado: Optional[str] = Query(None, pattern="^(aprovado|reprovado)$"), limit: int = Query(100, le=500), s: Session = Depends(get_db)):
    return [_insp(i) for i in svc.listar_inspecoes(s, item_id=item_id, resultado=resultado, limit=limit)]


@router.post("/inspecoes", status_code=201)
def registrar(body: InspecaoIn, s: Session = Depends(get_db), u=Depends(exige_permissao("qualidade:gerenciar"))):
    return _insp(svc.registrar_inspecao(s, body.plano_id, dict(body.medicoes), inspetor=u["tx_name"], ordem_id=body.ordem_id, lote_id=body.lote_id, observacao=body.observacao))


@router.get("/inspecoes/{id}/laudo", dependencies=_ver)
def laudo(id: int, s: Session = Depends(get_db)):
    return svc.laudo(s, id)


@router.get("/cep/{carac_id}", dependencies=_ver)
def cep(carac_id: int, ultimas: int = Query(60, ge=5, le=500), s: Session = Depends(get_db)):
    return svc.cep(s, carac_id, ultimas)


@router.get("/indicadores", dependencies=_ver)
def indicadores(s: Session = Depends(get_db)):
    return svc.indicadores(s)


@router.get("/nao-conformidades", dependencies=_ver)
def ncs(status: Optional[str] = None, s: Session = Depends(get_db)):
    return [_nc(n) for n in svc.listar_ncs(s, status)]


@router.post("/nao-conformidades", status_code=201)
def abrir_nc(body: NcIn, s: Session = Depends(get_db), u=_ger):
    return _nc(svc.abrir_nc(s, usuario=u["tx_name"], **body.model_dump()))


@router.post("/nao-conformidades/{id}/tratar")
def tratar_nc(id: int, body: NcTratarIn, s: Session = Depends(get_db), u=_ger):
    return _nc(svc.tratar_nc(s, id, **body.model_dump()))


@router.post("/lotes/{lote_id}/liberar")
def liberar_lote(lote_id: int, body: LiberarLoteIn, s: Session = Depends(get_db), u=Depends(exige_permissao("qualidade:liberar"))):
    l = svc.liberar_lote(s, lote_id, usuario=u["tx_name"], justificativa=body.justificativa)
    return {"id": l.id, "status": l.status}
