from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.domains.cadastros import models as _cad  # noqa: F401
from api.domains.estoque import models as _est  # noqa: F401
from api.domains.nucleo.db import Base
from api.domains.pcp import models as _pcp  # noqa: F401

S = {"schema": "erp"}


class PlanoInspecao(Base):
    __tablename__ = "plano_inspecao"
    __table_args__ = (UniqueConstraint("item_id", "nome"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    nome: Mapped[str] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    caracteristicas: Mapped[list["Caracteristica"]] = relationship(back_populates="plano", cascade="all, delete-orphan", order_by="Caracteristica.ordem")


class Caracteristica(Base):
    __tablename__ = "plano_inspecao_carac"
    __table_args__ = (UniqueConstraint("plano_id", "nome"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    plano_id: Mapped[int] = mapped_column(ForeignKey("erp.plano_inspecao.id", ondelete="CASCADE"))
    nome: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text, default="variavel")
    unidade: Mapped[str | None] = mapped_column(Text)
    lie: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    lse: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    alvo: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    ordem: Mapped[int] = mapped_column(Integer, default=0)
    plano: Mapped[PlanoInspecao] = relationship(back_populates="caracteristicas")


class Inspecao(Base):
    __tablename__ = "inspecao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    plano_id: Mapped[int] = mapped_column(ForeignKey("erp.plano_inspecao.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    ordem_id: Mapped[int | None] = mapped_column(ForeignKey("erp.ordem_producao.id"))
    lote_id: Mapped[int | None] = mapped_column(ForeignKey("erp.lote.id"))
    ocorrido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    inspetor: Mapped[str | None] = mapped_column(Text)
    resultado: Mapped[str] = mapped_column(Text)
    observacao: Mapped[str | None] = mapped_column(Text)
    medicoes: Mapped[list["Medicao"]] = relationship(back_populates="inspecao", cascade="all, delete-orphan")


class Medicao(Base):
    __tablename__ = "inspecao_medicao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    inspecao_id: Mapped[int] = mapped_column(ForeignKey("erp.inspecao.id", ondelete="CASCADE"))
    carac_id: Mapped[int] = mapped_column(ForeignKey("erp.plano_inspecao_carac.id"))
    valor: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    conforme: Mapped[bool] = mapped_column(Boolean)
    inspecao: Mapped[Inspecao] = relationship(back_populates="medicoes")


class NaoConformidade(Base):
    __tablename__ = "nao_conformidade"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("erp.item.id"))
    ordem_id: Mapped[int | None] = mapped_column(ForeignKey("erp.ordem_producao.id"))
    lote_id: Mapped[int | None] = mapped_column(ForeignKey("erp.lote.id"))
    inspecao_id: Mapped[int | None] = mapped_column(ForeignKey("erp.inspecao.id"))
    descricao: Mapped[str] = mapped_column(Text)
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    disposicao: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="aberta")
    causa: Mapped[str | None] = mapped_column(Text)
    acao_corretiva: Mapped[str | None] = mapped_column(Text)
    aberta_por: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    fechado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
