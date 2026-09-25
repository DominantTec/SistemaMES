from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Numeric, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from api.domains.cadastros import models as _cad  # noqa: F401
from api.domains.nucleo.db import Base


class Titulo(Base):
    __tablename__ = "titulo"
    __table_args__ = {"schema": "erp"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tipo: Mapped[str] = mapped_column(Text)                         # 'receber' | 'pagar'
    pessoa_id: Mapped[int | None] = mapped_column(ForeignKey("erp.pessoa.id"))
    descricao: Mapped[str] = mapped_column(Text)
    categoria: Mapped[str | None] = mapped_column(Text)
    valor: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    vencimento: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, default="aberto")
    valor_pago: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    pago_em: Mapped[date | None] = mapped_column(Date)
    forma_pagamento: Mapped[str | None] = mapped_column(Text)
    origem_tipo: Mapped[str | None] = mapped_column(Text)
    origem_id: Mapped[int | None] = mapped_column(BigInteger)
    origem_chave: Mapped[str | None] = mapped_column(Text, unique=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def saldo(self) -> Decimal:
        return self.valor - self.valor_pago
