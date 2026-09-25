"""Estoque como LEDGER: saldo é a soma de `movimento_estoque` (imutável no banco: trigger)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Numeric, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from api.domains.cadastros import models as _cad  # noqa: F401  (registra erp.item no metadata para as FKs)
from api.domains.nucleo.db import Base

S = {"schema": "erp"}
ENTRADAS = frozenset({"entrada_compra", "entrada_producao", "transferencia_entrada", "devolucao"})
SAIDAS = frozenset({"saida_venda", "saida_producao", "transferencia_saida"})
LIVRES = frozenset({"ajuste", "inventario"})


class Deposito(Base):
    __tablename__ = "deposito"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, unique=True)
    nome: Mapped[str] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class Lote(Base):
    __tablename__ = "lote"
    __table_args__ = (UniqueConstraint("item_id", "codigo"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    codigo: Mapped[str] = mapped_column(Text)
    fabricado_em: Mapped[date | None] = mapped_column(Date)
    validade: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, default="liberado")
    origem: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MovimentoEstoque(Base):
    __tablename__ = "movimento_estoque"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ocorrido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    deposito_id: Mapped[int] = mapped_column(ForeignKey("erp.deposito.id"))
    lote_id: Mapped[int | None] = mapped_column(ForeignKey("erp.lote.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    tipo: Mapped[str] = mapped_column(Text)
    custo_unitario: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    doc_tipo: Mapped[str | None] = mapped_column(Text)
    doc_id: Mapped[int | None] = mapped_column(BigInteger)
    usuario: Mapped[str | None] = mapped_column(Text)
    observacao: Mapped[str | None] = mapped_column(Text)


class ReservaEstoque(Base):
    __tablename__ = "reserva_estoque"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    deposito_id: Mapped[int] = mapped_column(ForeignKey("erp.deposito.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    doc_tipo: Mapped[str] = mapped_column(Text)
    doc_id: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, default="ativa")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
