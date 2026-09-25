"""Cadastros mestres: pessoas (cliente/fornecedor), itens, BOM, centros de trabalho, roteiros."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.domains.nucleo.db import Base

S = {"schema": "erp"}
TIPOS_ITEM = ("materia_prima", "semiacabado", "acabado", "insumo", "embalagem", "servico")
POLITICAS = ("mrp", "min_max", "sob_encomenda")


class UnidadeMedida(Base):
    __tablename__ = "unidade_medida"
    __table_args__ = S
    codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    descricao: Mapped[str] = mapped_column(Text)


class Pessoa(Base):
    __tablename__ = "pessoa"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    razao_social: Mapped[str] = mapped_column(Text)
    nome_fantasia: Mapped[str | None] = mapped_column(Text)
    documento: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    telefone: Mapped[str | None] = mapped_column(Text)
    cidade: Mapped[str | None] = mapped_column(Text)
    uf: Mapped[str | None] = mapped_column(Text)
    eh_cliente: Mapped[bool] = mapped_column(Boolean, default=False)
    eh_fornecedor: Mapped[bool] = mapped_column(Boolean, default=False)
    condicao_pagamento_dias: Mapped[int] = mapped_column(Integer, default=30)
    prazo_entrega_dias: Mapped[int] = mapped_column(Integer, default=7)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Item(Base):
    __tablename__ = "item"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, unique=True)
    descricao: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    unidade: Mapped[str] = mapped_column(ForeignKey("erp.unidade_medida.codigo"))
    ncm: Mapped[str | None] = mapped_column(Text)
    custo_padrao: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    preco_venda: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    estoque_minimo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    estoque_seguranca: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    lead_time_dias: Mapped[int] = mapped_column(Integer, default=0)
    lote_minimo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    lote_multiplo: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    politica: Mapped[str] = mapped_column(Text, default="mrp")
    controla_lote: Mapped[bool] = mapped_column(Boolean, default=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class Bom(Base):
    __tablename__ = "bom"
    __table_args__ = (UniqueConstraint("item_id", "revisao"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    revisao: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(Text, default="rascunho")
    quantidade_base: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(1))
    linhas: Mapped[list["BomLinha"]] = relationship(back_populates="bom", cascade="all, delete-orphan", order_by="BomLinha.ordem")


class BomLinha(Base):
    __tablename__ = "bom_linha"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bom_id: Mapped[int] = mapped_column(ForeignKey("erp.bom.id", ondelete="CASCADE"))
    componente_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    perda_pct: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal(0))
    ordem: Mapped[int] = mapped_column(Integer, default=0)
    bom: Mapped[Bom] = relationship(back_populates="linhas")


class CentroTrabalho(Base):
    __tablename__ = "centro_trabalho"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, unique=True)
    nome: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text, default="maquina")
    id_ihm: Mapped[int | None] = mapped_column(Integer)          # FK real no banco → tb_ihm (chão de fábrica legado)
    capacidade_horas_dia: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal(8))
    eficiencia_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal(85))
    custo_hora: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal(0))
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    # resultado da máquina: em que grandeza ela mede (peça, m, kg, m²…) e quanto vale cada pulso do contador nessa grandeza
    unidade_saida: Mapped[str] = mapped_column(ForeignKey("erp.unidade_medida.codigo"), default="UN")
    fator_contador: Mapped[Decimal] = mapped_column(Numeric(24, 10), default=Decimal(1))


class Roteiro(Base):
    __tablename__ = "roteiro"
    __table_args__ = (UniqueConstraint("item_id", "revisao"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("erp.item.id"))
    revisao: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(Text, default="rascunho")
    operacoes: Mapped[list["RoteiroOperacao"]] = relationship(
        back_populates="roteiro", cascade="all, delete-orphan", order_by="RoteiroOperacao.sequencia")


class RoteiroOperacao(Base):
    __tablename__ = "roteiro_operacao"
    __table_args__ = (UniqueConstraint("roteiro_id", "sequencia"), S)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    roteiro_id: Mapped[int] = mapped_column(ForeignKey("erp.roteiro.id", ondelete="CASCADE"))
    sequencia: Mapped[int] = mapped_column(Integer)
    centro_trabalho_id: Mapped[int] = mapped_column(ForeignKey("erp.centro_trabalho.id"))
    descricao: Mapped[str] = mapped_column(Text, default="")
    setup_min: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal(0))
    ciclo_seg: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal(0))
    fator_item: Mapped[Decimal] = mapped_column(Numeric(24, 10), default=Decimal(1))   # unidades do ITEM por 1 unidade de saída da máquina
    roteiro: Mapped[Roteiro] = relationship(back_populates="operacoes")
