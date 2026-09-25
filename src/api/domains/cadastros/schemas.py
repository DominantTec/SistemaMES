from __future__ import annotations

from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from api.domains.nucleo.tipos import Num

TipoItem = Literal["materia_prima", "semiacabado", "acabado", "insumo", "embalagem", "servico"]
Politica = Literal["mrp", "min_max", "sob_encomenda"]


class _Saida(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PessoaIn(BaseModel):
    razao_social: str = Field(min_length=1)
    nome_fantasia: Optional[str] = None
    documento: Optional[str] = None
    email: Optional[str] = None
    telefone: Optional[str] = None
    cidade: Optional[str] = None
    uf: Optional[str] = Field(default=None, max_length=2)
    eh_cliente: bool = False
    eh_fornecedor: bool = False
    condicao_pagamento_dias: int = Field(default=30, ge=0)
    prazo_entrega_dias: int = Field(default=7, ge=0)
    ativo: bool = True


class PessoaOut(PessoaIn, _Saida):
    id: int


class ItemIn(BaseModel):
    codigo: str = Field(min_length=1)
    descricao: str = Field(min_length=1)
    tipo: TipoItem
    unidade: str = "UN"
    ncm: Optional[str] = None
    custo_padrao: Num = Field(default=Decimal(0), ge=0)
    preco_venda: Num = Field(default=Decimal(0), ge=0)
    estoque_minimo: Num = Field(default=Decimal(0), ge=0)
    estoque_seguranca: Num = Field(default=Decimal(0), ge=0)
    lead_time_dias: int = Field(default=0, ge=0)
    lote_minimo: Num = Field(default=Decimal(0), ge=0)
    lote_multiplo: Num = Field(default=Decimal(0), ge=0)
    politica: Politica = "mrp"
    controla_lote: bool = False
    ativo: bool = True


class ItemOut(ItemIn, _Saida):
    id: int


class BomLinhaIn(BaseModel):
    componente_id: int
    quantidade: Num = Field(gt=0)
    perda_pct: Num = Field(default=Decimal(0), ge=0, lt=100)


class BomIn(BaseModel):
    quantidade_base: Num = Field(default=Decimal(1), gt=0)
    linhas: list[BomLinhaIn] = Field(min_length=1)


class BomLinhaOut(BomLinhaIn, _Saida):
    id: int
    ordem: int


class BomOut(_Saida):
    id: int
    item_id: int
    revisao: int
    status: str
    quantidade_base: Num
    linhas: list[BomLinhaOut]


class CentroIn(BaseModel):
    codigo: str = Field(min_length=1)
    nome: str = Field(min_length=1)
    tipo: Literal["maquina", "estacao", "equipe"] = "maquina"
    id_ihm: Optional[int] = None
    capacidade_horas_dia: Num = Field(default=Decimal(8), gt=0, le=24)
    eficiencia_pct: Num = Field(default=Decimal(85), gt=0, le=100)
    custo_hora: Num = Field(default=Decimal(0), ge=0)
    ativo: bool = True
    unidade_saida: str = Field(default="UN", min_length=1)              # grandeza em que a máquina mede o resultado (UN, M, KG, M2…)
    fator_contador: Num = Field(default=Decimal(1), gt=0)               # valor de 1 pulso do contador bruto nessa unidade (ex.: 0,001 m)


class CentroOut(CentroIn, _Saida):
    id: int


class OperacaoIn(BaseModel):
    sequencia: int = Field(ge=1)
    centro_trabalho_id: int
    descricao: str = ""
    setup_min: Num = Field(default=Decimal(0), ge=0)
    ciclo_seg: Num = Field(default=Decimal(0), ge=0)                    # segundos por unidade do ITEM
    fator_item: Num = Field(default=Decimal(1), gt=0)                   # unidades do item por 1 unidade de saída da máquina


class RoteiroIn(BaseModel):
    operacoes: list[OperacaoIn] = Field(min_length=1)


class OperacaoOut(OperacaoIn, _Saida):
    id: int


class RoteiroOut(_Saida):
    id: int
    item_id: int
    revisao: int
    status: str
    operacoes: list[OperacaoOut]


class ExplosaoLinha(BaseModel):
    item_id: int
    codigo: str
    descricao: str
    unidade: str
    nivel: int
    pai_id: Optional[int]
    quantidade: Num


class ExplosaoOut(BaseModel):
    item_id: int
    quantidade: Num
    itens: list[ExplosaoLinha]
    consolidado: dict[int, Num]
