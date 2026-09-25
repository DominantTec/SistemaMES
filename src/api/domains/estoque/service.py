"""Serviço de estoque. Todo saldo nasce de movimentos; nada é editado — corrige-se com novo movimento."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from api.domains.cadastros.models import Item
from api.domains.estoque.eventos import EstoqueMovimentado
from api.domains.estoque.models import (ENTRADAS, LIVRES, SAIDAS, Deposito, Lote, MovimentoEstoque, ReservaEstoque)
from api.domains.nucleo import outbox
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada

D = Decimal


class SaldoInsuficiente(RegraViolada):
    pass


def custo_medio(s: Session, item_id: int) -> Decimal:
    """Custo médio ponderado das ENTRADAS com custo informado (compra/produção). Sem histórico: custo padrão do cadastro."""
    row = s.execute(select(func.sum(MovimentoEstoque.quantidade * MovimentoEstoque.custo_unitario), func.sum(MovimentoEstoque.quantidade))
                    .where(MovimentoEstoque.item_id == item_id, MovimentoEstoque.quantidade > 0, MovimentoEstoque.custo_unitario.is_not(None))).one()
    if row[1] and row[1] > 0:
        return row[0] / row[1]
    it = s.get(Item, item_id)
    return it.custo_padrao if it else D(0)


def deposito_padrao(s: Session) -> Deposito:
    d = s.scalar(select(Deposito).where(Deposito.ativo).order_by(Deposito.id).limit(1))
    if d is None:
        raise RegraViolada("Nenhum depósito ativo cadastrado")
    return d


_CHAVE_ITEM = 7_300_000_000_000            # espaço de chaves dos advisory locks de estoque (por item)


def _travar_um(s: Session, item_id: int) -> None:
    s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _CHAVE_ITEM + int(item_id)})


def _item_travado(s: Session, item_id: int) -> Item:
    """Trava o ESTOQUE do item até o fim da transação (advisory lock): serializa movimentos/reservas concorrentes do MESMO item
    (evita saldo negativo e reserva em dobro por corrida). Advisory e não `FOR UPDATE` na linha do item: linha travada também
    bloqueia FKs (KEY SHARE) e produzia deadlock entre OPs que compartilham matéria-prima."""
    _travar_um(s, item_id)
    it = s.get(Item, item_id)
    if it is None:
        raise NaoEncontrado(f"Item {item_id} não encontrado")
    return it


def travar_itens(s: Session, item_ids) -> None:
    """Trava o estoque de VÁRIOS itens sempre em ordem de id: quem mexe em muitos itens (backflush, expedição, reservas, recebimento)
    não entra em deadlock com outra transação que mexe nos mesmos itens, e o "disponível" lido depois é o verdadeiro."""
    for i in sorted(set(item_ids)):
        _travar_um(s, i)


def saldo(s: Session, item_id: int, deposito_id: Optional[int] = None, lote_id: Optional[int] = None) -> Decimal:
    stmt = select(func.coalesce(func.sum(MovimentoEstoque.quantidade), 0)).where(MovimentoEstoque.item_id == item_id)
    if deposito_id is not None:
        stmt = stmt.where(MovimentoEstoque.deposito_id == deposito_id)
    if lote_id is not None:
        stmt = stmt.where(MovimentoEstoque.lote_id == lote_id)
    return s.scalar(stmt)


def reservado(s: Session, item_id: int, deposito_id: Optional[int] = None) -> Decimal:
    stmt = select(func.coalesce(func.sum(ReservaEstoque.quantidade), 0)).where(
        ReservaEstoque.item_id == item_id, ReservaEstoque.status == "ativa")
    if deposito_id is not None:
        stmt = stmt.where(ReservaEstoque.deposito_id == deposito_id)
    return s.scalar(stmt)


@dataclass
class Posicao:
    item_id: int
    fisico: Decimal
    reservado: Decimal

    @property
    def disponivel(self) -> Decimal:
        return self.fisico - self.reservado


def posicao(s: Session, item_id: int) -> Posicao:
    return Posicao(item_id, saldo(s, item_id), reservado(s, item_id))


def _obter_ou_criar_lote(s: Session, item_id: int, codigo: str, *, validade: Optional[date] = None, origem: Optional[str] = None) -> Lote:
    lote = s.scalar(select(Lote).where(Lote.item_id == item_id, Lote.codigo == codigo))
    if lote is None:
        lote = Lote(item_id=item_id, codigo=codigo, validade=validade, origem=origem)
        s.add(lote)
        s.flush()
    return lote


def _gravar(s: Session, *, item_id: int, deposito_id: int, lote_id: Optional[int], quantidade: Decimal, tipo: str,
            custo_unitario: Optional[Decimal], doc_tipo, doc_id, usuario, observacao) -> MovimentoEstoque:
    m = MovimentoEstoque(item_id=item_id, deposito_id=deposito_id, lote_id=lote_id, quantidade=quantidade, tipo=tipo,
                         custo_unitario=custo_unitario, doc_tipo=doc_tipo, doc_id=doc_id, usuario=usuario, observacao=observacao)
    s.add(m)
    s.flush()
    outbox.registrar(s, EstoqueMovimentado(item_id=item_id, deposito_id=deposito_id, quantidade=float(quantidade), tipo=tipo,
                                           doc_tipo=doc_tipo, doc_id=doc_id))
    return m


def registrar_movimento(s: Session, *, item_id: int, quantidade: Decimal, tipo: str, deposito_id: Optional[int] = None,
                        lote_codigo: Optional[str] = None, validade: Optional[date] = None,
                        custo_unitario: Optional[Decimal] = None, doc_tipo: Optional[str] = None, doc_id: Optional[int] = None,
                        usuario: Optional[str] = None, observacao: Optional[str] = None,
                        permitir_negativo: bool = False) -> list[MovimentoEstoque]:
    """Registra um movimento e devolve a lista de linhas do ledger geradas (saída FEFO pode gerar várias).

    `quantidade`: magnitude POSITIVA para entradas/saídas (o sinal vem do `tipo`); com sinal para `ajuste`/`inventario`.
    """
    quantidade = D(quantidade)
    if tipo in ENTRADAS or tipo in SAIDAS:
        if quantidade <= 0:
            raise RegraViolada(f"'{tipo}' exige quantidade positiva")
        sinal = D(1) if tipo in ENTRADAS else D(-1)
    elif tipo in LIVRES:
        if quantidade == 0:
            raise RegraViolada("Ajuste com quantidade zero")
        sinal = D(1) if quantidade > 0 else D(-1)
        quantidade = abs(quantidade)
    else:
        raise RegraViolada(f"Tipo de movimento desconhecido: {tipo}")

    item = _item_travado(s, item_id)
    dep = s.get(Deposito, deposito_id) if deposito_id else deposito_padrao(s)
    if dep is None or not dep.ativo:
        raise RegraViolada("Depósito inexistente ou inativo")
    comum = dict(item_id=item_id, deposito_id=dep.id, tipo=tipo, custo_unitario=custo_unitario, doc_tipo=doc_tipo,
                 doc_id=doc_id, usuario=usuario, observacao=observacao)

    if sinal > 0:                                                         # ── entrada
        if item.controla_lote:
            if not lote_codigo:
                raise RegraViolada(f"Item '{item.codigo}' controla lote: informe o lote")
            lote = _obter_ou_criar_lote(s, item_id, lote_codigo, validade=validade, origem=doc_tipo)
            return [_gravar(s, lote_id=lote.id, quantidade=quantidade, **comum)]
        return [_gravar(s, lote_id=None, quantidade=quantidade, **comum)]

    # ── saída
    if item.controla_lote and not lote_codigo:
        return _saida_fefo(s, item, dep.id, quantidade, permitir_negativo, comum)
    lote_id = None
    if lote_codigo:
        lote = s.scalar(select(Lote).where(Lote.item_id == item_id, Lote.codigo == lote_codigo))
        if lote is None:
            raise NaoEncontrado(f"Lote '{lote_codigo}' não encontrado para o item {item.codigo}")
        lote_id = lote.id
    disp = saldo(s, item_id, dep.id, lote_id)
    if not permitir_negativo and disp < quantidade:
        raise SaldoInsuficiente(f"Saldo insuficiente de '{item.codigo}': há {disp}, pedido {quantidade}",
                                item_id=item_id, saldo=float(disp), pedido=float(quantidade))
    return [_gravar(s, lote_id=lote_id, quantidade=-quantidade, **comum)]


def _saida_fefo(s: Session, item: Item, dep_id: int, quantidade: Decimal, permitir_negativo: bool, comum: dict) -> list[MovimentoEstoque]:
    """First-Expire-First-Out: consome dos lotes liberados por validade (sem validade por último) e depois por criação."""
    lotes = s.scalars(select(Lote).where(Lote.item_id == item.id, Lote.status == "liberado")
                      .order_by(Lote.validade.asc().nulls_last(), Lote.id)).all()
    restante, gerados = quantidade, []
    for l in lotes:
        disp = saldo(s, item.id, dep_id, l.id)
        if disp <= 0:
            continue
        tomar = min(disp, restante)
        gerados.append(_gravar(s, lote_id=l.id, quantidade=-tomar, **comum))
        restante -= tomar
        if restante == 0:
            break
    if restante > 0:
        if not permitir_negativo:
            raise SaldoInsuficiente(f"Saldo insuficiente (lotes liberados) de '{item.codigo}': faltam {restante}",
                                    item_id=item.id, faltam=float(restante))
        gerados.append(_gravar(s, lote_id=None, quantidade=-restante, **comum))
    return gerados


def transferir(s: Session, *, item_id: int, quantidade: Decimal, origem_id: int, destino_id: int, lote_codigo: Optional[str] = None,
               usuario: Optional[str] = None, observacao: Optional[str] = None) -> tuple[list[MovimentoEstoque], list[MovimentoEstoque]]:
    if origem_id == destino_id:
        raise RegraViolada("Depósito de origem e destino iguais")
    saida = registrar_movimento(s, item_id=item_id, quantidade=quantidade, tipo="transferencia_saida", deposito_id=origem_id,
                                lote_codigo=lote_codigo, usuario=usuario, observacao=observacao)
    entradas = []
    for m in saida:                                   # espelha lote a lote (a saída FEFO pode ter vindo de vários)
        lote = s.get(Lote, m.lote_id) if m.lote_id else None
        entradas += registrar_movimento(s, item_id=item_id, quantidade=-m.quantidade, tipo="transferencia_entrada", deposito_id=destino_id,
                                        lote_codigo=lote.codigo if lote else None, validade=lote.validade if lote else None,
                                        usuario=usuario, observacao=observacao)
    return saida, entradas


def inventario(s: Session, *, item_id: int, deposito_id: int, contado: Decimal, usuario: Optional[str] = None) -> Optional[MovimentoEstoque]:
    """Ajusta o saldo do depósito para a contagem física. Sem diferença → não grava nada."""
    atual = saldo(s, item_id, deposito_id)
    dif = D(contado) - atual
    if contado < 0:
        raise RegraViolada("Contagem negativa")
    if dif == 0:
        return None
    return registrar_movimento(s, item_id=item_id, quantidade=dif, tipo="inventario", deposito_id=deposito_id, usuario=usuario,
                               observacao=f"Inventário: contado {contado}, sistema {atual}", permitir_negativo=True)[0]


# ── Reservas ──────────────────────────────────────────────────────────────────
def reservar(s: Session, *, item_id: int, quantidade: Decimal, doc_tipo: str, doc_id: int, deposito_id: Optional[int] = None,
             permitir_sem_saldo: bool = False) -> ReservaEstoque:
    quantidade = D(quantidade)
    if quantidade <= 0:
        raise RegraViolada("Reserva exige quantidade positiva")
    item = _item_travado(s, item_id)
    dep = deposito_id or deposito_padrao(s).id
    disp = saldo(s, item_id, dep) - reservado(s, item_id, dep)
    if not permitir_sem_saldo and disp < quantidade:
        raise SaldoInsuficiente(f"Disponível insuficiente de '{item.codigo}': {disp}, pedido {quantidade}",
                                item_id=item_id, disponivel=float(disp), pedido=float(quantidade))
    r = ReservaEstoque(item_id=item_id, deposito_id=dep, quantidade=quantidade, doc_tipo=doc_tipo, doc_id=doc_id)
    s.add(r)
    s.flush()
    return r


def cancelar_reservas(s: Session, doc_tipo: str, doc_id: int) -> int:
    rs = s.scalars(select(ReservaEstoque).where(ReservaEstoque.doc_tipo == doc_tipo, ReservaEstoque.doc_id == doc_id,
                                                ReservaEstoque.status == "ativa")).all()
    for r in rs:
        r.status = "cancelada"
    s.flush()
    return len(rs)


def cancelar_reserva(s: Session, reserva_id: int) -> ReservaEstoque:
    r = s.get(ReservaEstoque, reserva_id)
    if r is None:
        raise NaoEncontrado("Reserva não encontrada")
    if r.status != "ativa":
        raise Conflito(f"Reserva já está '{r.status}'")
    r.status = "cancelada"
    s.flush()
    return r


def consumir_reservas(s: Session, doc_tipo: str, doc_id: int) -> int:
    rs = s.scalars(select(ReservaEstoque).where(ReservaEstoque.doc_tipo == doc_tipo, ReservaEstoque.doc_id == doc_id,
                                                ReservaEstoque.status == "ativa")).all()
    for r in rs:
        r.status = "consumida"
    s.flush()
    return len(rs)


# ── Consultas ─────────────────────────────────────────────────────────────────
def posicoes(s: Session, *, q: Optional[str] = None, abaixo_minimo: bool = False, tipo: Optional[str] = None,
             limit: int = 200, offset: int = 0) -> list[dict]:
    """Posição de todos os itens ativos (físico, reservado, disponível, mínimo) — uma consulta só."""
    fisico = select(MovimentoEstoque.item_id, func.sum(MovimentoEstoque.quantidade).label("f")).group_by(MovimentoEstoque.item_id).subquery()
    resv = (select(ReservaEstoque.item_id, func.sum(ReservaEstoque.quantidade).label("r")).where(ReservaEstoque.status == "ativa")
            .group_by(ReservaEstoque.item_id).subquery())
    f, r = func.coalesce(fisico.c.f, 0), func.coalesce(resv.c.r, 0)
    stmt = (select(Item, f.label("fisico"), r.label("reservado"), (f - r).label("disponivel"))
            .outerjoin(fisico, fisico.c.item_id == Item.id).outerjoin(resv, resv.c.item_id == Item.id)
            .where(Item.ativo, Item.tipo != "servico").order_by(Item.codigo).limit(limit).offset(offset))
    if q:
        stmt = stmt.where(Item.codigo.ilike(f"%{q}%") | Item.descricao.ilike(f"%{q}%"))
    if tipo:
        stmt = stmt.where(Item.tipo == tipo)
    if abaixo_minimo:
        stmt = stmt.where((f - r) < Item.estoque_minimo)
    return [{"item": it, "fisico": fi, "reservado": re, "disponivel": di, "abaixo_minimo": di < it.estoque_minimo}
            for it, fi, re, di in s.execute(stmt).all()]


def saldos_por_local(s: Session, item_id: int) -> list[dict]:
    stmt = (select(MovimentoEstoque.deposito_id, MovimentoEstoque.lote_id, func.sum(MovimentoEstoque.quantidade))
            .where(MovimentoEstoque.item_id == item_id).group_by(MovimentoEstoque.deposito_id, MovimentoEstoque.lote_id)
            .having(func.sum(MovimentoEstoque.quantidade) != 0))
    return [{"deposito_id": d, "lote_id": l, "saldo": q} for d, l, q in s.execute(stmt).all()]


def movimentos(s: Session, *, item_id: Optional[int] = None, doc_tipo: Optional[str] = None, doc_id: Optional[int] = None,
               limit: int = 100, offset: int = 0) -> Sequence[MovimentoEstoque]:
    stmt = select(MovimentoEstoque).order_by(MovimentoEstoque.id.desc()).limit(limit).offset(offset)
    if item_id:
        stmt = stmt.where(MovimentoEstoque.item_id == item_id)
    if doc_tipo:
        stmt = stmt.where(MovimentoEstoque.doc_tipo == doc_tipo)
    if doc_id:
        stmt = stmt.where(MovimentoEstoque.doc_id == doc_id)
    return s.scalars(stmt).all()


def criar_deposito(s: Session, codigo: str, nome: str) -> Deposito:
    if s.scalar(select(Deposito).where(Deposito.codigo == codigo)):
        raise Conflito(f"Já existe depósito '{codigo}'")
    d = Deposito(codigo=codigo, nome=nome)
    s.add(d)
    s.flush()
    return d


def alterar_status_lote(s: Session, lote_id: int, status: str) -> Lote:
    if status not in ("liberado", "bloqueado", "quarentena"):
        raise RegraViolada("Status de lote inválido")
    l = s.get(Lote, lote_id)
    if l is None:
        raise NaoEncontrado("Lote não encontrado")
    l.status = status
    s.flush()
    return l
