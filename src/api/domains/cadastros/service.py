"""Serviço de cadastros. Só regra + persistência; nada de HTTP."""
from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.domains.cadastros import bom as motor_bom
from api.domains.cadastros.models import (Bom, BomLinha, CentroTrabalho, Item, Pessoa, Roteiro, RoteiroOperacao,
                                          UnidadeMedida)
from api.domains.cadastros.schemas import BomIn, CentroIn, ItemIn, PessoaIn, RoteiroIn
from api.domains.nucleo.erros import Conflito, NaoEncontrado, RegraViolada


def _obter(s: Session, modelo, id_: int, nome: str):
    obj = s.get(modelo, id_)
    if obj is None:
        raise NaoEncontrado(f"{nome} {id_} não encontrado(a)")
    return obj


@contextmanager
def _conflito(s: Session, msg_conflito: str):
    """Roda o bloco (add/setattr) e o flush dentro de um SAVEPOINT: violação de unicidade vira `Conflito` sem invalidar a sessão."""
    try:
        with s.begin_nested():
            yield
    except IntegrityError as e:
        for obj in list(s.new):          # o SAVEPOINT desfez o INSERT; tira o objeto pendente
            s.expunge(obj)
        s.expire_all()                   # e descarta alterações em memória de objetos já carregados
        raise Conflito(msg_conflito, banco=str(e.orig).splitlines()[0]) from e


# ── Pessoas ───────────────────────────────────────────────────────────────────
def listar_pessoas(s: Session, *, q: str | None = None, papel: str | None = None, ativo: bool | None = True,
                   limit: int = 100, offset: int = 0) -> Sequence[Pessoa]:
    stmt = select(Pessoa).order_by(Pessoa.razao_social).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(Pessoa.razao_social.ilike(f"%{q}%") | Pessoa.nome_fantasia.ilike(f"%{q}%") | Pessoa.documento.ilike(f"%{q}%"))
    if papel == "cliente":
        stmt = stmt.where(Pessoa.eh_cliente)
    elif papel == "fornecedor":
        stmt = stmt.where(Pessoa.eh_fornecedor)
    if ativo is not None:
        stmt = stmt.where(Pessoa.ativo == ativo)
    return s.scalars(stmt).all()


def criar_pessoa(s: Session, dados: PessoaIn) -> Pessoa:
    if not (dados.eh_cliente or dados.eh_fornecedor):
        raise RegraViolada("A pessoa precisa ser cliente e/ou fornecedor")
    p = Pessoa(**dados.model_dump())
    with _conflito(s, "Já existe pessoa com este documento"):
        s.add(p)
    return p


def atualizar_pessoa(s: Session, id_: int, dados: PessoaIn) -> Pessoa:
    p = _obter(s, Pessoa, id_, "Pessoa")
    if not (dados.eh_cliente or dados.eh_fornecedor):
        raise RegraViolada("A pessoa precisa ser cliente e/ou fornecedor")
    with _conflito(s, "Já existe pessoa com este documento"):
        for k, v in dados.model_dump().items():
            setattr(p, k, v)
    return p


def obter_pessoa(s: Session, id_: int) -> Pessoa:
    return _obter(s, Pessoa, id_, "Pessoa")


# ── Itens ─────────────────────────────────────────────────────────────────────
def listar_unidades(s: Session) -> Sequence[UnidadeMedida]:
    return s.scalars(select(UnidadeMedida).order_by(UnidadeMedida.codigo)).all()


def listar_itens(s: Session, *, q: str | None = None, tipo: str | None = None, ativo: bool | None = True,
                 limit: int = 100, offset: int = 0) -> Sequence[Item]:
    stmt = select(Item).order_by(Item.codigo).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(Item.codigo.ilike(f"%{q}%") | Item.descricao.ilike(f"%{q}%"))
    if tipo:
        stmt = stmt.where(Item.tipo == tipo)
    if ativo is not None:
        stmt = stmt.where(Item.ativo == ativo)
    return s.scalars(stmt).all()


def obter_item(s: Session, id_: int) -> Item:
    return _obter(s, Item, id_, "Item")


