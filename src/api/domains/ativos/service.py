"""Ativos: manutenção preventiva (por calendário e/ou horas de uso) e confiabilidade (MTTR/MTBF) das máquinas.

Horas de uso do centro = tempo teórico das operações apontadas nele desde a última execução (ciclo × quantidade).
Confiabilidade lê as ordens de serviço do chão de fábrica (`tb_ordem_servico`, legado) — a fonte que os manutentores já usam.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, BigInteger, Date, ForeignKey, Integer, Numeric, Text, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from api.domains.cadastros.models import CentroTrabalho
from api.domains.nucleo import auditoria
from api.domains.nucleo.db import Base
from api.domains.nucleo.erros import NaoEncontrado, RegraViolada

D = Decimal
PROXIMA_FRACAO = 0.85


class PlanoPreventivo(Base):
    __tablename__ = "plano_preventivo"
    __table_args__ = {"schema": "erp"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    centro_id: Mapped[int] = mapped_column(ForeignKey("erp.centro_trabalho.id"))
    nome: Mapped[str] = mapped_column(Text)
    periodicidade_dias: Mapped[int | None] = mapped_column(Integer)
    periodicidade_horas: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ultima_execucao: Mapped[date | None] = mapped_column(Date)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    instrucoes: Mapped[str | None] = mapped_column(Text)


@dataclass
class Situacao:
    plano: PlanoPreventivo
    dias_desde: Optional[int]
    horas_desde: float
    percentual: float
    status: str            # ok | proxima | vencida | sem_base


def criar_plano(s: Session, *, centro_id: int, nome: str, periodicidade_dias: Optional[int] = None, periodicidade_horas: Optional[Decimal] = None,
                ultima_execucao: Optional[date] = None, instrucoes: Optional[str] = None) -> PlanoPreventivo:
    if s.get(CentroTrabalho, centro_id) is None:
        raise NaoEncontrado(f"Centro {centro_id} não encontrado")
    if not periodicidade_dias and not periodicidade_horas:
        raise RegraViolada("Informe a periodicidade em dias e/ou em horas de uso")
    p = PlanoPreventivo(centro_id=centro_id, nome=nome, periodicidade_dias=periodicidade_dias,
                        periodicidade_horas=None if periodicidade_horas is None else D(str(periodicidade_horas)),
                        ultima_execucao=ultima_execucao, instrucoes=instrucoes)
    s.add(p)
    s.flush()
    return p


def _horas_de_uso(s: Session, centro_id: int, desde: Optional[date]) -> float:
    v = s.scalar(text(
        "SELECT COALESCE(SUM((a.quantidade_boa + a.quantidade_refugo) * o.ciclo_seg / 3600.0), 0) "
        "FROM erp.apontamento a JOIN erp.ordem_operacao o ON o.id = a.operacao_id "
        "WHERE o.centro_trabalho_id = :c AND (CAST(:d AS date) IS NULL OR a.ocorrido_em::date >= CAST(:d AS date))"), {"c": centro_id, "d": desde})
    return float(v or 0)


def situacao(s: Session, hoje: Optional[date] = None) -> list[Situacao]:
    hoje = hoje or date.today()
    out = []
    for p in s.scalars(select(PlanoPreventivo).where(PlanoPreventivo.ativo).order_by(PlanoPreventivo.id)):
        dias = None if p.ultima_execucao is None else (hoje - p.ultima_execucao).days
        horas = _horas_de_uso(s, p.centro_id, p.ultima_execucao)
        fr = []
        if p.periodicidade_dias and dias is not None:
            fr.append(dias / p.periodicidade_dias)
        if p.periodicidade_horas:
            fr.append(horas / float(p.periodicidade_horas))
        if not fr:
            out.append(Situacao(p, dias, horas, 0.0, "sem_base"))          # por calendário e nunca executada: falta a data base
            continue
        pct = max(fr) * 100
        out.append(Situacao(p, dias, horas, pct, "vencida" if pct >= 100 else "proxima" if pct >= PROXIMA_FRACAO * 100 else "ok"))
    return sorted(out, key=lambda x: -x.percentual)


def registrar_execucao(s: Session, plano_id: int, *, data: Optional[date] = None, executor: Optional[str] = None, observacao: Optional[str] = None) -> PlanoPreventivo:
    p = s.get(PlanoPreventivo, plano_id)
    if p is None:
        raise NaoEncontrado(f"Plano {plano_id} não encontrado")
    data = data or date.today()
    if p.ultima_execucao and data < p.ultima_execucao:
        raise RegraViolada("Data anterior à última execução registrada")
    if data > date.today() + timedelta(days=1):                       # +1 dia: turno da noite que vira a meia-noite
        raise RegraViolada("Data de execução no futuro")
    s.execute(text("INSERT INTO erp.execucao_preventiva (plano_id, executada_em, executor, observacao) VALUES (:p, :d, :e, :o)"),
              {"p": plano_id, "d": data, "e": executor, "o": observacao})
    p.ultima_execucao = data
    auditoria.registrar(s, usuario=executor, acao="preventiva:executada", entidade="plano_preventivo", entidade_id=plano_id, detalhes={"data": data})
    s.flush()
    return p


def confiabilidade(s: Session, id_ihm: int, *, dias: int = 90) -> dict:
    """MTTR (média do tempo de reparo), MTBF (tempo médio entre chamados), e contagens — sobre as OS do chão de fábrica."""
    rows = s.execute(text(
        "SELECT dt_abertura, nu_tempo_reparo_min, tx_status FROM tb_ordem_servico "
        "WHERE id_ihm = :i AND dt_abertura >= LOCALTIMESTAMP - make_interval(days => :d) ORDER BY dt_abertura"), {"i": id_ihm, "d": dias}).all()
    n = len(rows)
    reparos = [float(r[1]) for r in rows if r[1] is not None and r[2] == "concluida"]
    gaps = [(rows[i][0] - rows[i - 1][0]).total_seconds() / 86400 for i in range(1, n)]
    return {"id_ihm": id_ihm, "janela_dias": dias, "chamados": n, "concluidos": len(reparos),
            "mttr_min": round(sum(reparos) / len(reparos), 1) if reparos else None,
            "mtbf_dias": round(sum(gaps) / len(gaps), 1) if gaps else None,
            "chamados_por_30_dias": round(n / dias * 30, 1),
            "leitura": "sem chamados na janela" if n == 0 else ("dados insuficientes para MTBF (1 chamado)" if n == 1 else "ok")}
