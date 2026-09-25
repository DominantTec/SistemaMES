from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.domains.cadastros import models as _cad  # noqa: F401
from api.domains.estoque import models as _est  # noqa: F401
from api.domains.nucleo.db import Base

S = {"schema": "erp"}


class PedidoCompra(Base):
    __tablename__ = "pedido_compra"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    numero: Mapped[str] = mapped_column(Text, unique=True)
    fornecedor_id: Mapped[int] = mapped_column(ForeignKey("erp.pessoa.id"))
    status: Mapped[str] = mapped_column(Text, default="rascunho")
    emissao: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    previsao_entrega: Mapped[date | None] = mapped_column(Date)
    observacoes: Mapped[str | None] = mapped_column(Text)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    itens: Mapped[list["PedidoCompraItem"]] = relationship(back_populates="pedido", cascade="all, delete-orphan",
                                                           order_by="PedidoCompraItem.linha")


class PedidoCompraItem(Base):
    __tablename__ = "pedido_compra_item"
    __table_args__ = (UniqueConstraint("pedido_id", "linha"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("erp.pedido_compra.id", ondelete="CASCADE"))
    linha: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    preco_unitario: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    quantidade_recebida: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    previsao: Mapped[date | None] = mapped_column(Date)
    pedido: Mapped[PedidoCompra] = relationship(back_populates="itens")

    @property
    def subtotal(self) -> Decimal:
        return self.quantidade * self.preco_unitario

    @property
    def pendente(self) -> Decimal:
        return self.quantidade - self.quantidade_recebida


class Recebimento(Base):
    __tablename__ = "recebimento"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("erp.pedido_compra.id"))
    recebido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    nota_fiscal: Mapped[str | None] = mapped_column(Text)
    usuario: Mapped[str | None] = mapped_column(Text)
    observacao: Mapped[str | None] = mapped_column(Text)


class RecebimentoItem(Base):
    __tablename__ = "recebimento_item"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    recebimento_id: Mapped[int] = mapped_column(ForeignKey("erp.recebimento.id", ondelete="CASCADE"))
    pedido_item_id: Mapped[int] = mapped_column(ForeignKey("erp.pedido_compra_item.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    lote_codigo: Mapped[str | None] = mapped_column(Text)
    deposito_id: Mapped[int] = mapped_column(ForeignKey("erp.deposito.id"))
