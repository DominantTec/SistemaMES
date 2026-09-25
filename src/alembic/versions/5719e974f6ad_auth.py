"""auth

Revision ID: 5719e974f6ad
Revises: 00c888988ca2
Create Date: 2026-08-12 15:08:15.023868

Fase 3 (autenticação) — `tb_users` já existe no baseline (Fase 2) com o shape
antigo/morto (nenhum código usava). Adiciona só o que falta pro novo uso:

- `bl_ativo`: desativar usuário sem apagar linha (preserva histórico/FKs futuras).
- `dt_senha_alterada_em`: carregada no payload do JWT — trocar a senha invalida
  todas as sessões emitidas antes, sem precisar de tabela de revogação.

`tx_password` continua sendo a coluna, sem ALTER — passa a guardar hash bcrypt em
vez de texto puro por convenção da aplicação, não por mudança de schema. Nenhuma
migração de dado: linhas antigas dessa tabela morta (se existirem) simplesmente não
batem em bcrypt.checkpw, então login falha com segurança para elas — nunca abre
acesso indevido.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5719e974f6ad'
down_revision: Union[str, Sequence[str], None] = '00c888988ca2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # DEFAULT nomeado de propósito (DF_tb_users_bl_ativo): sem nome, o SQL Server
    # gera um nome com hash e o downgrade não consegue mais fazer DROP COLUMN sem
    # antes achar e derrubar essa constraint (testado — falha com "is dependent on
    # column" se tentar DROP COLUMN direto).
    op.execute(sa.text("""
        IF NOT EXISTS (
            SELECT * FROM sys.columns
            WHERE object_id = OBJECT_ID('dbo.tb_users') AND name = 'bl_ativo'
        )
            ALTER TABLE dbo.tb_users
                ADD bl_ativo BIT NOT NULL CONSTRAINT DF_tb_users_bl_ativo DEFAULT (1)
    """))
    op.execute(sa.text("""
        IF NOT EXISTS (
            SELECT * FROM sys.columns
            WHERE object_id = OBJECT_ID('dbo.tb_users') AND name = 'dt_senha_alterada_em'
        )
            ALTER TABLE dbo.tb_users ADD dt_senha_alterada_em DATETIME2(0) NULL
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        IF EXISTS (
            SELECT * FROM sys.columns
            WHERE object_id = OBJECT_ID('dbo.tb_users') AND name = 'dt_senha_alterada_em'
        )
            ALTER TABLE dbo.tb_users DROP COLUMN dt_senha_alterada_em
    """))
    op.execute(sa.text("""
        IF EXISTS (
            SELECT * FROM sys.default_constraints WHERE name = 'DF_tb_users_bl_ativo'
        )
            ALTER TABLE dbo.tb_users DROP CONSTRAINT DF_tb_users_bl_ativo
    """))
    op.execute(sa.text("""
        IF EXISTS (
            SELECT * FROM sys.columns
            WHERE object_id = OBJECT_ID('dbo.tb_users') AND name = 'bl_ativo'
        )
            ALTER TABLE dbo.tb_users DROP COLUMN bl_ativo
    """))
