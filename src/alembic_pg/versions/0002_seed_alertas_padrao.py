"""seed dos 5 alertas padrão

Revision ID: 0002_seed_alertas_padrao
Revises: 0001_baseline_pg
Create Date: 2026-09-24

Equivalente PG da parte de "defaults de instalação nova" da migration `00c888988ca2_data_fixups` do SQL Server:
só semeia se `tb_alerta_config` estiver vazia (numa migração de dados, a tabela já vem preenchida).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_seed_alertas_padrao"
down_revision: Union[str, Sequence[str], None] = "0001_baseline_pg"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DEFAULTS = [
    ("maquina_parada", "Máquina parada", 15, "critico", "Alerta quando uma máquina ficar parada por mais de N minutos."),
    ("manutencao_prolongada", "Manutenção prolongada", 60, "critico", "Alerta quando uma máquina estiver em manutenção por mais de N minutos."),
    ("oee_baixo", "OEE abaixo do limiar", 60, "aviso", "Alerta quando o OEE de uma máquina em produção cair abaixo de N%."),
    ("refugo_alto", "Taxa de refugo elevada", 15, "aviso", "Alerta quando a taxa de refugo ultrapassar N% (mínimo 10 peças)."),
    ("op_atrasada", "OP com atraso", 60, "aviso", "Alerta quando uma OP estiver em produção por mais de N min com menos de 50% concluída."),
]


def upgrade() -> None:
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT COUNT(*) FROM tb_alerta_config")).scalar():
        return
    for tipo, nome, limiar, sev, desc in _DEFAULTS:
        conn.execute(sa.text(
            "INSERT INTO tb_alerta_config (tx_tipo, tx_nome, tx_descricao, nu_limiar, tx_severidade, fl_ativo) "
            "VALUES (:t, :n, :d, :l, :s, TRUE)"), {"t": tipo, "n": nome, "d": desc, "l": limiar, "s": sev})


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM tb_alerta_config WHERE tx_tipo IN "
                       "('maquina_parada','manutencao_prolongada','oee_baixo','refugo_alto','op_atrasada')"))
