"""Tipos compartilhados dos schemas Pydantic."""
from decimal import Decimal
from typing import Annotated

from pydantic import PlainSerializer

# Decimal no banco/serviço (sem erro de ponto flutuante), número JSON na API (o front faz conta e gráfico).
Num = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
