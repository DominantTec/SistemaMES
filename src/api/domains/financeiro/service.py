"""Financeiro: contas a receber/pagar, baixas, aging e fluxo de caixa projetado."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.domains.cadastros.models import Pessoa
from api.domains.financeiro.models import Titulo
from api.domains.nucleo import auditoria
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada

D = Decimal
ABERTOS = ("aberto", "parcial")
FORMAS = ("pix", "boleto", "transferencia", "cartao", "dinheiro", "cheque", "compensacao")


def obter(s: Session, titulo_id: int, *, travar: bool = False) -> Titulo:
    """`travar=True` (FOR UPDATE): duas baixas simultâneas do mesmo título não passam as duas."""
    t = s.get(Titulo, titulo_id, with_for_update=travar)
    if t is None:
        raise NaoEncontrado(f"Título {titulo_id} não encontrado")
    return t


def criar(s: Session, *, tipo: str, valor: Decimal, vencimento: date, descricao: str, pessoa_id: Optional[int] = None,
          categoria: Optional[str] = None, origem_tipo: Optional[str] = None, origem_id: Optional[int] = None,
          origem_chave: Optional[str] = None) -> Optional[Titulo]:
    """Cria um título. Com `origem_chave` já existente devolve None (idempotência de handler de evento)."""
    if tipo not in ("receber", "pagar"):
        raise RegraViolada("Tipo deve ser 'receber' ou 'pagar'")
    valor = D(valor)
    if valor <= 0:
        raise RegraViolada("Valor do título deve ser positivo")
    if pessoa_id is not None:
        p = s.get(Pessoa, pessoa_id)
        if p is None:
            raise RegraViolada(f"Pessoa {pessoa_id} inexistente")
        if tipo == "receber" and not p.eh_cliente or tipo == "pagar" and not p.eh_fornecedor:
            raise RegraViolada(f"A pessoa '{p.razao_social}' não é {'cliente' if tipo == 'receber' else 'fornecedor'}")
    t = Titulo(tipo=tipo, pessoa_id=pessoa_id, descricao=descricao, categoria=categoria, valor=valor, vencimento=vencimento,
               origem_tipo=origem_tipo, origem_id=origem_id, origem_chave=origem_chave)
    try:
        with s.begin_nested():
            s.add(t)
    except IntegrityError:
        return None                       # o SAVEPOINT desfez o INSERT (e tirou `t` da sessão)
    return t


def listar(s: Session, *, tipo: Optional[str] = None, status: Optional[str] = None, vencidos: bool = False, pessoa_id: Optional[int] = None,
           limit: int = 200, offset: int = 0, hoje: Optional[date] = None) -> Sequence[Titulo]:
    hoje = hoje or date.today()
    stmt = select(Titulo).order_by(Titulo.vencimento, Titulo.id).limit(limit).offset(offset)
    if tipo:
        stmt = stmt.where(Titulo.tipo == tipo)
    if status:
        stmt = stmt.where(Titulo.status == status)
    if vencidos:
        stmt = stmt.where(Titulo.status.in_(ABERTOS), Titulo.vencimento < hoje)
    if pessoa_id:
        stmt = stmt.where(Titulo.pessoa_id == pessoa_id)
    return s.scalars(stmt).all()


def baixar(s: Session, titulo_id: int, *, valor: Optional[Decimal] = None, data: Optional[date] = None, forma: Optional[str] = None,
           usuario: Optional[str] = None) -> Titulo:
    """Baixa total (valor omitido) ou parcial. Não aceita pagar mais que o saldo."""
    t = obter(s, titulo_id, travar=True)
    if t.status not in ABERTOS:
        raise Conflito(f"Título '{t.status}' não aceita baixa")
    if forma is not None and forma not in FORMAS:
        raise RegraViolada(f"Forma de pagamento inválida: {forma}", validas=list(FORMAS))
    valor = t.saldo if valor is None else D(valor)
    if valor <= 0 or valor > t.saldo:
        raise RegraViolada(f"Valor inválido: saldo é {t.saldo}", saldo=float(t.saldo))
    t.valor_pago += valor
    t.pago_em, t.forma_pagamento = data or date.today(), forma or t.forma_pagamento
    t.status = "pago" if t.saldo == 0 else "parcial"
    auditoria.registrar(s, usuario=usuario, acao="baixar", entidade="titulo", entidade_id=t.id, detalhes={"valor": float(valor), "tipo": t.tipo})
    s.flush()
    return t


def cancelar(s: Session, titulo_id: int, usuario: Optional[str] = None) -> Titulo:
    t = obter(s, titulo_id, travar=True)
    if t.status not in ABERTOS or t.valor_pago > 0:
        raise Conflito("Só título aberto e sem baixas pode ser cancelado")
    t.status = "cancelado"
    auditoria.registrar(s, usuario=usuario, acao="cancelar", entidade="titulo", entidade_id=t.id)
    s.flush()
    return t


def resumo(s: Session, hoje: Optional[date] = None) -> dict:
    """Totais em aberto e vencidos + aging (a vencer, 1-30, 31-60, 61+ dias de atraso) por tipo."""
    hoje = hoje or date.today()
    out: dict = {}
    for tipo in ("receber", "pagar"):
        ab = s.scalars(select(Titulo).where(Titulo.tipo == tipo, Titulo.status.in_(ABERTOS))).all()
        faixas = {"a_vencer": D(0), "1_30": D(0), "31_60": D(0), "61_mais": D(0)}
        for t in ab:
            atraso = (hoje - t.vencimento).days
            k = "a_vencer" if atraso <= 0 else "1_30" if atraso <= 30 else "31_60" if atraso <= 60 else "61_mais"
            faixas[k] += t.saldo
        out[tipo] = {"em_aberto": float(sum((t.saldo for t in ab), D(0))), "vencido": float(sum(v for k, v in faixas.items() if k != "a_vencer")),
                     "titulos": len(ab), "aging": {k: float(v) for k, v in faixas.items()}}
    out["saldo_liquido"] = out["receber"]["em_aberto"] - out["pagar"]["em_aberto"]
    return out


def fluxo_caixa(s: Session, *, dias: int = 90, passo: int = 7, saldo_inicial: Decimal = D(0), hoje: Optional[date] = None) -> list[dict]:
    """Projeção por janelas de `passo` dias: entradas (a receber) e saídas (a pagar) pelo VENCIMENTO, saldo acumulado.
    Títulos vencidos entram na 1ª janela (é dinheiro que deveria ter entrado/saído)."""
    hoje = hoje or date.today()
    if not 1 <= dias <= 730 or not 1 <= passo <= 90:
        raise RegraViolada("dias deve estar em 1–730 e passo em 1–90")
    ab = s.scalars(select(Titulo).where(Titulo.status.in_(ABERTOS))).all()
    n = -(-dias // passo)
    jan = [{"de": hoje + timedelta(days=i * passo), "ate": hoje + timedelta(days=(i + 1) * passo - 1), "entradas": D(0), "saidas": D(0)} for i in range(n)]
    for t in ab:
        idx = max(0, (t.vencimento - hoje).days // passo)
        if idx < n:
            jan[idx]["entradas" if t.tipo == "receber" else "saidas"] += t.saldo
    saldo, out = D(saldo_inicial), []
    for j in jan:
        saldo += j["entradas"] - j["saidas"]
        out.append({"de": j["de"], "ate": j["ate"], "entradas": float(j["entradas"]), "saidas": float(j["saidas"]),
                    "liquido": float(j["entradas"] - j["saidas"]), "saldo_acumulado": float(saldo)})
    return out
