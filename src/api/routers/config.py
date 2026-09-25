from typing import List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from fastapi import HTTPException

from api.services.auth import usuario_atual
from api.modules.permissions import exige_permissao

from api.services.queries import (
    get_all_machines, get_machine_config_data, update_machine_config,
    get_overview_turno, get_line_shifts, update_line_shifts, get_lines_df,
    update_producao_teorica, calcular_metas_op,
    get_pecas_by_linha, create_peca, delete_peca,
    get_rota_peca, update_rota_peca, update_peca_meta,
    get_machines_by_line_df, update_machine_tipo,
    get_historico_turnos, get_proximos_turnos,
    abrir_turno_manual, fechar_turno_manual,
    link_modelo_to_linhas,
    set_meta_manual_ihm,
    TipoMaquinaInvalidoError, TipoMaquinaEmUsoError,
    listar_tipos_maquina, criar_tipo_maquina,
    atualizar_tipo_maquina, excluir_tipo_maquina,
)

router = APIRouter(prefix="/api/config", tags=["config"], dependencies=[Depends(usuario_atual)])


@router.get("/machines")
def list_machines():
    """Lista todas as máquinas cadastradas."""
    return get_all_machines()


@router.get("/machines/{machine_id}")
def get_config(machine_id: int):
    """Configuração completa de uma máquina."""
    return get_machine_config_data(machine_id)


class DiaCalendario(BaseModel):
    id_modelo: Optional[int] = None
    dia: str
    nome: str = ""
    inicio: str
    fim: str
    ativo: bool
    linha_ids: List[int] = []


class MachineConfigUpdate(BaseModel):
    meta: int
    peca: str
    producao_teorica: int = 0


@router.get("/turno/atual")
def turno_atual():
    """Retorna informações do turno em andamento para a sidebar."""
    return get_overview_turno()


