"""bausano_zona_config

Revision ID: e51ecdd1ee9e
Revises: 271bda62a17c
Create Date: 2026-09-02 15:10:00.000000

Setpoint/aviso/parada configurados por zona do canhão da Extrusora Bausano — puramente
visuais (linhas pontilhadas de referência no gráfico da tela de zonas). NÃO escrevem no
mock CLP e não mudam o comportamento real dos 2 alarmes físicos (que continuam globais:
aviso por zona escapando do SP, parada por pressão crítica — ver mock_clp_bausano.py).
Zona sem linha aqui recebe defaults calculados em `get_bausano_zonas_config` a partir do
SP ao vivo, então a tabela só precisa guardar os overrides que o operador de fato salvar.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e51ecdd1ee9e'
down_revision: Union[str, Sequence[str], None] = '271bda62a17c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_bausano_zona_config') AND type = 'U')
        CREATE TABLE dbo.tb_bausano_zona_config (
            id_ihm      INT           NOT NULL,
            nu_zona     INT           NOT NULL,
            nu_setpoint DECIMAL(6,1)  NULL,
            nu_aviso    DECIMAL(6,1)  NULL,
            nu_parada   DECIMAL(6,1)  NULL,
            dt_updated  DATETIME      DEFAULT GETDATE(),
            CONSTRAINT PK_tb_bausano_zona_config PRIMARY KEY (id_ihm, nu_zona)
        )
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        IF EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_bausano_zona_config') AND type = 'U')
            DROP TABLE dbo.tb_bausano_zona_config
    """))
