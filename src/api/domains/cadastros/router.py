from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.domains.cadastros import service as svc
from api.domains.cadastros.schemas import (BomIn, BomOut, CentroIn, CentroOut, ExplosaoLinha, ExplosaoOut, ItemIn,
                                           ItemOut, PessoaIn, PessoaOut, RoteiroIn, RoteiroOut)
from api.domains.nucleo import auditoria
from api.domains.nucleo.db import get_db
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/cadastros", tags=["cadastros"])
_ver = [Depends(exige_permissao("cadastros:ver"))]
_ger = Depends(exige_permissao("cadastros:gerenciar"))


# ── Pessoas ───────────────────────────────────────────────────────────────────
@router.get("/pessoas", response_model=list[PessoaOut], dependencies=_ver)
def listar_pessoas(q: Optional[str] = None, papel: Optional[str] = Query(None, pattern="^(cliente|fornecedor)$"),
                   ativo: Optional[bool] = True, limit: int = Query(100, le=500), offset: int = 0, s: Session = Depends(get_db)):
    return svc.listar_pessoas(s, q=q, papel=papel, ativo=ativo, limit=limit, offset=offset)


@router.get("/pessoas/{id}", response_model=PessoaOut, dependencies=_ver)
def obter_pessoa(id: int, s: Session = Depends(get_db)):
    return svc.obter_pessoa(s, id)


@router.post("/pessoas", response_model=PessoaOut, status_code=201)
def criar_pessoa(body: PessoaIn, s: Session = Depends(get_db), u=_ger):
    p = svc.criar_pessoa(s, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="pessoa", entidade_id=p.id)
    return p


@router.put("/pessoas/{id}", response_model=PessoaOut)
def atualizar_pessoa(id: int, body: PessoaIn, s: Session = Depends(get_db), u=_ger):
    p = svc.atualizar_pessoa(s, id, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="atualizar", entidade="pessoa", entidade_id=id)
    return p


# ── Itens ─────────────────────────────────────────────────────────────────────
@router.get("/unidades", dependencies=_ver)
def listar_unidades(s: Session = Depends(get_db)):
    return [{"codigo": u.codigo, "descricao": u.descricao} for u in svc.listar_unidades(s)]


@router.get("/itens", response_model=list[ItemOut], dependencies=_ver)
def listar_itens(q: Optional[str] = None, tipo: Optional[str] = None, ativo: Optional[bool] = True,
                 limit: int = Query(100, le=500), offset: int = 0, s: Session = Depends(get_db)):
    return svc.listar_itens(s, q=q, tipo=tipo, ativo=ativo, limit=limit, offset=offset)


@router.get("/itens/{id}", response_model=ItemOut, dependencies=_ver)
def obter_item(id: int, s: Session = Depends(get_db)):
    return svc.obter_item(s, id)


@router.post("/itens", response_model=ItemOut, status_code=201)
def criar_item(body: ItemIn, s: Session = Depends(get_db), u=_ger):
    it = svc.criar_item(s, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="item", entidade_id=it.id, detalhes={"codigo": it.codigo})
    return it


@router.put("/itens/{id}", response_model=ItemOut)
def atualizar_item(id: int, body: ItemIn, s: Session = Depends(get_db), u=_ger):
    it = svc.atualizar_item(s, id, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="atualizar", entidade="item", entidade_id=id)
    return it


# ── BOM ───────────────────────────────────────────────────────────────────────
@router.get("/itens/{id}/bom", response_model=list[BomOut], dependencies=_ver)
def listar_boms(id: int, s: Session = Depends(get_db)):
    return svc.listar_boms(s, id)


@router.post("/itens/{id}/bom", response_model=BomOut, status_code=201)
def criar_bom(id: int, body: BomIn, s: Session = Depends(get_db), u=_ger):
    b = svc.criar_bom(s, id, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="bom", entidade_id=b.id, detalhes={"item_id": id, "revisao": b.revisao})
    return b


@router.post("/bom/{bom_id}/publicar", response_model=BomOut)
def publicar_bom(bom_id: int, s: Session = Depends(get_db), u=_ger):
    b = svc.publicar_bom(s, bom_id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="publicar", entidade="bom", entidade_id=bom_id)
    return b


@router.get("/itens/{id}/explosao", response_model=ExplosaoOut, dependencies=_ver)
def explosao(id: int, quantidade: Decimal = Query(Decimal(1), gt=0), s: Session = Depends(get_db)):
    exp, itens = svc.explodir_item(s, id, quantidade)
    linhas = [ExplosaoLinha(item_id=n.item_id, codigo=itens[n.item_id].codigo, descricao=itens[n.item_id].descricao,
                            unidade=itens[n.item_id].unidade, nivel=n.nivel, pai_id=n.pai_id, quantidade=n.quantidade)
              for n in exp.itens]
    return ExplosaoOut(item_id=id, quantidade=quantidade, itens=linhas, consolidado=exp.consolidada())


@router.get("/itens/{id}/custo", dependencies=_ver)
def custo(id: int, s: Session = Depends(get_db)):
    return {"item_id": id, "custo_material_unitario": svc.custo_unitario(s, id)}


# ── Centros de trabalho e roteiros ────────────────────────────────────────────
@router.get("/centros", response_model=list[CentroOut], dependencies=_ver)
def listar_centros(ativo: Optional[bool] = True, s: Session = Depends(get_db)):
    return svc.listar_centros(s, ativo)


@router.post("/centros", response_model=CentroOut, status_code=201)
def criar_centro(body: CentroIn, s: Session = Depends(get_db), u=_ger):
    c = svc.criar_centro(s, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="centro_trabalho", entidade_id=c.id)
    return c


@router.put("/centros/{id}", response_model=CentroOut)
def atualizar_centro(id: int, body: CentroIn, s: Session = Depends(get_db), u=_ger):
    c = svc.atualizar_centro(s, id, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="atualizar", entidade="centro_trabalho", entidade_id=id)
    return c


@router.get("/itens/{id}/roteiro", response_model=list[RoteiroOut], dependencies=_ver)
def listar_roteiros(id: int, s: Session = Depends(get_db)):
    return svc.listar_roteiros(s, id)


@router.post("/itens/{id}/roteiro", response_model=RoteiroOut, status_code=201)
def criar_roteiro(id: int, body: RoteiroIn, s: Session = Depends(get_db), u=_ger):
    r = svc.criar_roteiro(s, id, body)
    auditoria.registrar(s, usuario=u["tx_name"], acao="criar", entidade="roteiro", entidade_id=r.id, detalhes={"item_id": id})
    return r


@router.post("/roteiro/{roteiro_id}/publicar", response_model=RoteiroOut)
def publicar_roteiro(roteiro_id: int, s: Session = Depends(get_db), u=_ger):
    r = svc.publicar_roteiro(s, roteiro_id)
    auditoria.registrar(s, usuario=u["tx_name"], acao="publicar", entidade="roteiro", entidade_id=roteiro_id)
    return r
