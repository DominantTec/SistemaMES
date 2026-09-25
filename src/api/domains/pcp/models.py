from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.domains.cadastros import models as _cad  # noqa: F401
from api.domains.comercial import models as _com  # noqa: F401
from api.domains.nucleo.db import Base

S = {"schema": "erp"}
STATUS_ABERTOS = ("planejada", "firme", "liberada", "em_execucao")


class OrdemProducao(Base):
    __tablename__ = "ordem_producao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    numero: Mapped[str] = mapped_column(Text, unique=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    quantidade_produzida: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    quantidade_refugo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    status: Mapped[str] = mapped_column(Text, default="planejada")
    prioridade: Mapped[int] = mapped_column(Integer, default=0)
    origem: Mapped[str] = mapped_column(Text, default="manual")
    pedido_venda_id: Mapped[int | None] = mapped_column(ForeignKey("erp.pedido_venda.id"))
    bom_id: Mapped[int | None] = mapped_column(ForeignKey("erp.bom.id"))
    roteiro_id: Mapped[int | None] = mapped_column(ForeignKey("erp.roteiro.id"))
    necessario_em: Mapped[date | None] = mapped_column(Date)
    inicio_planejado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fim_planejado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    inicio_real: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fim_real: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    id_ordem_legado: Mapped[int | None] = mapped_column(Integer)
    observacoes: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    operacoes: Mapped[list["OrdemOperacao"]] = relationship(back_populates="ordem", cascade="all, delete-orphan",
                                                            order_by="OrdemOperacao.sequencia")

    @property
    def restante(self) -> Decimal:
        return max(self.quantidade - self.quantidade_produzida, Decimal(0))


class OrdemOperacao(Base):
    __tablename__ = "ordem_operacao"
    __table_args__ = (UniqueConstraint("ordem_id", "sequencia"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ordem_id: Mapped[int] = mapped_column(ForeignKey("erp.ordem_producao.id", ondelete="CASCADE"))
    sequencia: Mapped[int] = mapped_column(Integer)
    centro_trabalho_id: Mapped[int] = mapped_column(ForeignKey("erp.centro_trabalho.id"))
    descricao: Mapped[str] = mapped_column(Text, default="")
    setup_min: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal(0))
    ciclo_seg: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal(0))
    fator_item: Mapped[Decimal] = mapped_column(Numeric(24, 10), default=Decimal(1))   # congelado do roteiro na criação da OP
    quantidade_boa: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    quantidade_refugo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    status: Mapped[str] = mapped_column(Text, default="pendente")
    inicio_planejado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fim_planejado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    inicio_real: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fim_real: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ordem: Mapped[OrdemProducao] = relationship(back_populates="operacoes")

    @property
    def medida_boa(self) -> Decimal:
        """Boas na unidade da MÁQUINA (m, kg…): o que o operador lê no painel. `quantidade_boa` está na unidade do item."""
        return (self.quantidade_boa / (self.fator_item or Decimal(1))).quantize(Decimal("0.0001"))

    @property
    def medida_refugo(self) -> Decimal:
        return (self.quantidade_refugo / (self.fator_item or Decimal(1))).quantize(Decimal("0.0001"))


class Apontamento(Base):
    __tablename__ = "apontamento"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ocorrido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    operacao_id: Mapped[int] = mapped_column(ForeignKey("erp.ordem_operacao.id"))
    quantidade_boa: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    quantidade_refugo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    origem: Mapped[str] = mapped_column(Text, default="manual")
    usuario: Mapped[str | None] = mapped_column(Text)
    observacao: Mapped[str | None] = mapped_column(Text)
    # o que foi lançado na unidade da máquina (m, kg…) e o delta bruto do contador (MES); quantidade_* já está na unidade do ITEM
    medida_boa: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    medida_refugo: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unidade_medida: Mapped[str | None] = mapped_column(Text)
    contador_boa: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    contador_refugo: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))


class MesLeitura(Base):
    """Última leitura BRUTA do contador da máquina por operação: o delta vem daqui (e um contador reiniciado no CLP é detectado)."""
    __tablename__ = "mes_leitura"
    __table_args__ = S
    operacao_id: Mapped[int] = mapped_column(ForeignKey("erp.ordem_operacao.id", ondelete="CASCADE"), primary_key=True)
    ultimo_boa: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    ultimo_refugo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MrpExecucao(Base):
    __tablename__ = "mrp_execucao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    usuario: Mapped[str | None] = mapped_column(Text)
    horizonte_dias: Mapped[int] = mapped_column(Integer)
    parametros: Mapped[dict | None] = mapped_column(JSONB)
    resumo: Mapped[dict | None] = mapped_column(JSONB)


class MrpSugestao(Base):
    __tablename__ = "mrp_sugestao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    execucao_id: Mapped[int] = mapped_column(ForeignKey("erp.mrp_execucao.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    tipo: Mapped[str] = mapped_column(Text)
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    liberar_em: Mapped[date] = mapped_column(Date)
    necessario_em: Mapped[date] = mapped_column(Date)
    atrasada: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(Text, default="sugerida")
    documento_id: Mapped[int | None] = mapped_column(BigInteger)
    detalhes: Mapped[dict | None] = mapped_column(JSONB)
