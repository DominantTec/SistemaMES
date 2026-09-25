"""Pessoas: colaboradores, habilidades (nível 1–4 com validade de certificação), requisitos por centro e escala."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from sqlalchemy import Boolean, BigInteger, Date, ForeignKey, Integer, Text, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from api.domains.cadastros.models import CentroTrabalho
from api.domains.nucleo.db import Base
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada

S = {"schema": "erp"}
NIVEIS = {1: "aprendiz", 2: "autônomo", 3: "avançado", 4: "instrutor"}


class Colaborador(Base):
    __tablename__ = "colaborador"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nome: Mapped[str] = mapped_column(Text)
    matricula: Mapped[str | None] = mapped_column(Text, unique=True)
    cargo: Mapped[str | None] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class Habilidade(Base):
    __tablename__ = "habilidade"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nome: Mapped[str] = mapped_column(Text, unique=True)
    descricao: Mapped[str | None] = mapped_column(Text)


def criar_colaborador(s: Session, nome: str, matricula: Optional[str] = None, cargo: Optional[str] = None) -> Colaborador:
    c = Colaborador(nome=nome.strip(), matricula=matricula, cargo=cargo)
    try:
        with s.begin_nested():
            s.add(c)
    except IntegrityError as e:
        raise Conflito(f"Matrícula '{matricula}' já cadastrada") from e
    return c


def criar_habilidade(s: Session, nome: str, descricao: Optional[str] = None) -> Habilidade:
    h = Habilidade(nome=nome.strip(), descricao=descricao)
    try:
        with s.begin_nested():
            s.add(h)
    except IntegrityError as e:
        raise Conflito(f"Habilidade '{nome}' já existe") from e
    return h


def atribuir(s: Session, colaborador_id: int, habilidade_id: int, nivel: int, validade: Optional[date] = None) -> None:
    if nivel not in NIVEIS:
        raise RegraViolada("Nível deve ser 1–4", niveis=NIVEIS)
    if s.get(Colaborador, colaborador_id) is None or s.get(Habilidade, habilidade_id) is None:
        raise NaoEncontrado("Colaborador ou habilidade inexistente")
    s.execute(text("INSERT INTO erp.colaborador_habilidade (colaborador_id, habilidade_id, nivel, validade) VALUES (:c, :h, :n, :v) "
                   "ON CONFLICT (colaborador_id, habilidade_id) DO UPDATE SET nivel = EXCLUDED.nivel, validade = EXCLUDED.validade"),
              {"c": colaborador_id, "h": habilidade_id, "n": nivel, "v": validade})


def exigir(s: Session, centro_id: int, habilidade_id: int, nivel_minimo: int = 2) -> None:
    if s.get(CentroTrabalho, centro_id) is None or s.get(Habilidade, habilidade_id) is None:
        raise NaoEncontrado("Centro ou habilidade inexistente")
    s.execute(text("INSERT INTO erp.centro_habilidade (centro_id, habilidade_id, nivel_minimo) VALUES (:c, :h, :n) "
                   "ON CONFLICT (centro_id, habilidade_id) DO UPDATE SET nivel_minimo = EXCLUDED.nivel_minimo"), {"c": centro_id, "h": habilidade_id, "n": nivel_minimo})


def matriz(s: Session) -> dict:
    hab = [{"id": h.id, "nome": h.nome} for h in s.scalars(select(Habilidade).order_by(Habilidade.nome))]
    cols = s.scalars(select(Colaborador).where(Colaborador.ativo).order_by(Colaborador.nome)).all()
    niveis = {(c, h): (n, v) for c, h, n, v in s.execute(text("SELECT colaborador_id, habilidade_id, nivel, validade FROM erp.colaborador_habilidade")).all()}
    hoje = date.today()
    return {"habilidades": hab, "colaboradores": [
        {"id": c.id, "nome": c.nome, "cargo": c.cargo, "habilidades": {str(h["id"]): (
            None if (c.id, h["id"]) not in niveis else {"nivel": niveis[(c.id, h["id"])][0], "validade": niveis[(c.id, h["id"])][1],
                                                        "vencida": bool(niveis[(c.id, h["id"])][1] and niveis[(c.id, h["id"])][1] < hoje)}) for h in hab}} for c in cols]}


def certificacoes_a_vencer(s: Session, dias: int = 60, hoje: Optional[date] = None) -> list[dict]:
    hoje = hoje or date.today()
    rows = s.execute(text(
        "SELECT c.nome, h.nome, ch.nivel, ch.validade FROM erp.colaborador_habilidade ch JOIN erp.colaborador c ON c.id = ch.colaborador_id "
        "JOIN erp.habilidade h ON h.id = ch.habilidade_id WHERE c.ativo AND ch.validade IS NOT NULL AND ch.validade <= :lim ORDER BY ch.validade"),
        {"lim": hoje + timedelta(days=dias)}).all()
    return [{"colaborador": c, "habilidade": h, "nivel": n, "validade": v, "vencida": v < hoje, "dias": (v - hoje).days} for c, h, n, v in rows]


def _requisitos(s: Session, centro_id: int) -> list[tuple[int, str, int]]:
    return [(h, n, m) for h, n, m in s.execute(text(
        "SELECT ch.habilidade_id, h.nome, ch.nivel_minimo FROM erp.centro_habilidade ch JOIN erp.habilidade h ON h.id = ch.habilidade_id WHERE ch.centro_id = :c"), {"c": centro_id}).all()]


def qualificado(s: Session, colaborador_id: int, centro_id: int, dia: date) -> tuple[bool, list[str]]:
    faltas = []
    for hid, nome, minimo in _requisitos(s, centro_id):
        r = s.execute(text("SELECT nivel, validade FROM erp.colaborador_habilidade WHERE colaborador_id = :c AND habilidade_id = :h"), {"c": colaborador_id, "h": hid}).first()
        if r is None:
            faltas.append(f"{nome}: não possui")
        elif r[0] < minimo:
            faltas.append(f"{nome}: nível {r[0]} < mínimo {minimo}")
        elif r[1] is not None and r[1] < dia:
            faltas.append(f"{nome}: certificação vencida em {r[1]:%d/%m/%Y}")
    return not faltas, faltas


def escalar(s: Session, colaborador_id: int, centro_id: int, dia: date, turno: str = "dia") -> None:
    col = s.get(Colaborador, colaborador_id)
    if col is None or not col.ativo:
        raise NaoEncontrado("Colaborador inexistente ou inativo")
    if s.get(CentroTrabalho, centro_id) is None:
        raise NaoEncontrado("Centro inexistente")
    ok, faltas = qualificado(s, colaborador_id, centro_id, dia)
    if not ok:
        raise RegraViolada(f"{col.nome} não está qualificado(a) para este centro", faltas=faltas)
    try:
        with s.begin_nested():
            s.execute(text("INSERT INTO erp.escala (colaborador_id, centro_id, data, turno) VALUES (:c, :m, :d, :t)"), {"c": colaborador_id, "m": centro_id, "d": dia, "t": turno})
    except IntegrityError as e:
        raise Conflito(f"{col.nome} já está escalado(a) em {dia:%d/%m/%Y} ({turno})") from e


def cobertura(s: Session, dia: date, turno: str = "dia") -> list[dict]:
    """Por centro com requisitos: quem está escalado e qualificado. Centro com requisitos e ninguém escalado = risco."""
    out = []
    for c in s.scalars(select(CentroTrabalho).where(CentroTrabalho.ativo).order_by(CentroTrabalho.codigo)):
        req = _requisitos(s, c.id)
        if not req:
            continue
        esc = s.execute(text("SELECT c.id, c.nome FROM erp.escala e JOIN erp.colaborador c ON c.id = e.colaborador_id WHERE e.centro_id = :m AND e.data = :d AND e.turno = :t"),
                        {"m": c.id, "d": dia, "t": turno}).all()
        qual = [nome for cid, nome in esc if qualificado(s, cid, c.id, dia)[0]]
        out.append({"centro_id": c.id, "centro": c.nome, "exige": [f"{n} ≥ {m}" for _, n, m in req], "escalados": [n for _, n in esc], "qualificados": qual,
                    "status": "sem_cobertura" if not qual else "ok"})
    return out
