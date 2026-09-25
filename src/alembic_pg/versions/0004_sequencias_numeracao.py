"""sequências de numeração dos documentos (PV-, PC-, OP-)

Revision ID: 0004_sequencias_numeracao
Revises: 0003_erp_base
Create Date: 2026-09-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_sequencias_numeracao"
down_revision: Union[str, Sequence[str], None] = "0003_erp_base"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for seq in ("seq_pedido_venda", "seq_pedido_compra", "seq_ordem_producao"):
        op.execute(sa.text(f"CREATE SEQUENCE IF NOT EXISTS erp.{seq} START 1"))


def downgrade() -> None:
    for seq in ("seq_pedido_venda", "seq_pedido_compra", "seq_ordem_producao"):
        op.execute(sa.text(f"DROP SEQUENCE IF EXISTS erp.{seq}"))
