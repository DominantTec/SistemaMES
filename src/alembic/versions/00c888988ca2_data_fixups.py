"""data fixups

Revision ID: 00c888988ca2
Revises: 533e8dafd4fa
Create Date: 2026-08-12 14:37:57.946458

Duas correções de DADO (não de schema) que viviam dentro de `_ensure_schema()`:

1. `tb_log_registrador.dt_created_at` gravado com `SYSUTCDATETIME()` num período
   antigo do projeto ficava ~3h à frente de `GETDATE()` (hora local) — o `WHERE`
   garante idempotência (só corrige linhas que ainda estão no futuro).
2. Backfill de `tb_turno_modelo_linha` a partir do `tb_turno_modelo.id_linha_producao`
   legado (campo mantido para compatibilidade; a lógica migrou para a tabela de
   junção N:N).
3. Seed dos 5 tipos de alerta padrão em `tb_alerta_config`, só se a tabela estiver
   vazia (comportamento de "defaults de instalação nova", preservado tal como era em
   `_ensure_alertas_schema()`).

Preservadas tal como estavam: inofensivas (no-op) num banco novo sem dados antigos,
preservam o histórico do que aconteceu para chegar ao estado atual num banco existente.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '00c888988ca2'
down_revision: Union[str, Sequence[str], None] = '533e8dafd4fa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_DEFAULTS_ALERTA = [
    {"tx_tipo": "maquina_parada",        "tx_nome": "Máquina parada",          "nu_limiar": 15,  "tx_severidade": "critico", "tx_descricao": "Alerta quando uma máquina ficar parada por mais de N minutos."},
    {"tx_tipo": "manutencao_prolongada", "tx_nome": "Manutenção prolongada",   "nu_limiar": 60,  "tx_severidade": "critico", "tx_descricao": "Alerta quando uma máquina estiver em manutenção por mais de N minutos."},
    {"tx_tipo": "oee_baixo",             "tx_nome": "OEE abaixo do limiar",    "nu_limiar": 60,  "tx_severidade": "aviso",   "tx_descricao": "Alerta quando o OEE de uma máquina em produção cair abaixo de N%."},
    {"tx_tipo": "refugo_alto",           "tx_nome": "Taxa de refugo elevada",  "nu_limiar": 15,  "tx_severidade": "aviso",   "tx_descricao": "Alerta quando a taxa de refugo ultrapassar N% (mínimo 10 peças)."},
    {"tx_tipo": "op_atrasada",           "tx_nome": "OP com atraso",           "nu_limiar": 60,  "tx_severidade": "aviso",   "tx_descricao": "Alerta quando uma OP estiver em produção por mais de N min com menos de 50% concluída."},
]


def upgrade() -> None:
    # Migra registros antigos com timestamp UTC para hora local.
    op.execute(sa.text("""
        UPDATE dbo.tb_log_registrador
        SET dt_created_at = DATEADD(
            second,
            DATEDIFF(second, SYSUTCDATETIME(), GETDATE()),
            dt_created_at
        )
        WHERE dt_created_at > DATEADD(second, 30, GETDATE())
    """))

    # Migra registros existentes (tb_turno_modelo.id_linha_producao legado) →
    # tabela de junção N:N, sem duplicar o que já estiver lá.
    op.execute(sa.text("""
        INSERT INTO dbo.tb_turno_modelo_linha (id_modelo, id_linha_producao)
        SELECT m.id_modelo, m.id_linha_producao
        FROM dbo.tb_turno_modelo m
        WHERE m.id_linha_producao IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM dbo.tb_turno_modelo_linha l
            WHERE l.id_modelo = m.id_modelo AND l.id_linha_producao = m.id_linha_producao
          )
    """))

    # Seed dos alertas padrão — só roda se a tabela ainda estiver vazia.
    conn = op.get_bind()
    n = conn.execute(sa.text("SELECT COUNT(*) FROM dbo.tb_alerta_config")).scalar()
    if not n:
        for d in _DEFAULTS_ALERTA:
            conn.execute(sa.text("""
                INSERT INTO dbo.tb_alerta_config
                    (tx_tipo, tx_nome, tx_descricao, nu_limiar, tx_severidade, fl_ativo)
                VALUES (:tipo, :nome, :desc, :limiar, :sev, 1)
            """), {"tipo": d["tx_tipo"], "nome": d["tx_nome"], "desc": d["tx_descricao"],
                    "limiar": d["nu_limiar"], "sev": d["tx_severidade"]})


def downgrade() -> None:
    # Não reversível de propósito: a correção de fuso é com perda (não dá para
    # distinguir, hoje, quais linhas já estavam certas das que foram corrigidas —
    # reaplicar o deslocamento em TODAS quebraria as que nunca precisaram). O
    # backfill da junção também não é seguro de desfazer às cegas: por essa altura
    # pode haver vínculos legítimos criados pelo uso normal do sistema que
    # coincidem com o padrão derivado, e apagá-los feriria dado real do usuário.
    raise NotImplementedError(
        "0002_data_fixups não tem downgrade seguro — são correções de dado com "
        "perda de informação, não de schema. Reverter exigiria um backup de antes "
        "desta migration, não uma operação SQL automática."
    )