def _checar_unidade(s: Session, codigo: str) -> None:
    if s.get(UnidadeMedida, codigo) is None:
        raise RegraViolada(f"Unidade '{codigo}' inexistente")


def criar_item(s: Session, dados: ItemIn) -> Item:
    _checar_unidade(s, dados.unidade)
    it = Item(**dados.model_dump())
    with _conflito(s, f"Já existe item com o código '{dados.codigo}'"):
        s.add(it)
    return it


def atualizar_item(s: Session, id_: int, dados: ItemIn) -> Item:
    it = obter_item(s, id_)
    _checar_unidade(s, dados.unidade)
    with _conflito(s, f"Já existe item com o código '{dados.codigo}'"):
        for k, v in dados.model_dump().items():
            setattr(it, k, v)
    return it


# ── BOM ───────────────────────────────────────────────────────────────────────
def _proxima_revisao(s: Session, modelo, item_id: int) -> int:
    ult = s.scalar(select(modelo.revisao).where(modelo.item_id == item_id).order_by(modelo.revisao.desc()).limit(1))
    return (ult or 0) + 1


def criar_bom(s: Session, item_id: int, dados: BomIn) -> Bom:
    item = obter_item(s, item_id)
    if item.tipo in ("materia_prima", "servico"):
        raise RegraViolada(f"Item do tipo '{item.tipo}' não tem BOM")
    ids = [l.componente_id for l in dados.linhas]
    if item_id in ids:
        raise RegraViolada("Um item não pode ser componente de si mesmo")
    if len(set(ids)) != len(ids):
        raise RegraViolada("Componente repetido na BOM — some as quantidades numa linha só")
    existentes = set(s.scalars(select(Item.id).where(Item.id.in_(ids))).all())
    faltando = sorted(set(ids) - existentes)
    if faltando:
        raise RegraViolada("Componentes inexistentes", ids=faltando)
    b = Bom(item_id=item_id, revisao=_proxima_revisao(s, Bom, item_id), quantidade_base=dados.quantidade_base)
    b.linhas = [BomLinha(componente_id=l.componente_id, quantidade=l.quantidade, perda_pct=l.perda_pct, ordem=i)
                for i, l in enumerate(dados.linhas)]
    s.add(b)
    s.flush()
    return b


def bom_vigente(s: Session, item_id: int) -> Optional[Bom]:
    return s.scalar(select(Bom).where(Bom.item_id == item_id, Bom.status == "vigente"))


def listar_boms(s: Session, item_id: int) -> Sequence[Bom]:
    obter_item(s, item_id)
    return s.scalars(select(Bom).where(Bom.item_id == item_id).order_by(Bom.revisao.desc())).all()


def publicar_bom(s: Session, bom_id: int) -> Bom:
    """Torna a revisão vigente (a anterior vira obsoleta). Recusa se a explosão gerar ciclo."""
    b = _obter(s, Bom, bom_id, "BOM")
    if b.status == "obsoleta":
        raise RegraViolada("Revisão obsoleta não pode ser republicada; crie uma nova")
    # valida ciclo simulando a explosão com esta BOM no lugar da vigente
    cache = {b.item_id: _dados(b)}
    motor_bom.explodir(lambda i: cache[i] if i in cache else _dados(bom_vigente(s, i)), b.item_id, Decimal(1))
    s.execute(update(Bom).where(Bom.item_id == b.item_id, Bom.status == "vigente").values(status="obsoleta"))
    b.status = "vigente"
    s.flush()
    return b


def _dados(b: Optional[Bom]) -> Optional[motor_bom.BomDados]:
    if b is None:
        return None
    return motor_bom.BomDados(b.item_id, b.quantidade_base,
                              tuple(motor_bom.LinhaBom(l.componente_id, l.quantidade, l.perda_pct) for l in b.linhas))


def bom_dados_por_id(s: Session, bom_id: int) -> Optional[motor_bom.BomDados]:
    """A revisão EXATA da BOM (a que a OP congelou ao ser criada), não a vigente de hoje."""
    return _dados(s.get(Bom, bom_id))


