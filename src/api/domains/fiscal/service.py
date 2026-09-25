"""Fiscal: nota fiscal emitida por um PROVEDOR externo atrás da interface `EmissorFiscal`.

Decisão de projeto: o PCP não implementa SEFAZ nem cálculo de tributos (NCM/CFOP/CST/ICMS/IPI/PIS/COFINS variam por regime, UF e
operação, e mudam por lei). Ele prepara os dados da venda, entrega ao emissor e guarda o resultado (número, chave, protocolo).

`EmissorSimulado` (padrão, ambiente de homologação) devolve autorizações fictícias — serve para desenvolver o fluxo ponta a ponta.
Para produção, implemente `EmissorFiscal` para o provedor contratado (ex.: Focus NFe, PlugNotas, eNotas) e ative com
`FISCAL_PROVEDOR`; é preciso certificado digital, credenciais e a configuração tributária do provedor — nada disso é feito aqui.
"""
from __future__ import annotations

import os
import random
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Protocol

from sqlalchemy import BigInteger, DateTime, ForeignKey, Numeric, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from api.domains.cadastros.models import Item, Pessoa
from api.domains.comercial import service as vendas
from api.domains.nucleo import auditoria
from api.domains.nucleo.db import Base
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada

D = Decimal


class NotaFiscal(Base):
    __tablename__ = "nota_fiscal"
    __table_args__ = {"schema": "erp"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tipo: Mapped[str] = mapped_column(Text, default="nfe")
    pedido_venda_id: Mapped[int | None] = mapped_column(ForeignKey("erp.pedido_venda.id"))
    cliente_id: Mapped[int] = mapped_column(ForeignKey("erp.pessoa.id"))
    valor_total: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    itens: Mapped[list] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default="rascunho")
    ambiente: Mapped[str] = mapped_column(Text, default="homologacao")
    numero: Mapped[str | None] = mapped_column(Text)
    serie: Mapped[str | None] = mapped_column(Text)
    chave_acesso: Mapped[str | None] = mapped_column(Text, unique=True)
    protocolo: Mapped[str | None] = mapped_column(Text)
    mensagem: Mapped[str | None] = mapped_column(Text)
    provedor: Mapped[str | None] = mapped_column(Text)
    emitida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmissorFiscal(Protocol):
    nome: str
    ambiente: str

    def emitir(self, nota: dict) -> dict: ...          # {"status": autorizada|rejeitada, numero, serie, chave, protocolo, mensagem}
    def cancelar(self, chave: str, justificativa: str) -> dict: ...


class EmissorSimulado:
    nome, ambiente = "simulado", "homologacao"

    def __init__(self):
        self._seq = 0

    def emitir(self, nota: dict) -> dict:
        if not nota["destinatario"].get("documento"):
            return {"status": "rejeitada", "mensagem": "Rejeição 208: CNPJ/CPF do destinatário não informado"}
        self._seq += 1
        return {"status": "autorizada", "numero": str(random.randint(1000, 9999) + self._seq), "serie": "1",
                "chave": "".join(random.choices("0123456789", k=44)), "protocolo": "".join(random.choices("0123456789", k=15)),
                "mensagem": "Autorizado o uso da NF-e (SIMULADO — sem valor fiscal)"}

    def cancelar(self, chave: str, justificativa: str) -> dict:
        return {"status": "cancelada", "mensagem": "Cancelamento homologado (SIMULADO)"}


def get_emissor() -> EmissorFiscal:
    prov = os.getenv("FISCAL_PROVEDOR", "simulado").lower()
    if prov == "simulado":
        return EmissorSimulado()
    raise RegraViolada(f"Provedor fiscal '{prov}' não implementado. Implemente EmissorFiscal e registre-o em fiscal/service.get_emissor().")


def obter(s: Session, nota_id: int) -> NotaFiscal:
    n = s.get(NotaFiscal, nota_id)
    if n is None:
        raise NaoEncontrado(f"Nota {nota_id} não encontrada")
    return n


