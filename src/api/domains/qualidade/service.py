"""Qualidade: planos de inspeção, inspeções (com bloqueio automático de lote), não conformidades, CEP e laudo."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from api.domains.cadastros.models import Item
from api.domains.estoque import service as estoque
from api.domains.estoque.models import Lote
from api.domains.nucleo import auditoria, outbox
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada
from api.domains.qualidade import cep as motor_cep
from api.domains.qualidade.eventos import InspecaoReprovada
from api.domains.qualidade.models import Caracteristica, Inspecao, Medicao, NaoConformidade, PlanoInspecao


D = Decimal
DISPOSICOES = ("sucata", "retrabalho", "uso_como_esta", "devolver")


# ── planos ────────────────────────────────────────────────────────────────────
def criar_plano(s: Session, item_id: int, nome: str, caracteristicas: list[dict]) -> PlanoInspecao:
    if s.get(Item, item_id) is None:
        raise NaoEncontrado(f"Item {item_id} não encontrado")
    if not caracteristicas:
        raise RegraViolada("O plano precisa de ao menos uma característica")
    nomes = [c["nome"] for c in caracteristicas]
    if len(set(nomes)) != len(nomes):
        raise RegraViolada("Característica repetida no plano")
    p = PlanoInspecao(item_id=item_id, nome=nome)
    for i, c in enumerate(caracteristicas):
        lie, lse = c.get("lie"), c.get("lse")
        if c.get("tipo", "variavel") == "variavel" and lie is None and lse is None:
            raise RegraViolada(f"'{c['nome']}': característica variável precisa de LIE e/ou LSE")
        if lie is not None and lse is not None and D(str(lie)) > D(str(lse)):
            raise RegraViolada(f"'{c['nome']}': LIE maior que LSE")
        p.caracteristicas.append(Caracteristica(nome=c["nome"], tipo=c.get("tipo", "variavel"), unidade=c.get("unidade"),
                                                lie=None if lie is None else D(str(lie)), lse=None if lse is None else D(str(lse)),
                                                alvo=None if c.get("alvo") is None else D(str(c["alvo"])), ordem=i))
    with s.begin_nested():
        s.add(p)
    return p


def listar_planos(s: Session, item_id: Optional[int] = None) -> Sequence[PlanoInspecao]:
    stmt = select(PlanoInspecao).options(selectinload(PlanoInspecao.caracteristicas)).where(PlanoInspecao.ativo).order_by(PlanoInspecao.id.desc())
    if item_id:
        stmt = stmt.where(PlanoInspecao.item_id == item_id)
    return s.scalars(stmt).all()


def obter_plano(s: Session, plano_id: int) -> PlanoInspecao:
    p = s.scalar(select(PlanoInspecao).options(selectinload(PlanoInspecao.caracteristicas)).where(PlanoInspecao.id == plano_id))
    if p is None:
        raise NaoEncontrado(f"Plano {plano_id} não encontrado")
    return p


# ── inspeções ─────────────────────────────────────────────────────────────────
def _conforme(c: Caracteristica, valor: Decimal) -> bool:
    if c.tipo == "atributo":
        return valor == 1                                            # 1 = conforme, 0 = não conforme
    return (c.lie is None or valor >= c.lie) and (c.lse is None or valor <= c.lse)


def registrar_inspecao(s: Session, plano_id: int, medicoes: dict[int, Decimal], *, inspetor: Optional[str] = None, ordem_id: Optional[int] = None,
                       lote_id: Optional[int] = None, observacao: Optional[str] = None) -> Inspecao:
    """`medicoes`: {carac_id: valor}. Reprovada → (se houver lote) BLOQUEIA o lote, abre não conformidade e publica evento."""
    plano = obter_plano(s, plano_id)
    caracs = {c.id: c for c in plano.caracteristicas}
    faltando = set(caracs) - set(medicoes)
    if faltando:
        raise RegraViolada("Faltam medições", caracteristicas=sorted(caracs[i].nome for i in faltando))
    if set(medicoes) - set(caracs):
        raise RegraViolada("Medição de característica que não pertence ao plano")
    lote = s.get(Lote, lote_id) if lote_id else None
    if lote_id and (lote is None or lote.item_id != plano.item_id):
        raise RegraViolada("Lote inexistente ou de outro item")
    ins = Inspecao(plano_id=plano_id, item_id=plano.item_id, ordem_id=ordem_id, lote_id=lote_id, inspetor=inspetor, observacao=observacao, resultado="aprovado")
    reprovadas = []
    for cid, val in medicoes.items():
        ok = _conforme(caracs[cid], D(str(val)))
        ins.medicoes.append(Medicao(carac_id=cid, valor=D(str(val)), conforme=ok))
        if not ok:
            reprovadas.append(caracs[cid].nome)
    if reprovadas:
        ins.resultado = "reprovado"
    s.add(ins)
    s.flush()
    if reprovadas:
        if lote is not None and lote.status == "liberado":
            estoque.alterar_status_lote(s, lote.id, "bloqueado")
        s.add(NaoConformidade(item_id=plano.item_id, ordem_id=ordem_id, lote_id=lote_id, inspecao_id=ins.id, aberta_por=inspetor,
                              descricao=f"Inspeção #{ins.id} reprovada: {', '.join(reprovadas)}"))
        outbox.registrar(s, InspecaoReprovada(inspecao_id=ins.id, item_id=plano.item_id, lote_id=lote_id, ordem_id=ordem_id, caracteristicas=reprovadas))
        auditoria.registrar(s, usuario=inspetor, acao="inspecao:reprovada", entidade="inspecao", entidade_id=ins.id, detalhes={"lote_id": lote_id, "carac": reprovadas})
    s.flush()
    return ins


def obter_inspecao(s: Session, inspecao_id: int) -> Inspecao:
    i = s.scalar(select(Inspecao).options(selectinload(Inspecao.medicoes)).where(Inspecao.id == inspecao_id))
    if i is None:
        raise NaoEncontrado(f"Inspeção {inspecao_id} não encontrada")
    return i


def listar_inspecoes(s: Session, *, item_id: Optional[int] = None, resultado: Optional[str] = None, limit: int = 100) -> Sequence[Inspecao]:
    stmt = select(Inspecao).options(selectinload(Inspecao.medicoes)).order_by(Inspecao.id.desc()).limit(limit)
    if item_id:
        stmt = stmt.where(Inspecao.item_id == item_id)
    if resultado:
        stmt = stmt.where(Inspecao.resultado == resultado)
    return s.scalars(stmt).all()


def liberar_lote(s: Session, lote_id: int, *, usuario: str, justificativa: str) -> Lote:
    """Libera um lote bloqueado (exige justificativa — decisão do responsável pela qualidade)."""
    if len(justificativa.strip()) < 10:
        raise RegraViolada("Informe a justificativa da liberação (mín. 10 caracteres)")
    l = estoque.alterar_status_lote(s, lote_id, "liberado")
    auditoria.registrar(s, usuario=usuario, acao="lote:liberado_pela_qualidade", entidade="lote", entidade_id=lote_id, detalhes={"justificativa": justificativa})
    return l


# ── não conformidades ─────────────────────────────────────────────────────────
def abrir_nc(s: Session, *, descricao: str, item_id: Optional[int] = None, ordem_id: Optional[int] = None, lote_id: Optional[int] = None,
             quantidade: Decimal = D(0), usuario: Optional[str] = None) -> NaoConformidade:
    if len(descricao.strip()) < 5:
        raise RegraViolada("Descreva a não conformidade")
    nc = NaoConformidade(descricao=descricao.strip(), item_id=item_id, ordem_id=ordem_id, lote_id=lote_id, quantidade=D(quantidade), aberta_por=usuario)
    s.add(nc)
    s.flush()
    return nc


def tratar_nc(s: Session, nc_id: int, *, status: str, disposicao: Optional[str] = None, causa: Optional[str] = None, acao_corretiva: Optional[str] = None) -> NaoConformidade:
    nc = s.get(NaoConformidade, nc_id)
    if nc is None:
        raise NaoEncontrado(f"NC {nc_id} não encontrada")
    if nc.status == "fechada":
        raise Conflito("NC já fechada")
    if status not in ("em_analise", "fechada"):
        raise RegraViolada("Status deve ser 'em_analise' ou 'fechada'")
    if disposicao is not None:
        if disposicao not in DISPOSICOES:
            raise RegraViolada("Disposição inválida", validas=list(DISPOSICOES))
        nc.disposicao = disposicao
    nc.causa = causa or nc.causa
    nc.acao_corretiva = acao_corretiva or nc.acao_corretiva
    if status == "fechada":
        if not (nc.disposicao and nc.causa and nc.acao_corretiva):
            raise RegraViolada("Para fechar, informe disposição, causa e ação corretiva")
        nc.fechado_em = datetime.now(timezone.utc)
    nc.status = status
    s.flush()
    return nc


def listar_ncs(s: Session, status: Optional[str] = None, limit: int = 100) -> Sequence[NaoConformidade]:
    stmt = select(NaoConformidade).order_by(NaoConformidade.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(NaoConformidade.status == status)
    return s.scalars(stmt).all()


# ── CEP, laudo e indicadores ──────────────────────────────────────────────────
def cep(s: Session, carac_id: int, ultimas: int = 60) -> dict:
    c = s.get(Caracteristica, carac_id)
    if c is None:
        raise NaoEncontrado(f"Característica {carac_id} não encontrada")
    if c.tipo != "variavel":
        raise RegraViolada("CEP de indivíduos só se aplica a característica variável")
    rows = s.execute(select(Medicao.valor, Inspecao.ocorrido_em).join(Inspecao, Inspecao.id == Medicao.inspecao_id)
                     .where(Medicao.carac_id == carac_id).order_by(Inspecao.ocorrido_em.desc(), Medicao.id.desc()).limit(ultimas)).all()[::-1]
    res = motor_cep.cep_individuais([float(v) for v, _ in rows], None if c.lie is None else float(c.lie), None if c.lse is None else float(c.lse))
    return {"caracteristica": {"id": c.id, "nome": c.nome, "unidade": c.unidade, "alvo": None if c.alvo is None else float(c.alvo)},
            "pontos": [{"i": i, "valor": float(v), "quando": t.isoformat()} for i, (v, t) in enumerate(rows)], **res}


def laudo(s: Session, inspecao_id: int) -> dict:
    ins = obter_inspecao(s, inspecao_id)
    plano = obter_plano(s, ins.plano_id)
    item = s.get(Item, ins.item_id)
    lote = s.get(Lote, ins.lote_id) if ins.lote_id else None
    med = {m.carac_id: m for m in ins.medicoes}
    return {"inspecao_id": ins.id, "resultado": ins.resultado, "quando": ins.ocorrido_em.isoformat(), "inspetor": ins.inspetor,
            "item": {"codigo": item.codigo, "descricao": item.descricao}, "lote": None if lote is None else {"codigo": lote.codigo, "validade": lote.validade},
            "plano": plano.nome, "ordem_id": ins.ordem_id,
            "caracteristicas": [{"nome": c.nome, "unidade": c.unidade, "lie": None if c.lie is None else float(c.lie), "lse": None if c.lse is None else float(c.lse),
                                 "valor": float(med[c.id].valor), "conforme": med[c.id].conforme} for c in plano.caracteristicas if c.id in med]}


def indicadores(s: Session) -> dict:
    tot = s.scalar(select(func.count()).select_from(Inspecao)) or 0
    rep = s.scalar(select(func.count()).select_from(Inspecao).where(Inspecao.resultado == "reprovado")) or 0
    top = s.execute(select(Caracteristica.nome, func.count()).join(Medicao, Medicao.carac_id == Caracteristica.id)
                    .where(Medicao.conforme.is_(False)).group_by(Caracteristica.nome).order_by(func.count().desc()).limit(5)).all()
    return {"inspecoes": tot, "reprovadas": rep, "taxa_aprovacao_pct": None if tot == 0 else round((tot - rep) / tot * 100, 1),
            "ncs_abertas": s.scalar(select(func.count()).select_from(NaoConformidade).where(NaoConformidade.status != "fechada")) or 0,
            "principais_causas": [{"caracteristica": n, "reprovacoes": q} for n, q in top]}
