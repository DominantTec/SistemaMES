from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.domains.cadastros import models as _cad  # noqa: F401
from api.domains.nucleo.db import Base

S = {"schema": "erp"}
STATUS_PV = ("rascunho", "aprovado", "em_producao", "parcial", "atendido", "cancelado")


class PedidoVenda(Base):
    __tablename__ = "pedido_venda"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    numero: Mapped[str] = mapped_column(Text, unique=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("erp.pessoa.id"))
    status: Mapped[str] = mapped_column(Text, default="rascunho")
    emissao: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    entrega_prometida: Mapped[date | None] = mapped_column(Date)
    condicao_pagamento_dias: Mapped[int] = mapped_column(Integer, default=30)
    observacoes: Mapped[str | None] = mapped_column(Text)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    itens: Mapped[list["PedidoVendaItem"]] = relationship(back_populates="pedido", cascade="all, delete-orphan",
                                                          order_by="PedidoVendaItem.linha")


class PedidoVendaItem(Base):
    __tablename__ = "pedido_venda_item"
    __table_args__ = (UniqueConstraint("pedido_id", "linha"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("erp.pedido_venda.id", ondelete="CASCADE"))
    linha: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    preco_unitario: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    desconto_pct: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal(0))
    quantidade_atendida: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    entrega: Mapped[date | None] = mapped_column(Date)
    pedido: Mapped[PedidoVenda] = relationship(back_populates="itens")

    @property
    def subtotal(self) -> Decimal:
        return self.quantidade * self.preco_unitario * (Decimal(1) - self.desconto_pct / Decimal(100))

    @property
    def pendente(self) -> Decimal:
        return self.quantidade - self.quantidade_atendida
