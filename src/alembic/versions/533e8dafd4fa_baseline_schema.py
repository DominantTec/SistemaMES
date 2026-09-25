"""baseline schema

Revision ID: 533e8dafd4fa
Revises:
Create Date: 2026-08-12 14:37:57.352163

Baseline do schema do núcleo relacional (SQL Server) — substitui `_ensure_schema()`
e as 3 funções irmãs (`ensure_ordens_table`, `_ensure_alertas_schema`,
`_ensure_os_schema`) que mantinham isso em `_core.py`. Cada CREATE/INDEX é guardado
por IF NOT EXISTS, exatamente como o código antigo — não é só estilo: o banco de dev
atual já tem a maior parte deste schema (criado ao longo do tempo pelo código antigo),
e verificamos via introspecção (sys.tables/sys.columns/sys.indexes) que só
`tb_ordem_servico` está de fato ausente nele. Os guards tornam `alembic upgrade head`
seguro de rodar tanto num banco novo (cria tudo) quanto neste banco existente (só cria
o que falta) — sem precisar de `alembic stamp`.

Cada tabela aqui já leva o conjunto FINAL de colunas (confirmado por introspecção),
não a sequência histórica de CREATE + ALTER ADD COLUMN do código antigo — isso é uma
baseline, não um replay de história. A única correção de fuso horário e o backfill de
dados (que são migração de DADO, não de schema) foram para a migration seguinte
(0002_data_fixups).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '533e8dafd4fa'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exec(sql: str) -> None:
    op.execute(sa.text(sql))


def upgrade() -> None:
    # ── tb_linha_producao ────────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_linha_producao') AND type = 'U')
        CREATE TABLE dbo.tb_linha_producao (
            id_linha_producao INT IDENTITY(1,1) NOT NULL,
            tx_name           NVARCHAR(120)     NOT NULL,
            CONSTRAINT PK_tb_linha_producao PRIMARY KEY CLUSTERED (id_linha_producao),
            CONSTRAINT UQ_tb_linha_producao_tx_name UNIQUE (tx_name)
        )
    """)

    # ── tb_ihm ────────────────────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_ihm') AND type = 'U')
        CREATE TABLE dbo.tb_ihm (
            id_ihm            INT IDENTITY(1,1) NOT NULL,
            tx_ip_address     VARCHAR(45)       NOT NULL,
            tx_port_number    VARCHAR(45)       NOT NULL,
            id_linha_producao INT               NOT NULL,
            tx_name           NVARCHAR(120)     NOT NULL,
            tx_tipo_maquina   NVARCHAR(120)     NULL,
            nu_meta_turno     INT               NOT NULL DEFAULT 0,
            nu_meta_ativo     INT               NOT NULL DEFAULT 0,
            nu_meta_manual    INT               NOT NULL DEFAULT 0,
            CONSTRAINT PK_tb_ihm PRIMARY KEY CLUSTERED (id_ihm),
            CONSTRAINT FK_tb_ihm_linha FOREIGN KEY (id_linha_producao)
                REFERENCES dbo.tb_linha_producao (id_linha_producao),
            CONSTRAINT CK_tb_ihm_port CHECK (tx_port_number BETWEEN 1 AND 65535),
            CONSTRAINT UQ_tb_ihm_ip_port UNIQUE (tx_ip_address, tx_port_number),
            CONSTRAINT UQ_tb_ihm_tx_name UNIQUE (tx_name)
        )
    """)

    # ── tb_registrador ───────────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_registrador') AND type = 'U')
        CREATE TABLE dbo.tb_registrador (
            id_registrador INT IDENTITY(1,1) NOT NULL,
            nu_endereco    INT               NOT NULL,
            tx_descricao   NVARCHAR(255)     NULL,
            id_ihm         INT               NOT NULL,
            nu_qtd_words   INT               NOT NULL DEFAULT 1,
            nu_divisor     DECIMAL(18,4)     NOT NULL DEFAULT 1,
            CONSTRAINT PK_tb_registrador PRIMARY KEY CLUSTERED (id_registrador),
            CONSTRAINT FK_tb_registrador_ihm FOREIGN KEY (id_ihm)
                REFERENCES dbo.tb_ihm (id_ihm)
        )
    """)

    # ── tb_log_registrador (ainda em SQL Server — Fase 1b vai desligar depois) ─
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_log_registrador') AND type = 'U')
        CREATE TABLE dbo.tb_log_registrador (
            id_log_registrador BIGINT IDENTITY(1,1) NOT NULL,
            id_ihm             INT                 NOT NULL,
            id_registrador     INT                 NOT NULL,
            nu_valor_bruto     DECIMAL(18,4)       NOT NULL,
            dt_created_at      DATETIME2(0)        NOT NULL
                CONSTRAINT DF_tb_log_registrador_created DEFAULT (GETDATE()),
            CONSTRAINT PK_tb_log_registrador PRIMARY KEY CLUSTERED (id_log_registrador),
            CONSTRAINT FK_tb_log_registrador_ihm FOREIGN KEY (id_ihm)
                REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT FK_tb_log_registrador_registrador FOREIGN KEY (id_registrador)
                REFERENCES dbo.tb_registrador (id_registrador)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_log_registrador') AND name = 'IX_tb_log_registrador_dt_created_at')
            CREATE INDEX IX_tb_log_registrador_dt_created_at ON dbo.tb_log_registrador (dt_created_at)
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_log_registrador') AND name = 'IX_tb_log_registrador_ihm_registrador_dt')
            CREATE INDEX IX_tb_log_registrador_ihm_registrador_dt ON dbo.tb_log_registrador (id_ihm, id_registrador, dt_created_at DESC)
    """)

    # ── tb_users / tb_log_portal (legado, sem uso no código atual — mantidos
    #    porque existem de fato hoje; remover é decisão separada) ──────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_users') AND type = 'U')
        CREATE TABLE dbo.tb_users (
            id_users        INT IDENTITY(1,1) NOT NULL,
            tx_name         NVARCHAR(120)     NOT NULL,
            tx_password     NVARCHAR(255)     NOT NULL,
            tx_role         NVARCHAR(50)      NOT NULL,
            dt_created_at   DATETIME2(0)      NOT NULL
                CONSTRAINT DF_tb_users_created DEFAULT (SYSUTCDATETIME()),
            dt_modified_at  DATETIME2(0)      NULL,
            CONSTRAINT PK_tb_users PRIMARY KEY CLUSTERED (id_users),
            CONSTRAINT UQ_tb_users_tx_name UNIQUE (tx_name)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_log_portal') AND type = 'U')
        CREATE TABLE dbo.tb_log_portal (
            id_log_portal  BIGINT IDENTITY(1,1) NOT NULL,
            id_users       INT                 NOT NULL,
            tx_description NVARCHAR(500)       NOT NULL,
            dt_created_at  DATETIME2(0)        NOT NULL
                CONSTRAINT DF_tb_log_portal_created DEFAULT (SYSUTCDATETIME()),
            CONSTRAINT PK_tb_log_portal PRIMARY KEY CLUSTERED (id_log_portal),
            CONSTRAINT FK_tb_log_portal_users FOREIGN KEY (id_users)
                REFERENCES dbo.tb_users (id_users)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_log_portal') AND name = 'IX_tb_log_portal_users_dt')
            CREATE INDEX IX_tb_log_portal_users_dt ON dbo.tb_log_portal (id_users, dt_created_at DESC)
    """)

    # ── tb_turnos (legado — superado por tb_turno_modelo/tb_turno_ocorrencia) ──
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_turnos') AND type = 'U')
        CREATE TABLE dbo.tb_turnos (
            id_turno          INT IDENTITY(1,1) NOT NULL,
            tx_name           NVARCHAR(120)     NOT NULL,
            dt_inicio         DATETIME2(0)      NOT NULL,
            dt_fim            DATETIME2(0)      NOT NULL,
            id_linha_producao INT               NOT NULL,
            bl_ativo          BIT               NOT NULL
                CONSTRAINT DF_tb_turnos_ativo DEFAULT (1),
            dt_created_at     DATETIME2(0)      NOT NULL
                CONSTRAINT DF_tb_turnos_created DEFAULT (SYSUTCDATETIME()),
            dt_modified_at    DATETIME2(0)      NULL,
            CONSTRAINT PK_tb_turnos PRIMARY KEY CLUSTERED (id_turno),
            CONSTRAINT FK_tb_turnos_linha FOREIGN KEY (id_linha_producao)
                REFERENCES dbo.tb_linha_producao (id_linha_producao)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_turnos') AND name = 'IX_tb_turnos_linha_ativo')
            CREATE INDEX IX_tb_turnos_linha_ativo ON dbo.tb_turnos (id_linha_producao, bl_ativo)
    """)

    # ── tb_ftp_needed ─────────────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_ftp_needed') AND type = 'U')
        CREATE TABLE dbo.tb_ftp_needed (
            id_ftp_needed INT IDENTITY(1,1) NOT NULL,
            id_ihm        INT               NOT NULL,
            bl_needed     BIT               NOT NULL,
            CONSTRAINT PK_tb_ftp_needed PRIMARY KEY CLUSTERED (id_ftp_needed),
            CONSTRAINT FK_tb_ftp_needed_ihm FOREIGN KEY (id_ihm)
                REFERENCES dbo.tb_ihm (id_ihm)
        )
    """)

    # ── tb_peca ───────────────────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_peca') AND type = 'U')
        CREATE TABLE dbo.tb_peca (
            id_peca          INT IDENTITY(1,1) NOT NULL,
            tx_name          NVARCHAR(120)     NOT NULL,
            tempo_producao   INT               NOT NULL,
            id_linha_producao INT              NULL,
            nu_meta          INT               NOT NULL DEFAULT 0,
            CONSTRAINT PK_tb_peca PRIMARY KEY CLUSTERED (id_peca),
            CONSTRAINT UQ_tb_peca_tx_name UNIQUE (tx_name),
            CONSTRAINT CK_tb_peca_tempo CHECK (tempo_producao >= 0)
        )
    """)

    # ── tb_depara_* (código Modbus → texto, por IHM) ─────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_depara_operador') AND type = 'U')
        CREATE TABLE dbo.tb_depara_operador (
            id_depara_operador INT IDENTITY(1,1) NOT NULL,
            nu_cod_operador    INT               NOT NULL,
            tx_operador        NVARCHAR(120)     NOT NULL,
            id_ihm             INT               NOT NULL,
            CONSTRAINT PK_tb_depara_operador PRIMARY KEY CLUSTERED (id_depara_operador),
            CONSTRAINT FK_tb_depara_operador_ihm FOREIGN KEY (id_ihm) REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT UQ_tb_depara_operador UNIQUE (id_ihm, nu_cod_operador)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_depara_engenheiro') AND type = 'U')
        CREATE TABLE dbo.tb_depara_engenheiro (
            id_depara_engenheiro INT IDENTITY(1,1) NOT NULL,
            nu_cod_engenheiro    INT               NOT NULL,
            tx_engenheiro        NVARCHAR(120)     NOT NULL,
            id_ihm               INT               NOT NULL,
            CONSTRAINT PK_tb_depara_engenheiro PRIMARY KEY CLUSTERED (id_depara_engenheiro),
            CONSTRAINT FK_tb_depara_engenheiro_ihm FOREIGN KEY (id_ihm) REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT UQ_tb_depara_engenheiro UNIQUE (id_ihm, nu_cod_engenheiro)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_depara_manutentor') AND type = 'U')
        CREATE TABLE dbo.tb_depara_manutentor (
            id_depara_manutentor INT IDENTITY(1,1) NOT NULL,
            nu_cod_manutentor    INT               NOT NULL,
            tx_manutentor        NVARCHAR(120)     NOT NULL,
            id_ihm               INT               NOT NULL,
            CONSTRAINT PK_tb_depara_manutentor PRIMARY KEY CLUSTERED (id_depara_manutentor),
            CONSTRAINT FK_tb_depara_manutentor_ihm FOREIGN KEY (id_ihm) REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT UQ_tb_depara_manutentor UNIQUE (id_ihm, nu_cod_manutentor)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_depara_motivo_parada') AND type = 'U')
        CREATE TABLE dbo.tb_depara_motivo_parada (
            id_depara_motivo_parada INT IDENTITY(1,1) NOT NULL,
            nu_cod_motivo_parada    INT               NOT NULL,
            tx_motivo_parada        NVARCHAR(200)     NOT NULL,
            id_ihm                  INT               NOT NULL,
            CONSTRAINT PK_tb_depara_motivo_parada PRIMARY KEY CLUSTERED (id_depara_motivo_parada),
            CONSTRAINT FK_tb_depara_motivo_parada_ihm FOREIGN KEY (id_ihm) REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT UQ_tb_depara_motivo_parada UNIQUE (id_ihm, nu_cod_motivo_parada)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_depara_justificativa') AND type = 'U')
        CREATE TABLE dbo.tb_depara_justificativa (
            id_depara_justificativa INT IDENTITY(1,1) NOT NULL,
            nu_cod_justificativa    INT               NOT NULL,
            tx_justificativa        NVARCHAR(200)     NOT NULL,
            id_ihm                  INT               NOT NULL,
            CONSTRAINT PK_tb_depara_justificativa PRIMARY KEY CLUSTERED (id_depara_justificativa),
            CONSTRAINT FK_tb_depara_justificativa_ihm FOREIGN KEY (id_ihm) REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT UQ_tb_depara_justificativa UNIQUE (id_ihm, nu_cod_justificativa)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_depara_peca') AND type = 'U')
        CREATE TABLE dbo.tb_depara_peca (
            id_depara_peca INT IDENTITY(1,1) NOT NULL,
            nu_cod_peca    INT               NOT NULL,
            tx_peca        NVARCHAR(120)     NOT NULL,
            id_ihm         INT               NOT NULL,
            CONSTRAINT PK_tb_depara_peca PRIMARY KEY CLUSTERED (id_depara_peca),
            CONSTRAINT FK_tb_depara_peca_ihm FOREIGN KEY (id_ihm) REFERENCES dbo.tb_ihm (id_ihm),
            CONSTRAINT UQ_tb_depara_peca UNIQUE (id_ihm, nu_cod_peca)
        )
    """)

    # ── tb_config_producao_teorica ───────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_config_producao_teorica') AND type = 'U')
        CREATE TABLE dbo.tb_config_producao_teorica (
            id_ihm              INT PRIMARY KEY,
            nu_producao_teorica INT NOT NULL DEFAULT 0,
            dt_updated          DATETIME DEFAULT GETDATE()
        )
    """)

    # ── tb_peca_rota ──────────────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_peca_rota') AND type = 'U')
        CREATE TABLE dbo.tb_peca_rota (
            id_rota             INT IDENTITY(1,1) PRIMARY KEY,
            id_peca             INT NOT NULL,
            id_ihm              INT NOT NULL,
            nu_ordem            INT NOT NULL DEFAULT 0,
            nu_producao_teorica INT NOT NULL DEFAULT 0
        )
    """)

    # ── tb_ordem_producao (não está no init.sql original — só existia via
    #    ensure_ordens_table(); conjunto final de colunas, sem separar em ALTERs
    #    incrementais que o código antigo fazia) ──────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_ordem_producao') AND type = 'U')
        CREATE TABLE dbo.tb_ordem_producao (
            id_ordem                  INT IDENTITY(1,1) PRIMARY KEY,
            nu_numero_op              VARCHAR(50)  NOT NULL,
            id_linha_producao         INT          NOT NULL,
            tx_peca                   VARCHAR(100) NOT NULL DEFAULT '',
            nu_quantidade             INT          NOT NULL DEFAULT 0,
            nu_meta_hora              INT          NOT NULL DEFAULT 0,
            tx_status                 VARCHAR(20)  NOT NULL DEFAULT 'fila',
            nu_prioridade             INT          NOT NULL DEFAULT 0,
            dt_criacao                DATETIME     NOT NULL DEFAULT GETDATE(),
            dt_inicio                 DATETIME     NULL,
            dt_fim                    DATETIME     NULL,
            tx_observacoes            VARCHAR(500) NULL,
            nu_produzido              INT          NOT NULL DEFAULT 0,
            nu_refugo                 INT          NOT NULL DEFAULT 0,
            nu_meta_turno_atual       INT          NOT NULL DEFAULT 0,
            nu_pecas_proximos_turnos  INT          NOT NULL DEFAULT 0,
            dt_fim_turno_calculado    DATETIME     NULL,
            id_peca                   INT          NULL
        )
    """)

    # ── tb_op_distribuicao ───────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_op_distribuicao') AND type = 'U')
        CREATE TABLE dbo.tb_op_distribuicao (
            id_distribuicao  INT IDENTITY(1,1) PRIMARY KEY,
            id_ordem         INT            NOT NULL,
            id_ihm           INT            NOT NULL,
            tx_tipo_maquina  NVARCHAR(120)  NOT NULL,
            nu_percentual    DECIMAL(5,2)   NOT NULL DEFAULT 100.0,
            CONSTRAINT UQ_op_dist UNIQUE (id_ordem, id_ihm, tx_tipo_maquina)
        )
    """)

    # ── tb_turno_modelo / tb_turno_ocorrencia / tb_turno_modelo_linha ───────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_turno_modelo') AND type = 'U')
        CREATE TABLE dbo.tb_turno_modelo (
            id_modelo           INT IDENTITY(1,1) PRIMARY KEY,
            tx_nome             NVARCHAR(120) NOT NULL,
            id_linha_producao   INT NULL,
            nu_dia_semana       INT NOT NULL,
            tm_inicio           TIME NOT NULL,
            tm_fim              TIME NOT NULL,
            bl_ativo            BIT NOT NULL DEFAULT 1,
            dt_created_at       DATETIME2 DEFAULT GETDATE()
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_turno_ocorrencia') AND type = 'U')
        CREATE TABLE dbo.tb_turno_ocorrencia (
            id_ocorrencia         INT IDENTITY(1,1) PRIMARY KEY,
            id_modelo             INT NULL,
            id_linha_producao     INT NOT NULL,
            tx_nome               NVARCHAR(120) NOT NULL,
            dt_inicio             DATETIME2 NOT NULL,
            dt_fim                DATETIME2 NOT NULL,
            dt_real_inicio        DATETIME2 NULL,
            dt_real_fim           DATETIME2 NULL,
            tx_status             NVARCHAR(20) NOT NULL DEFAULT 'agendado',
            nu_meta               INT NOT NULL DEFAULT 0,
            nu_produzido          INT NOT NULL DEFAULT 0,
            nu_pendente_recebido  INT NOT NULL DEFAULT 0,
            dt_created_at         DATETIME2 DEFAULT GETDATE()
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_turno_ocorrencia') AND name = 'IX_ocorrencia_linha_status')
            CREATE INDEX IX_ocorrencia_linha_status ON dbo.tb_turno_ocorrencia(id_linha_producao, tx_status)
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_turno_ocorrencia') AND name = 'IX_ocorrencia_inicio')
            CREATE INDEX IX_ocorrencia_inicio ON dbo.tb_turno_ocorrencia(dt_inicio)
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_turno_modelo_linha') AND type = 'U')
        CREATE TABLE dbo.tb_turno_modelo_linha (
            id_vmlink         INT IDENTITY(1,1) PRIMARY KEY,
            id_modelo         INT NOT NULL,
            id_linha_producao INT NOT NULL,
            CONSTRAINT UQ_turno_modelo_linha UNIQUE (id_modelo, id_linha_producao)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_turno_modelo_linha') AND name = 'IX_vmlink_modelo')
            CREATE INDEX IX_vmlink_modelo ON dbo.tb_turno_modelo_linha(id_modelo)
    """)

    # ── tb_op_peca_producao ──────────────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_op_peca_producao') AND type = 'U')
        CREATE TABLE dbo.tb_op_peca_producao (
            id_peca_producao  INT IDENTITY(1,1) PRIMARY KEY,
            id_ordem          INT NOT NULL,
            nu_peca           INT NOT NULL,
            nu_etapas_total   INT NOT NULL,
            nu_etapa_atual    INT NOT NULL,
            nu_etapa_erro     INT NULL,
            CONSTRAINT UQ_op_peca UNIQUE (id_ordem, nu_peca)
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.tb_op_peca_producao') AND name = 'IX_peca_prod_ordem_etapa')
            CREATE INDEX IX_peca_prod_ordem_etapa
                ON dbo.tb_op_peca_producao(id_ordem, nu_etapa_atual)
                WHERE nu_etapa_erro IS NULL
    """)

    # ── tb_alerta_config / tb_alerta ─────────────────────────────────────────
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_alerta_config') AND type = 'U')
        CREATE TABLE dbo.tb_alerta_config (
            id_config         INT IDENTITY(1,1) PRIMARY KEY,
            tx_tipo           VARCHAR(50)    NOT NULL,
            tx_nome           NVARCHAR(120)  NOT NULL,
            tx_descricao      NVARCHAR(500)  NULL,
            nu_limiar         DECIMAL(10,2)  NOT NULL DEFAULT 15,
            tx_severidade     VARCHAR(20)    NOT NULL DEFAULT 'aviso',
            id_linha_producao INT            NULL,
            fl_ativo          BIT            NOT NULL DEFAULT 1,
            dt_criacao        DATETIME       DEFAULT GETDATE()
        )
    """)
    _exec("""
        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.tb_alerta') AND type = 'U')
        CREATE TABLE dbo.tb_alerta (
            id_alerta            INT IDENTITY(1,1) PRIMARY KEY,
            id_config            INT             NULL,
            tx_tipo              VARCHAR(50)     NOT NULL,
            tx_severidade        VARCHAR(20)     NOT NULL DEFAULT 'aviso',
            tx_titulo            NVARCHAR(255)   NOT NULL,
            tx_descricao         NVARCHAR(1000)  NULL,
            id_linha_producao    INT             NULL,
            id_ihm               INT             NULL,
            id_ordem             INT             NULL,
            nu_valor             DECIMAL(10,2)   NULL,
            nu_limiar            DECIMAL(10,2)   NULL,
            tx_status            VARCHAR(20)     NOT NULL DEFAULT 'ativo',
            tx_reconhecido_por   NVARCHAR(120)   NULL,
            dt_reconhecido       DATETIME        NULL,
            tx_resolucao         NVARCHAR(500)   NULL,
            dt_criacao           DATETIME        DEFAULT GETDATE(),
            dt_resolucao         DATETIME        NULL
        )
    """)

    # ── tb_ordem_servico (única tabela ausente no banco de dev — confirmado
    #    por introspecção; alembic upgrade head cria de verdade aqui) ─────────
    _exec("""
        IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE name = 'tb_ordem_servico' AND schema_id = SCHEMA_ID('dbo'))
        CREATE TABLE dbo.tb_ordem_servico (
            id_os                   INT IDENTITY(1,1) PRIMARY KEY,
            id_ihm                  INT NOT NULL,
            tx_nome_ihm             VARCHAR(200),
            id_linha_producao       INT,
            tx_nome_linha           VARCHAR(200),
            tx_status               VARCHAR(20)  NOT NULL DEFAULT 'aberta',
            tx_tipo                 VARCHAR(20)  NOT NULL DEFAULT 'automatica',
            tx_abertura_motivo      VARCHAR(500),
            tx_problema             VARCHAR(1000),
            tx_solucao              VARCHAR(1000),
            tx_manutentor           VARCHAR(200),
            tx_cancelamento         VARCHAR(500),
            dt_abertura             DATETIME     NOT NULL DEFAULT GETDATE(),
            dt_inicio_atendimento   DATETIME,
            dt_conclusao            DATETIME,
            nu_tempo_espera_min     INT,
            nu_tempo_reparo_min     INT,
            nu_tempo_total_min      INT
        )
    """)


def downgrade() -> None:
    # Ordem inversa das dependências de FK. DROP TABLE já derruba PK/UNIQUE/CHECK
    # inline junto — não precisamos nomear essas constraints (muitas são geradas
    # automaticamente pelo SQL Server com hash, não são determinísticas entre bancos).
    for tabela in [
        "tb_ordem_servico",
        "tb_alerta",
        "tb_alerta_config",
        "tb_op_peca_producao",
        "tb_turno_modelo_linha",
        "tb_turno_ocorrencia",
        "tb_turno_modelo",
        "tb_op_distribuicao",
        "tb_ordem_producao",
        "tb_peca_rota",
        "tb_config_producao_teorica",
        "tb_depara_peca",
        "tb_depara_justificativa",
        "tb_depara_motivo_parada",
        "tb_depara_manutentor",
        "tb_depara_engenheiro",
        "tb_depara_operador",
        "tb_peca",
        "tb_ftp_needed",
        "tb_turnos",
        "tb_log_portal",
        "tb_users",
        "tb_log_registrador",
        "tb_registrador",
        "tb_ihm",
        "tb_linha_producao",
    ]:
        _exec(f"""
            IF EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'dbo.{tabela}') AND type = 'U')
                DROP TABLE dbo.{tabela}
        """)