def obter_bom_dados(s: Session):
    """Devolve `obter_bom(item_id)` com cache por chamada — insumo do motor de explosão/MRP."""
    cache: dict[int, Optional[motor_bom.BomDados]] = {}

    def _obter_bom(item_id: int):
        if item_id not in cache:
            cache[item_id] = _dados(bom_vigente(s, item_id))
        return cache[item_id]
    return _obter_bom


def explodir_item(s: Session, item_id: int, quantidade: Decimal):
    obter_item(s, item_id)
    exp = motor_bom.explodir(obter_bom_dados(s), item_id, quantidade)
    ids = {n.item_id for n in exp.itens}
    itens = {i.id: i for i in s.scalars(select(Item).where(Item.id.in_(ids))).all()} if ids else {}
    return exp, itens


def custo_unitario(s: Session, item_id: int) -> Decimal:
    obter_item(s, item_id)
    custos: dict[int, Decimal] = {}

    def _custo(i: int) -> Decimal:
        if i not in custos:
            custos[i] = obter_item(s, i).custo_padrao
        return custos[i]
    return motor_bom.custo_material(obter_bom_dados(s), _custo, item_id)


# ── Centros de trabalho e roteiros ────────────────────────────────────────────
def listar_centros(s: Session, ativo: bool | None = True) -> Sequence[CentroTrabalho]:
    stmt = select(CentroTrabalho).order_by(CentroTrabalho.codigo)
    if ativo is not None:
        stmt = stmt.where(CentroTrabalho.ativo == ativo)
    return s.scalars(stmt).all()


def criar_centro(s: Session, dados: CentroIn) -> CentroTrabalho:
    _checar_unidade(s, dados.unidade_saida)
    c = CentroTrabalho(**dados.model_dump())
    with _conflito(s, f"Já existe centro de trabalho '{dados.codigo}'"):
        s.add(c)
    return c


def atualizar_centro(s: Session, id_: int, dados: CentroIn) -> CentroTrabalho:
    c = _obter(s, CentroTrabalho, id_, "Centro de trabalho")
    _checar_unidade(s, dados.unidade_saida)
    with _conflito(s, f"Já existe centro de trabalho '{dados.codigo}'"):
        for k, v in dados.model_dump().items():
            setattr(c, k, v)
    return c


def criar_roteiro(s: Session, item_id: int, dados: RoteiroIn) -> Roteiro:
    item = obter_item(s, item_id)
    if item.tipo in ("materia_prima", "servico"):
        raise RegraViolada(f"Item do tipo '{item.tipo}' não tem roteiro")
    seqs = [o.sequencia for o in dados.operacoes]
    if len(set(seqs)) != len(seqs):
        raise RegraViolada("Sequência repetida no roteiro")
    ids = {o.centro_trabalho_id for o in dados.operacoes}
    achados = set(s.scalars(select(CentroTrabalho.id).where(CentroTrabalho.id.in_(ids))).all())
    if ids - achados:
        raise RegraViolada("Centros de trabalho inexistentes", ids=sorted(ids - achados))
    r = Roteiro(item_id=item_id, revisao=_proxima_revisao(s, Roteiro, item_id))
    r.operacoes = [RoteiroOperacao(**o.model_dump()) for o in sorted(dados.operacoes, key=lambda o: o.sequencia)]
    s.add(r)
    s.flush()
    return r


def roteiro_vigente(s: Session, item_id: int) -> Optional[Roteiro]:
    return s.scalar(select(Roteiro).where(Roteiro.item_id == item_id, Roteiro.status == "vigente"))


def listar_roteiros(s: Session, item_id: int) -> Sequence[Roteiro]:
    obter_item(s, item_id)
    return s.scalars(select(Roteiro).where(Roteiro.item_id == item_id).order_by(Roteiro.revisao.desc())).all()


def publicar_roteiro(s: Session, roteiro_id: int) -> Roteiro:
    r = _obter(s, Roteiro, roteiro_id, "Roteiro")
    if r.status == "obsoleta":
        raise RegraViolada("Revisão obsoleta não pode ser republicada; crie uma nova")
    s.execute(update(Roteiro).where(Roteiro.item_id == r.item_id, Roteiro.status == "vigente").values(status="obsoleta"))
    r.status = "vigente"
    s.flush()
    return r
