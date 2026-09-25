from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.nucleo.db import get_db
from api.domains.pessoas import service as svc
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/pessoas", tags=["pessoas"])
_ver = [Depends(exige_permissao("pessoas:ver"))]
_ger = Depends(exige_permissao("pessoas:gerenciar"))


class ColaboradorIn(BaseModel):
    nome: str = Field(min_length=2)
    matricula: Optional[str] = None
    cargo: Optional[str] = None


class HabilidadeIn(BaseModel):
    nome: str = Field(min_length=2)
    descricao: Optional[str] = None


class AtribuirIn(BaseModel):
    colaborador_id: int
    habilidade_id: int
    nivel: int = Field(ge=1, le=4)
    validade: Optional[date] = None


class ExigirIn(BaseModel):
    centro_id: int
    habilidade_id: int
    nivel_minimo: int = Field(default=2, ge=1, le=4)


class EscalarIn(BaseModel):
    colaborador_id: int
    centro_id: int
    data: date
    turno: str = "dia"


@router.get("/colaboradores", dependencies=_ver)
def colaboradores(s: Session = Depends(get_db)):
    return [{"id": c.id, "nome": c.nome, "matricula": c.matricula, "cargo": c.cargo, "ativo": c.ativo} for c in s.scalars(select(svc.Colaborador).order_by(svc.Colaborador.nome))]


@router.post("/colaboradores", status_code=201)
def criar_colaborador(body: ColaboradorIn, s: Session = Depends(get_db), u=_ger):
    c = svc.criar_colaborador(s, body.nome, body.matricula, body.cargo)
    return {"id": c.id, "nome": c.nome}


@router.post("/habilidades", status_code=201)
def criar_habilidade(body: HabilidadeIn, s: Session = Depends(get_db), u=_ger):
    h = svc.criar_habilidade(s, body.nome, body.descricao)
    return {"id": h.id, "nome": h.nome}


@router.get("/matriz", dependencies=_ver)
def matriz(s: Session = Depends(get_db)):
    return svc.matriz(s)


@router.post("/atribuir")
def atribuir(body: AtribuirIn, s: Session = Depends(get_db), u=_ger):
    svc.atribuir(s, **body.model_dump())
    return {"ok": True}


@router.post("/requisitos")
def exigir(body: ExigirIn, s: Session = Depends(get_db), u=_ger):
    svc.exigir(s, **body.model_dump())
    return {"ok": True}


@router.get("/certificacoes", dependencies=_ver)
def certificacoes(dias: int = Query(60, ge=1, le=365), s: Session = Depends(get_db)):
    return svc.certificacoes_a_vencer(s, dias)


@router.post("/escala", status_code=201)
def escalar(body: EscalarIn, s: Session = Depends(get_db), u=_ger):
    svc.escalar(s, body.colaborador_id, body.centro_id, body.data, body.turno)
    return {"ok": True}


@router.get("/cobertura", dependencies=_ver)
def cobertura(data: date, turno: str = "dia", s: Session = Depends(get_db)):
    return svc.cobertura(s, data, turno)