@router.put("/machines/{machine_id}", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def save_config(machine_id: int, body: MachineConfigUpdate):
    """Salva meta, peça e produção teórica de uma máquina."""
    update_producao_teorica(machine_id, body.producao_teorica)
    return update_machine_config(machine_id, body.meta, body.peca)


@router.get("/lines/{line_id}/producao-teorica")
def get_line_producao_teorica(line_id: int):
    """Retorna a soma da produção teórica e preview de metas para uma linha."""
    from api.services.queries import get_producao_teorica_linha
    total = get_producao_teorica_linha(line_id)
    return {"producao_teorica_linha": total}


@router.get("/lines")
def list_lines():
    """Lista todas as linhas de produção."""
    df = get_lines_df()
    return [{"id": int(r["id_linha_producao"]), "nome": r["tx_name"]} for _, r in df.iterrows()]


@router.get("/lines/{line_id}/turnos")
def get_line_turnos(line_id: int):
    """Retorna o calendário de turnos de uma linha."""
    return get_line_shifts(line_id)


@router.put("/lines/{line_id}/turnos", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def save_line_turnos(line_id: int, body: list[DiaCalendario]):
    """Salva o calendário de turnos de uma linha."""
    return update_line_shifts(line_id, [d.model_dump() for d in body])


@router.get("/lines/{line_id}/turnos/historico")
def get_turnos_historico(line_id: int, limit: int = 20):
    """Retorna o histórico de ocorrências de turno de uma linha."""
    return get_historico_turnos(line_id, limit)


@router.get("/lines/{line_id}/turnos/proximos")
def get_turnos_proximos(line_id: int):
    """Retorna os próximos turnos para gestão (em_andamento + agendados + últimos finalizados)."""
    return get_proximos_turnos(line_id)


@router.post("/turnos/{ocorrencia_id}/iniciar", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def iniciar_turno(ocorrencia_id: int):
    """Gerente inicia manualmente um turno agendado."""
    try:
        return abrir_turno_manual(ocorrencia_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/turnos/{ocorrencia_id}/finalizar", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def finalizar_turno(ocorrencia_id: int):
    """Gerente finaliza manualmente um turno em andamento."""
    try:
        return fechar_turno_manual(ocorrencia_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── Vínculos N:N turno-modelo ↔ linhas ────────────────────────────────────────

class LinhasVinculadasUpdate(BaseModel):
    linha_ids: List[int]


@router.get("/turno-modelos/{modelo_id}/linhas")
def get_modelo_linhas(modelo_id: int):
    """Retorna os IDs das linhas vinculadas a um template de turno."""
    from api.services.queries._core import run_query as _rq
    df = _rq(
        "SELECT id_linha_producao FROM dbo.tb_turno_modelo_linha WHERE id_modelo = :mid",
        {"mid": modelo_id},
    )
    return {"linha_ids": [int(r["id_linha_producao"]) for _, r in df.iterrows()]}


@router.put("/turno-modelos/{modelo_id}/linhas", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def update_modelo_linhas(modelo_id: int, body: LinhasVinculadasUpdate):
    """Vincula um template de turno a múltiplas linhas (N:N)."""
    try:
        return link_modelo_to_linhas(modelo_id, body.linha_ids)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


class PecaCreate(BaseModel):
    nome: str


class RotaStep(BaseModel):
    id_ihm: int
    producao_teorica: int = 0


class RotaUpdate(BaseModel):
    steps: list[RotaStep]


class MaquinaTipoUpdate(BaseModel):
    tipo: str


@router.put("/machines/{machine_id}/tipo", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def save_machine_tipo(machine_id: int, body: MaquinaTipoUpdate):
    """Atualiza o tipo da máquina (agrupa máquinas intercambiáveis). O valor
    precisa vir do catálogo (tb_tipo_maquina, Fase 6) — a FK no banco garante."""
    try:
        update_machine_tipo(machine_id, body.tipo)
    except TipoMaquinaInvalidoError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}


# ── Catálogo de tipos de máquina (Fase 6) ───────────────────────────────────────

class TipoMaquinaBody(BaseModel):
    nome: str
    descricao: str = ""


@router.get("/tipos-maquina")
def get_tipos_maquina():
    """Catálogo de tipos — usado pelo <select> de tipo da máquina e pela aba de
    admin. Leitura livre pra qualquer logado (o router já exige isso)."""
    return listar_tipos_maquina()


@router.post("/tipos-maquina", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def create_tipo_maquina(body: TipoMaquinaBody):
    try:
        id_tipo = criar_tipo_maquina(body.nome, body.descricao)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"id": id_tipo, "ok": True}


@router.put("/tipos-maquina/{tipo_id}", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def update_tipo_maquina(tipo_id: int, body: TipoMaquinaBody):
    """Renomear propaga pra toda máquina que usa o tipo (ON UPDATE CASCADE)."""
    try:
        atualizar_tipo_maquina(tipo_id, body.nome, body.descricao)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"ok": True}


@router.delete("/tipos-maquina/{tipo_id}", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def delete_tipo_maquina(tipo_id: int):
    try:
        excluir_tipo_maquina(tipo_id)
    except TipoMaquinaEmUsoError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"ok": True}


@router.get("/lines/{line_id}/machines")
def get_line_machines(line_id: int):
    """Lista as máquinas de uma linha."""
    df = get_machines_by_line_df(line_id)
    return [
        {
            "id": int(r["id_ihm"]),
            "nome": r["tx_name"],
            "tipo_maquina": r["tx_tipo_maquina"],
            "meta_manual": int(r.get("nu_meta_manual", 0) or 0),
        }
        for _, r in df.iterrows()
    ]


class MetaManualUpdate(BaseModel):
    meta: int


@router.put("/machines/{machine_id}/meta-manual", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def save_meta_manual(machine_id: int, body: MetaManualUpdate):
    """Salva meta manual de uma máquina (módulo base — sem OPs)."""
    return set_meta_manual_ihm(machine_id, body.meta)


@router.get("/lines/{line_id}/pecas")
def list_pecas(line_id: int):
    return get_pecas_by_linha(line_id)


@router.post("/lines/{line_id}/pecas", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def add_peca(line_id: int, body: PecaCreate):
    peca_id = create_peca(line_id, body.nome)
    return {"id": peca_id, "nome": body.nome, "rota": []}


@router.delete("/pecas/{peca_id}", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def remove_peca(peca_id: int):
    delete_peca(peca_id)
    return {"ok": True}


@router.get("/pecas/{peca_id}/rota")
def get_peca_rota(peca_id: int):
    return get_rota_peca(peca_id)


@router.put("/pecas/{peca_id}/rota", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def save_peca_rota(peca_id: int, body: RotaUpdate):
    update_rota_peca(peca_id, [s.model_dump() for s in body.steps])
    return {"ok": True}


class PecaMetaUpdate(BaseModel):
    meta: int


@router.put("/pecas/{peca_id}/meta", dependencies=[Depends(exige_permissao("config:gerenciar"))])
def save_peca_meta(peca_id: int, body: PecaMetaUpdate):
    update_peca_meta(peca_id, body.meta)
    return {"ok": True}
