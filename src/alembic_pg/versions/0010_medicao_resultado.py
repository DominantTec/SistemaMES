"""Resultado da máquina parametrizável (peça, metro, kg, m²…) e leitura do contador

Revision ID: 0010_medicao_resultado
Revises: 0009_integracoes_fiscal
Create Date: 2026-09-24

Cada máquina "mede" o resultado numa grandeza própria e o item pode ser estocado/vendido em outra. A cadeia de conversão é:

    contador bruto do CLP ──× centro_trabalho.fator_contador──▶ unidade de saída da máquina (centro_trabalho.unidade_saida)
                          ──× roteiro_operacao.fator_item────▶ unidade do item (item.unidade)

Exemplos: prensa (contador em peças: UN, 1, 1) · extrusora (encoder em mm: M, 0,001, 1 → item em M; ou 1/6 → item "barra 6 m" em UN) ·
balança do misturador (pulsos de 0,1 kg: KG, 0,1, 1) · laminadora (metros lineares de bobina 1,25 m: M, 1, 1,25 → item em M²).

`mes_leitura` guarda a ÚLTIMA leitura bruta do contador por operação — o delta deixa de depender da soma dos apontamentos (que já
está convertida) e um contador reiniciado no CLP (queda de energia, troca de turno) deixa de "perder" peças.
Tudo com default 1 / 'UN': o comportamento das instalações existentes não muda.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_medicao_resultado"
down_revision: Union[str, Sequence[str], None] = "0009_integracoes_fiscal"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE erp.centro_trabalho ADD COLUMN IF NOT EXISTS unidade_saida TEXT NOT NULL DEFAULT 'UN' "
                       "REFERENCES erp.unidade_medida (codigo)"))
    op.execute(sa.text("ALTER TABLE erp.centro_trabalho ADD COLUMN IF NOT EXISTS fator_contador NUMERIC(24,10) NOT NULL DEFAULT 1 "
                       "CHECK (fator_contador > 0)"))
    for tabela in ("roteiro_operacao", "ordem_operacao"):
        op.execute(sa.text(f"ALTER TABLE erp.{tabela} ADD COLUMN IF NOT EXISTS fator_item NUMERIC(24,10) NOT NULL DEFAULT 1 "
                           "CHECK (fator_item > 0)"))
    # o que foi lançado, na unidade da máquina, e o contador bruto (MES) que originou o apontamento
    op.execute(sa.text("ALTER TABLE erp.apontamento ADD COLUMN IF NOT EXISTS medida_boa NUMERIC(18,4)"))
    op.execute(sa.text("ALTER TABLE erp.apontamento ADD COLUMN IF NOT EXISTS medida_refugo NUMERIC(18,4)"))
    op.execute(sa.text("ALTER TABLE erp.apontamento ADD COLUMN IF NOT EXISTS unidade_medida TEXT"))
    op.execute(sa.text("ALTER TABLE erp.apontamento ADD COLUMN IF NOT EXISTS contador_boa NUMERIC(18,4)"))
    op.execute(sa.text("ALTER TABLE erp.apontamento ADD COLUMN IF NOT EXISTS contador_refugo NUMERIC(18,4)"))

    op.execute(sa.text("""CREATE TABLE IF NOT EXISTS erp.mes_leitura (
        operacao_id BIGINT PRIMARY KEY REFERENCES erp.ordem_operacao (id) ON DELETE CASCADE,
        ultimo_boa NUMERIC(18,4) NOT NULL DEFAULT 0,
        ultimo_refugo NUMERIC(18,4) NOT NULL DEFAULT 0,
        atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now())"""))
    # instalações existentes: os fatores eram todos 1, então a soma dos apontamentos 'mes' JÁ É o contador lido
    op.execute(sa.text("""INSERT INTO erp.mes_leitura (operacao_id, ultimo_boa, ultimo_refugo)
        SELECT operacao_id, SUM(quantidade_boa), SUM(quantidade_refugo) FROM erp.apontamento WHERE origem = 'mes' GROUP BY operacao_id
        ON CONFLICT DO NOTHING"""))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS erp.mes_leitura"))
    for col in ("contador_refugo", "contador_boa", "unidade_medida", "medida_refugo", "medida_boa"):
        op.execute(sa.text(f"ALTER TABLE erp.apontamento DROP COLUMN IF EXISTS {col}"))
    for tabela in ("ordem_operacao", "roteiro_operacao"):
        op.execute(sa.text(f"ALTER TABLE erp.{tabela} DROP COLUMN IF EXISTS fator_item"))
    op.execute(sa.text("ALTER TABLE erp.centro_trabalho DROP COLUMN IF EXISTS fator_contador"))
    op.execute(sa.text("ALTER TABLE erp.centro_trabalho DROP COLUMN IF EXISTS unidade_saida"))
