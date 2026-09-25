from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.ativos import service as svc
from api.domains.cadastros.models import CentroTrabalho
from api.domains.nucleo.db import get_db
from api.domains.nucleo.tipos import Num
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/ativos", tags=["ativos"])
_ver = [Depends(exige_permissao("ativos:ver"))]
_ger = Depends(exige_permissao("ativos:gerenciar"))


class PlanoIn(BaseModel):
    centro_id: int
    nome: str = Field(min_length=2)
    periodicidade_dias: Optional[int] = Field(default=None, gt=0)
    periodicidade_horas: Optional[Num] = Field(default=None, gt=0)
    ultima_execucao: Optional[date] = None
    instrucoes: Optional[str] = None


class ExecucaoIn(BaseModel):
    data: Optional[date] = None
    observacao: Optional[str] = None


@router.get("/preventivas", dependencies=_ver)
def preventivas(s: Session = Depends(get_db)):
    nomes = {c.id: c.nome for c in s.scalars(select(CentroTrabalho))}
    return [{"plano_id": x.plano.id, "centro_id": x.plano.centro_id, "centro": nomes.get(x.plano.centro_id), "nome": x.plano.nome,
             "periodicidade_dias": x.plano.periodicidade_dias, "periodicidade_horas": None if x.plano.periodicidade_horas is None else float(x.plano.periodicidade_horas),
             "ultima_execucao": x.plano.ultima_execucao, "dias_desde": x.dias_desde, "horas_desde": round(x.horas_desde, 1),
             "percentual": round(x.percentual, 1), "status": x.status, "instrucoes": x.plano.instrucoes} for x in svc.situacao(s)]


@router.post("/preventivas", status_code=201)
def criar(body: PlanoIn, s: Session = Depends(get_db), u=_ger):
    p = svc.criar_plano(s, **body.model_dump())
    return {"id": p.id}


@router.post("/preventivas/{id}/executar")
def executar(id: int, body: ExecucaoIn, s: Session = Depends(get_db), u=_ger):
    p = svc.registrar_execucao(s, id, data=body.data, executor=u["tx_name"], observacao=body.observacao)
    return {"id": p.id, "ultima_execucao": p.ultima_execucao}


@router.get("/confiabilidade/{id_ihm}", dependencies=_ver)
def confiabilidade(id_ihm: int, dias: int = Query(90, ge=7, le=730), s: Session = Depends(get_db)):
    return svc.confiabilidade(s, id_ihm, dias=dias)
