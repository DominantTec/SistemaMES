from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from api.domains.nucleo.db import get_db
from api.domains.relatorios import service as svc
from api.modules import registry
from api.modules.permissions import exige_permissao

router = APIRouter(prefix="/api/relatorios", tags=["relatorios"])


@router.get("")
def catalogo(u=Depends(exige_permissao("relatorios:ver"))):
    perms = registry.permissoes_do_papel(u["tx_role"])
    return [{"nome": n, "titulo": t, "disponivel": p in perms} for n, (_, p, t) in svc.RELATORIOS.items()]


@router.get("/{nome}")
def baixar(nome: str, formato: Literal["csv", "xlsx", "json"] = "csv", s: Session = Depends(get_db), u=Depends(exige_permissao("relatorios:ver"))):
    from fastapi import HTTPException
    if nome in svc.RELATORIOS and svc.RELATORIOS[nome][1] not in registry.permissoes_do_papel(u["tx_role"]):
        raise HTTPException(403, f"Sem a permissão '{svc.RELATORIOS[nome][1]}' para este relatório.")
    colunas, linhas = svc.gerar(s, nome)
    titulo = svc.RELATORIOS[nome][2]
    if formato == "json":
        return {"titulo": titulo, "colunas": colunas, "linhas": [[svc._texto(v) if not isinstance(v, (int, float, type(None))) else v for v in l] for l in linhas]}
    if formato == "xlsx":
        return Response(svc.para_xlsx(titulo, colunas, linhas), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{nome}.xlsx"'})
    return Response(svc.para_csv(colunas, linhas), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'})
