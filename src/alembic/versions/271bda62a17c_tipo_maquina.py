"""tipo_maquina

Revision ID: 271bda62a17c
Revises: 5719e974f6ad
Create Date: 2026-08-12 16:05:01.664467

Fase 6 do plano multi-cliente — `tb_ihm.tx_tipo_maquina` era texto livre, casado
por regex em `machineViews/registry.js` do frontend. Vira entidade de catálogo
(`tb_tipo_maquina`), com uma FK **de texto** (`tx_tipo_maquina` → `nome`, não um
id) — decisão deliberada: ~10 funções de negócio em `_core.py` (máquinas
paralelas, distribuição de OP, roteiro de peça) já agrupam por essa coluna de
texto; uma FK de texto garante integridade (só nomes do catálogo são aceitos, com
`ON UPDATE CASCADE` pra renomear sem quebrar máquina nenhuma) sem precisar tocar
em nenhuma dessas funções.

Seed com os 3 valores exatos já em produção (confirmado por introspecção do banco
de dev antes de escrever esta migration: `Ensaio`, `Forno Mufla`, `Extrusora`) —
zero risco de a FK falhar em dado existente. `tb_op_distribuicao` (histórico de
distribuição de OP, também guarda `tx_tipo_maquina` como texto) fica de fora do
FK de propósito — registro histórico não deve quebrar se um tipo for renomeado ou
removido depois.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '271bda62a17c'
down_revision: Union[str, Sequence[str], None] = '5719e974f6ad'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_tipo_maquina') AND type = 'U')
        CREATE TABLE dbo.tb_tipo_maquina (
            id_tipo_maquina INT IDENTITY(1,1) PRIMARY KEY,
            nome            NVARCHAR(120)  NOT NULL,
            descricao       NVARCHAR(500)  NULL,
            dt_criacao      DATETIME       DEFAULT GETDATE(),
            CONSTRAINT UQ_tb_tipo_maquina_nome UNIQUE (nome)
        )
    """))

    op.execute(sa.text("""
        INSERT INTO dbo.tb_tipo_maquina (nome)
        SELECT v.nome
        FROM (VALUES ('Ensaio'), ('Forno Mufla'), ('Extrusora')) AS v(nome)
        WHERE NOT EXISTS (
            SELECT 1 FROM dbo.tb_tipo_maquina t WHERE t.nome = v.nome
        )
    """))

    op.execute(sa.text("""
        IF NOT EXISTS (SELECT * FROM sys.foreign_keys WHERE name = 'FK_tb_ihm_tipo_maquina')
            ALTER TABLE dbo.tb_ihm
                ADD CONSTRAINT FK_tb_ihm_tipo_maquina
                FOREIGN KEY (tx_tipo_maquina) REFERENCES dbo.tb_tipo_maquina (nome)
                ON UPDATE CASCADE
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        IF EXISTS (SELECT * FROM sys.foreign_keys WHERE name = 'FK_tb_ihm_tipo_maquina')
            ALTER TABLE dbo.tb_ihm DROP CONSTRAINT FK_tb_ihm_tipo_maquina
    """))
    op.execute(sa.text("""
        IF EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_tipo_maquina') AND type = 'U')
            DROP TABLE dbo.tb_tipo_maquina
    """))
