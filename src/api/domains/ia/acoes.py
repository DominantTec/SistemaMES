"""Governança das ações dos agentes.

Um agente NUNCA executa nada diretamente: ele PROPÕE uma ação tipada (`propor`). O que acontece depois depende do nível de
autonomia do agente (`ia.config`):

  0 desligado        — o agente não responde a ações nem ferramentas de escrita
  1 sugere           — só recomenda no texto; não cria ações
  2 aprova-e-executa — cria a ação com prévia da simulação; um humano COM PERMISSÃO aprova e o sistema executa
  3 autônomo seguro  — executa sozinho apenas ações marcadas `auto_permitido`, de risco BAIXO e dentro dos limites;
                       todo o resto continua exigindo aprovação

Escrita em máquina (`ajustar_processo_maquina`) jamais é automática, em nenhum nível. Toda decisão fica em `ia.acao` e em
`core.auditoria`. Segurança de máquina não depende disto: os limites duros continuam no CLP (NR-12).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domains.ia.models import NIVEIS, Acao, ConfigAgente
from api.domains.nucleo import auditoria
from api.domains.nucleo.erros import Conflito, ErroNegocio, NaoEncontrado, RegraViolada

RISCOS = ("baixo", "medio", "alto")


class SemPermissao(ErroNegocio):
    status = 403


# ── parâmetros de cada tipo (validação estrita) ───────────────────────────────
class _ReprogramarP(BaseModel):
    regra: str = Field(default="edd", pattern="^(edd|prioridade|spt)$")
    centros_parados: dict[int, list[date]] = Field(default_factory=dict)


class _ConverterMrpP(BaseModel):
    sugestao_id: int
    fornecedor_id: Optional[int] = None


class _CriarOpP(BaseModel):
    item_id: int
    quantidade: Decimal = Field(gt=0)
    necessario_em: Optional[date] = None
    prioridade: int = Field(default=0, ge=0, le=10)


class _PriorizarP(BaseModel):
    ordem_id: int
    prioridade: int = Field(ge=0, le=10)


class _ProcessoP(BaseModel):
    machine_id: int
    rpm_pct: float = Field(ge=20, le=150)
    offset_c: float = Field(default=0.0, ge=-30, le=30)


class _OsP(BaseModel):
    machine_id: int
    motivo: str = Field(min_length=5, max_length=400)

    @field_validator("motivo")
    @classmethod
    def _sem_espacos(cls, v: str) -> str:
        return v.strip()


@dataclass(frozen=True)
class TipoAcao:
    nome: str
    descricao: str
    modelo: type[BaseModel]
    permissao: str                                    # permissão do catálogo que o APROVADOR precisa ter
    risco_base: str
    auto_permitido: bool
    previa: Callable[[Session, dict, dict], dict]     # (sessao, params, limites) -> dict (pode levantar RegraViolada)
    executar: Callable[[Session, dict, str], dict]    # (sessao, params, usuario) -> resultado


# ── prévias e execuções ────────────────────────────────────────────────────────
def _previa_reprogramar(s, p, lim):
    from api.domains.pcp import agenda_service as ags
    res, _ = ags.simular(s, regra=p["regra"], centros_parados=p["centros_parados"] or None)
    return {"atrasos": len(res.atrasos), "detalhe_atrasos": [{"ordem_id": a["ordem_id"], "dias_atraso": a["dias_atraso"]} for a in res.atrasos[:10]],
            "ordens_programadas": len({j.ordem_id for j in res.janelas}), "risco": "baixo"}


def _exec_reprogramar(s, p, usuario):
    from api.domains.pcp import agenda_service as ags
    r = ags.reprogramar(s, regra=p["regra"], centros_parados=p["centros_parados"] or None)
    return {"ordens": r["ordens"], "atrasos": len(r["atrasos"])}


def _previa_converter(s, p, lim):
    from api.domains.pcp.models import MrpSugestao
    sg = s.get(MrpSugestao, p["sugestao_id"])
    if sg is None or sg.status != "sugerida":
        raise RegraViolada("Sugestão do MRP inexistente ou já tratada")
    return {"tipo": sg.tipo, "item_id": sg.item_id, "quantidade": float(sg.quantidade), "liberar_em": sg.liberar_em.isoformat(),
            "atrasada": sg.atrasada, "risco": "medio"}


def _exec_converter(s, p, usuario):
    from api.domains.pcp import mrp_service
    return mrp_service.converter(s, p["sugestao_id"], fornecedor_id=p.get("fornecedor_id"))


def _previa_criar_op(s, p, lim):
    from api.domains.pcp import agenda_service as ags
    return {"promessa": _json(ags.promessa_entrega(s, p["item_id"], Decimal(str(p["quantidade"])))), "risco": "medio"}


def _exec_criar_op(s, p, usuario):
    from api.domains.pcp import service as ops
    o = ops.criar(s, item_id=p["item_id"], quantidade=Decimal(str(p["quantidade"])), necessario_em=p.get("necessario_em"),
                  prioridade=p["prioridade"], origem="manual", observacoes="Criada por agente de IA (aprovada)")
    return {"ordem_id": o.id, "numero": o.numero}


def _previa_priorizar(s, p, lim):
    from api.domains.pcp import agenda_service as ags
    antes, _ = ags.simular(s)
    depois, _ = ags.simular(s, prioridade_override={p["ordem_id"]: p["prioridade"]}, regra="prioridade")
    return {"atrasos_antes": len(antes.atrasos), "atrasos_depois": len(depois.atrasos), "risco": "baixo"}


def _exec_priorizar(s, p, usuario):
    from api.domains.pcp import service as ops
    o = ops.obter(s, p["ordem_id"])
    o.prioridade = p["prioridade"]
    s.flush()
    return {"ordem_id": o.id, "prioridade": o.prioridade}


def _previa_processo(s, p, lim):
    lo, hi = lim.get("rpm_min", 70.0), lim.get("rpm_max", 115.0)
    off = lim.get("offset_max", 10.0)
    if not lo <= p["rpm_pct"] <= hi:
        raise RegraViolada(f"rotação {p['rpm_pct']}% fora da faixa autorizada para agentes ({lo}–{hi}%)")
    if abs(p["offset_c"]) > off:
        raise RegraViolada(f"ajuste de setpoint {p['offset_c']} °C fora da faixa autorizada (±{off} °C)")
    from api.services.twin import telemetria as tw
    sim = tw.simular_cenario(p["machine_id"], rpm_pct=p["rpm_pct"], offset_c=p["offset_c"], horizonte_min=30)
    risco = sim["resumo"].get("risco", {})
    nivel = risco.get("nivel", "medio")
    return {"simulacao": _json({"resumo": sim["resumo"], "eventos": sim["eventos"]}), "risco": {"baixo": "medio", "medio": "alto", "alto": "alto"}.get(nivel, "alto")}


def _exec_processo(s, p, usuario):
    from api.services.twin import comandos
    try:
        r = comandos.aplicar(p["machine_id"], p["rpm_pct"], p["offset_c"])
    except comandos.ComandoInvalido as e:
        raise RegraViolada(str(e)) from e
    return _json(r)


def _previa_os(s, p, lim):
    return {"risco": "baixo"}


def _exec_os(s, p, usuario):
    from api.services.queries._core import create_os_manual
    from api.services.db import run_query
    df = run_query("SELECT i.tx_name, i.id_linha_producao, l.tx_name AS linha FROM dbo.tb_ihm i "
                   "JOIN dbo.tb_linha_producao l ON l.id_linha_producao = i.id_linha_producao WHERE i.id_ihm = :i", {"i": p["machine_id"]})
    if df.empty:
        raise RegraViolada(f"Máquina {p['machine_id']} não encontrada")
    r = df.iloc[0]
    os_id = create_os_manual({"id_ihm": p["machine_id"], "nome_ihm": str(r["tx_name"]), "id_linha": int(r["id_linha_producao"]),
                              "nome_linha": str(r["linha"]), "motivo_abertura": f"[IA] {p['motivo']}", "manutentor": ""})
    return {"os_id": os_id}


TIPOS: dict[str, TipoAcao] = {t.nome: t for t in (
    TipoAcao("reprogramar_agenda", "Reprogramar toda a fábrica (capacidade finita) com a regra e as paradas informadas", _ReprogramarP,
             "pcp:gerenciar", "baixo", True, _previa_reprogramar, _exec_reprogramar),
    TipoAcao("priorizar_ordem", "Mudar a prioridade (0–10) de uma OP", _PriorizarP, "pcp:gerenciar", "baixo", True, _previa_priorizar, _exec_priorizar),
    TipoAcao("converter_sugestao_mrp", "Converter uma sugestão do MRP em OP (produção) ou pedido de compra em rascunho", _ConverterMrpP,
             "pcp:gerenciar", "medio", False, _previa_converter, _exec_converter),
    TipoAcao("criar_ordem_producao", "Abrir uma ordem de produção nova", _CriarOpP, "pcp:gerenciar", "medio", False, _previa_criar_op, _exec_criar_op),
    TipoAcao("abrir_os_manutencao", "Abrir uma ordem de serviço de manutenção para uma máquina", _OsP, "manutencao:gerenciar", "baixo", True, _previa_os, _exec_os),
    TipoAcao("ajustar_processo_maquina", "Aplicar rotação/ajuste de setpoint numa máquina (via Coletor). SEMPRE exige aprovação humana", _ProcessoP,
             "twin:gerenciar", "alto", False, _previa_processo, _exec_processo),
)}


def _json(o: Any) -> Any:
    """Normaliza para JSON (Decimal→float, date→iso) — os resultados vão para colunas JSONB."""
    import json
    return json.loads(json.dumps(o, default=lambda x: float(x) if isinstance(x, Decimal) else (x.isoformat() if hasattr(x, "isoformat") else str(x))))


# ── configuração ───────────────────────────────────────────────────────────────
def config(s: Session, agente: str) -> ConfigAgente:
    c = s.get(ConfigAgente, agente)
    if c is None:
        raise NaoEncontrado(f"Agente '{agente}' não existe")
    return c


def configurar(s: Session, agente: str, *, nivel: Optional[int] = None, limites: Optional[dict] = None, usuario: str) -> ConfigAgente:
    c = config(s, agente)
    if nivel is not None:
        if nivel not in NIVEIS:
            raise RegraViolada("Nível de autonomia inválido (0–3)")
        c.nivel_autonomia = nivel
    if limites is not None:
        c.limites = limites
    c.atualizado_por, c.atualizado_em = usuario, datetime.now(timezone.utc)
    auditoria.registrar(s, usuario=usuario, acao="ia:configurar", entidade="agente", entidade_id=agente,
                        detalhes={"nivel": c.nivel_autonomia, "limites": c.limites})
    s.flush()
    return c


# ── propor / decidir ───────────────────────────────────────────────────────────
def propor(s: Session, *, agente: str, tipo: str, parametros: dict, justificativa: str, conversa_id: Optional[int] = None) -> Acao:
    cfg = config(s, agente)
    if cfg.nivel_autonomia < 2:
        raise RegraViolada(f"O agente '{agente}' está no nível {cfg.nivel_autonomia} ({NIVEIS[cfg.nivel_autonomia]}): apenas recomenda, não cria ações")
    t = TIPOS.get(tipo)
    if t is None:
        raise RegraViolada(f"Tipo de ação desconhecido: {tipo}", tipos=sorted(TIPOS))
    if len(justificativa.strip()) < 10:
        raise RegraViolada("Toda ação precisa de uma justificativa (o que, por quê, com base em quê)")
    try:
        params = _json(t.modelo(**parametros).model_dump())
    except ValidationError as e:
        raise RegraViolada("Parâmetros inválidos", erros=[f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]) from e
    previa = t.previa(s, params, cfg.limites or {})            # levanta RegraViolada se violar limites/regras
    risco = max((previa.get("risco", t.risco_base), t.risco_base), key=RISCOS.index)
    acao = Acao(conversa_id=conversa_id, agente=agente, tipo=tipo, parametros=params, justificativa=justificativa.strip(), previa=_json(previa), risco=risco)
    s.add(acao)
    s.flush()
    auditoria.registrar(s, usuario=f"agente:{agente}", acao="ia:propor", entidade="ia_acao", entidade_id=acao.id,
                        detalhes={"tipo": tipo, "risco": risco}, origem="ia")
    if cfg.nivel_autonomia >= 3 and t.auto_permitido and risco == "baixo":
        _executar(s, acao, t, f"agente:{agente}", automatica=True)
    return acao


def _executar(s: Session, acao: Acao, t: TipoAcao, quem: str, *, automatica: bool = False) -> Acao:
    acao.decidida_por, acao.decidida_em, acao.automatica = quem, datetime.now(timezone.utc), automatica
    try:
        with s.begin_nested():
            acao.resultado = _json(t.executar(s, acao.parametros, quem))
        acao.status = "executada"
    except Exception as e:  # noqa: BLE001 — a falha da execução é dado, não exceção para o usuário
        acao.status, acao.resultado = "falhou", {"erro": f"{type(e).__name__}: {e}"}
    auditoria.registrar(s, usuario=quem, acao=f"ia:{acao.status}", entidade="ia_acao", entidade_id=acao.id,
                        detalhes={"tipo": acao.tipo, "automatica": automatica, "resultado": acao.resultado}, origem="ia")
    s.flush()
    return acao


def decidir(s: Session, acao_id: int, *, aprovar: bool, usuario: str, permissoes: frozenset[str]) -> Acao:
    acao = s.get(Acao, acao_id)
    if acao is None:
        raise NaoEncontrado(f"Ação {acao_id} não encontrada")
    if acao.status != "proposta":
        raise Conflito(f"Ação já está '{acao.status}'")
    t = TIPOS[acao.tipo]
    if t.permissao not in permissoes:
        raise SemPermissao(f"Aprovar '{acao.tipo}' exige a permissão '{t.permissao}'")
    if not aprovar:
        acao.status, acao.decidida_por, acao.decidida_em = "rejeitada", usuario, datetime.now(timezone.utc)
        auditoria.registrar(s, usuario=usuario, acao="ia:rejeitada", entidade="ia_acao", entidade_id=acao.id, detalhes={"tipo": acao.tipo})
        s.flush()
        return acao
    cfg = config(s, acao.agente)
    if cfg.nivel_autonomia < 2:
        raise Conflito(f"O agente '{acao.agente}' foi rebaixado para o nível {cfg.nivel_autonomia}; ação não pode mais ser executada")
    t.previa(s, acao.parametros, cfg.limites or {})            # revalida limites/regras no momento da aprovação (o mundo mudou?)
    return _executar(s, acao, t, usuario)


def expirar_antigas(s: Session, horas: int = 48) -> int:
    limite = datetime.now(timezone.utc).timestamp() - horas * 3600
    n = 0
    for a in s.scalars(select(Acao).where(Acao.status == "proposta")):
        if a.proposta_em.timestamp() < limite:
            a.status, n = "expirada", n + 1
    s.flush()
    return n


def listar(s: Session, *, status: Optional[str] = None, agente: Optional[str] = None, limit: int = 100) -> list[Acao]:
    stmt = select(Acao).order_by(Acao.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(Acao.status == status)
    if agente:
        stmt = stmt.where(Acao.agente == agente)
    return list(s.scalars(stmt))