def listar(s: Session, status: Optional[str] = None, limit: int = 100):
    stmt = select(NotaFiscal).order_by(NotaFiscal.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(NotaFiscal.status == status)
    return s.scalars(stmt).all()


def preparar_do_pedido(s: Session, pedido_id: int) -> NotaFiscal:
    """Monta o RASCUNHO da nota com o que foi EXPEDIDO do pedido (não o pedido inteiro)."""
    p = vendas.obter(s, pedido_id)
    cli = s.get(Pessoa, p.cliente_id)
    ja = s.scalar(select(func.coalesce(func.sum(NotaFiscal.valor_total), 0)).where(NotaFiscal.pedido_venda_id == p.id, NotaFiscal.status.in_(("rascunho", "autorizada"))))
    itens, total = [], D(0)
    for i in p.itens:
        if i.quantidade_atendida <= 0:
            continue
        it = s.get(Item, i.item_id)
        v = i.quantidade_atendida * i.preco_unitario * (D(1) - i.desconto_pct / D(100))
        total += v
        itens.append({"codigo": it.codigo, "descricao": it.descricao, "ncm": it.ncm, "unidade": it.unidade, "quantidade": float(i.quantidade_atendida),
                      "valor_unitario": float(i.preco_unitario), "desconto_pct": float(i.desconto_pct), "valor_total": float(v)})
    if not itens:
        raise RegraViolada("O pedido ainda não teve expedição: não há o que faturar")
    if total - D(ja) <= 0:
        raise Conflito("Tudo o que foi expedido deste pedido já está em nota")
    nota = NotaFiscal(pedido_venda_id=p.id, cliente_id=cli.id, valor_total=total - D(ja), itens=itens)
    s.add(nota)
    s.flush()
    return nota


def emitir(s: Session, nota_id: int, usuario: str, emissor: Optional[EmissorFiscal] = None) -> NotaFiscal:
    n = obter(s, nota_id)
    if n.status not in ("rascunho", "rejeitada"):
        raise Conflito(f"Nota '{n.status}' não pode ser emitida")
    cli = s.get(Pessoa, n.cliente_id)
    em = emissor or get_emissor()
    r = em.emitir({"tipo": n.tipo, "valor_total": float(n.valor_total), "itens": n.itens,
                   "destinatario": {"razao_social": cli.razao_social, "documento": cli.documento, "uf": cli.uf, "cidade": cli.cidade}})
    n.provedor, n.ambiente, n.mensagem = em.nome, em.ambiente, r.get("mensagem")
    if r["status"] == "autorizada":
        n.status, n.numero, n.serie, n.chave_acesso, n.protocolo = "autorizada", r["numero"], r.get("serie"), r["chave"], r["protocolo"]
        n.emitida_em = datetime.now(timezone.utc)
    else:
        n.status = "rejeitada"
    auditoria.registrar(s, usuario=usuario, acao=f"nota:{n.status}", entidade="nota_fiscal", entidade_id=n.id, detalhes={"mensagem": n.mensagem})
    s.flush()
    return n


def cancelar(s: Session, nota_id: int, usuario: str, justificativa: str, emissor: Optional[EmissorFiscal] = None) -> NotaFiscal:
    n = obter(s, nota_id)
    if n.status != "autorizada":
        raise Conflito("Só nota autorizada pode ser cancelada")
    if len(justificativa.strip()) < 15:
        raise RegraViolada("A justificativa de cancelamento exige ao menos 15 caracteres (exigência da SEFAZ)")
    r = (emissor or get_emissor()).cancelar(n.chave_acesso, justificativa)
    if r["status"] != "cancelada":
        raise RegraViolada(f"O provedor recusou o cancelamento: {r.get('mensagem')}")
    n.status, n.mensagem = "cancelada", r.get("mensagem")
    auditoria.registrar(s, usuario=usuario, acao="nota:cancelada", entidade="nota_fiscal", entidade_id=n.id, detalhes={"justificativa": justificativa})
    s.flush()
    return n
