"""Tipos compartilhados dos schemas Pydantic."""
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, PlainSerializer

LIMITE = Decimal("1e13")          # NUMERIC(18,4) comporta 14 dígitos inteiros: acima disso o banco estoura (500) — recusamos antes (422)


def _dentro_do_limite(v: Decimal) -> Decimal:
    if v.is_nan() or v.is_infinite() or abs(v) >= LIMITE:
        raise ValueError("valor fora do intervalo aceito")
    return v


# Decimal no banco/serviço (sem erro de ponto flutuante), número JSON na API (o front faz conta e gráfico).
Num = Annotated[Decimal, AfterValidator(_dentro_do_limite), PlainSerializer(float, return_type=float, when_used="json")]
