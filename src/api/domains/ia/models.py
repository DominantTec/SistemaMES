from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.domains.nucleo.db import Base

S = {"schema": "ia"}

NIVEIS = {0: "desligado", 1: "sugere", 2: "aprova-e-executa", 3: "autônomo em faixa segura"}


class ConfigAgente(Base):
    __tablename__ = "config"
    __table_args__ = S
    agente: Mapped[str] = mapped_column(Text, primary_key=True)
    descricao: Mapped[str] = mapped_column(Text)
    nivel_autonomia: Mapped[int] = mapped_column(Integer, default=1)
    limites: Mapped[dict] = mapped_column(JSONB, default=dict)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_por: Mapped[str | None] = mapped_column(Text)


class Conversa(Base):
    __tablename__ = "conversa"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    usuario: Mapped[str] = mapped_column(Text)
    agente: Mapped[str] = mapped_column(ForeignKey("ia.config.agente"))
    titulo: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    mensagens: Mapped[list["Mensagem"]] = relationship(back_populates="conversa", order_by="Mensagem.id", cascade="all, delete-orphan")


class Mensagem(Base):
    __tablename__ = "mensagem"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    conversa_id: Mapped[int] = mapped_column(ForeignKey("ia.conversa.id", ondelete="CASCADE"))
    papel: Mapped[str] = mapped_column(Text)
    conteudo: Mapped[str] = mapped_column(Text)
    ferramentas: Mapped[list | None] = mapped_column(JSONB)
    uso: Mapped[dict | None] = mapped_column(JSONB)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    conversa: Mapped[Conversa] = relationship(back_populates="mensagens")


class Acao(Base):
    __tablename__ = "acao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    conversa_id: Mapped[int | None] = mapped_column(ForeignKey("ia.conversa.id", ondelete="SET NULL"))
    agente: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    parametros: Mapped[dict] = mapped_column(JSONB)
    justificativa: Mapped[str] = mapped_column(Text)
    previa: Mapped[dict | None] = mapped_column(JSONB)
    risco: Mapped[str] = mapped_column(Text, default="medio")
    status: Mapped[str] = mapped_column(Text, default="proposta")
    proposta_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decidida_por: Mapped[str | None] = mapped_column(Text)
    decidida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    automatica: Mapped[bool] = mapped_column(Boolean, default=False)
    resultado: Mapped[dict | None] = mapped_column(JSONB)


class Licao(Base):
    __tablename__ = "licao"
    __table_args__ = S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    agente: Mapped[str] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text)
    evidencia: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default="proposta")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decidida_por: Mapped[str | None] = mapped_column(Text)
