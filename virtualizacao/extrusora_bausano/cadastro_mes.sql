-- ============================================================================
-- Cadastro da máquina Extrusora Bausano no MES
-- ----------------------------------------------------------------------------
-- Fonte de dados: mock_clp_bausano.py (servidor Modbus TCP em Python, porta 5033)
-- rodando no HOST Windows. NÃO há CLP acessível nesta máquina — a simulação
-- inteira vive no mock, e o coletor lê exatamente como leria um CLP real.
--
-- IMPORTANTE — tx_ip_address = 'host.docker.internal':
--   o coletor (src/monitoramento) roda DENTRO de um container. '127.0.0.1' ali
--   é o próprio container, não a sua máquina. host.docker.internal é o nome que
--   o Docker dá ao host. Quando houver CLP físico: troque só tx_ip_address/tx_port_number.
--
-- Distinta da 'Extrusora' (ACM) já cadastrada: esta é a 'Extrusora Bausano' — tipo de
-- máquina novo e separado (ver ../clp/mock_clp_bausano.py / mapa_registradores.md).
--
-- Idempotente: pode rodar quantas vezes quiser. Só recria os registradores se o
-- mapa estiver diferente/ausente, e nesse caso limpa os logs antigos.
-- ============================================================================
SET NOCOUNT ON;

-- 0) Colunas de escala (1=WORD/2=REAL; divisor). Mesmas usadas pelo forno/tração/extrusora.
IF COL_LENGTH('dbo.tb_registrador', 'nu_qtd_words') IS NULL
    ALTER TABLE dbo.tb_registrador ADD nu_qtd_words INT NOT NULL DEFAULT 1;
IF COL_LENGTH('dbo.tb_registrador', 'nu_divisor') IS NULL
    ALTER TABLE dbo.tb_registrador ADD nu_divisor DECIMAL(18,4) NOT NULL DEFAULT 1;
GO

DECLARE @id_linha INT, @id_ihm INT;

-- 1) Linha de produção (própria — não reaproveita a "Extrusão" da ACM)
SELECT @id_linha = id_linha_producao FROM dbo.tb_linha_producao WHERE tx_name = N'Extrusão Bausano';
IF @id_linha IS NULL
BEGIN
    INSERT INTO dbo.tb_linha_producao (tx_name) VALUES (N'Extrusão Bausano');
    SET @id_linha = SCOPE_IDENTITY();
END

-- 2) Máquina (IHM)
SELECT @id_ihm = id_ihm FROM dbo.tb_ihm WHERE tx_name = N'Extrusora Bausano';
IF @id_ihm IS NULL
BEGIN
    INSERT INTO dbo.tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name)
    VALUES ('host.docker.internal', '5033', @id_linha, N'Extrusora Bausano');
    SET @id_ihm = SCOPE_IDENTITY();
END
ELSE
BEGIN
    UPDATE dbo.tb_ihm
       SET tx_ip_address = 'host.docker.internal', tx_port_number = '5033'
     WHERE id_ihm = @id_ihm;
END

-- 3) Catálogo de tipo de máquina (tb_tipo_maquina) — nome distinto de 'Extrusora' (ACM).
IF OBJECT_ID('dbo.tb_tipo_maquina', 'U') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM dbo.tb_tipo_maquina WHERE nome = N'Extrusora Bausano')
        INSERT INTO dbo.tb_tipo_maquina (nome, descricao)
        VALUES (N'Extrusora Bausano', N'Extrusora de perfil/tubo — 18 zonas, 2 ou 4 motores');
END

-- tipo de máquina: é o que faz o MES escolher a tela da Extrusora Bausano.
IF COL_LENGTH('dbo.tb_ihm', 'tx_tipo_maquina') IS NOT NULL
    UPDATE dbo.tb_ihm SET tx_tipo_maquina = N'Extrusora Bausano' WHERE id_ihm = @id_ihm;

-- 4) Registradores — recria se o mapa não bater com o esperado.
--    Marcador: 'num_zonas' (nome que não existe em nenhum outro cadastro). Pare o
--    coletor antes de rodar (a FK barra se ele inserir log entre os DELETEs).
IF NOT EXISTS (
    SELECT 1 FROM dbo.tb_registrador
     WHERE id_ihm = @id_ihm AND tx_descricao = N'num_zonas'
)
BEGIN
    DELETE FROM dbo.tb_log_registrador WHERE id_ihm = @id_ihm;
    DELETE FROM dbo.tb_registrador     WHERE id_ihm = @id_ihm;

    INSERT INTO dbo.tb_registrador (nu_endereco, tx_descricao, id_ihm, nu_qtd_words, nu_divisor) VALUES
    -- ---- Estado ----
    (0,  N'etapa',           @id_ihm, 1, 1),      -- 0 parado 1 aquecendo 2 pronto 3 produzindo 4 alarme
    (1,  N'alarme_aviso',    @id_ihm, 1, 1),      -- 0/1 — sinal físico real (some sozinho)
    (2,  N'alarme_parada',   @id_ihm, 1, 1),      -- 0/1 — sinal físico real (trava até reset)
    (3,  N'num_motores',     @id_ihm, 1, 1),      -- 2 ou 4 (capacidade desta instância)
    (4,  N'num_zonas',       @id_ihm, 1, 1),      -- capacidade desta instância (18 na demo)
    -- ---- Contrato PADRÃO do MES (mesmo nome que as demais máquinas simuladas) ----
    (5,  N'status_maquina',  @id_ihm, 1, 1),      -- 0 parada · 49 em produção
    -- ---- Cabeça / processo ----
    (10, N'pressao_cabeca_bar', @id_ihm, 1, 10),  -- x10 -> bar
    (12, N'forca_kn',        @id_ihm, 1, 10),     -- x10 -> kN
    (14, N'tonelada_atual',  @id_ihm, 1, 100),    -- x100 -> t
    (15, N'tonelada_min',    @id_ihm, 1, 100),    -- x100 -> t (desde o último "zerar tonelada")
    (16, N'tonelada_max',    @id_ihm, 1, 100),    -- x100 -> t
    -- ---- Corrente por motor no inversor (até 4; só num_motores têm valor real) ----
    (20, N'corrente_motor1', @id_ihm, 1, 10),     -- x10 -> A
    (21, N'corrente_motor2', @id_ihm, 1, 10),
    (22, N'corrente_motor3', @id_ihm, 1, 10),
    (23, N'corrente_motor4', @id_ihm, 1, 10),
    -- ---- Zonas do canhão (1..18, alimentação -> cabeça) — PV ----
    (30, N'zona1_pv_c',  @id_ihm, 1, 10), (31, N'zona2_pv_c',  @id_ihm, 1, 10),
    (32, N'zona3_pv_c',  @id_ihm, 1, 10), (33, N'zona4_pv_c',  @id_ihm, 1, 10),
    (34, N'zona5_pv_c',  @id_ihm, 1, 10), (35, N'zona6_pv_c',  @id_ihm, 1, 10),
    (36, N'zona7_pv_c',  @id_ihm, 1, 10), (37, N'zona8_pv_c',  @id_ihm, 1, 10),
    (38, N'zona9_pv_c',  @id_ihm, 1, 10), (39, N'zona10_pv_c', @id_ihm, 1, 10),
    (40, N'zona11_pv_c', @id_ihm, 1, 10), (41, N'zona12_pv_c', @id_ihm, 1, 10),
    (42, N'zona13_pv_c', @id_ihm, 1, 10), (43, N'zona14_pv_c', @id_ihm, 1, 10),
    (44, N'zona15_pv_c', @id_ihm, 1, 10), (45, N'zona16_pv_c', @id_ihm, 1, 10),
    (46, N'zona17_pv_c', @id_ihm, 1, 10), (47, N'zona18_pv_c', @id_ihm, 1, 10),
    -- ---- Zonas do canhão — SP ----
    (50, N'zona1_sp_c',  @id_ihm, 1, 10), (51, N'zona2_sp_c',  @id_ihm, 1, 10),
    (52, N'zona3_sp_c',  @id_ihm, 1, 10), (53, N'zona4_sp_c',  @id_ihm, 1, 10),
    (54, N'zona5_sp_c',  @id_ihm, 1, 10), (55, N'zona6_sp_c',  @id_ihm, 1, 10),
    (56, N'zona7_sp_c',  @id_ihm, 1, 10), (57, N'zona8_sp_c',  @id_ihm, 1, 10),
    (58, N'zona9_sp_c',  @id_ihm, 1, 10), (59, N'zona10_sp_c', @id_ihm, 1, 10),
    (60, N'zona11_sp_c', @id_ihm, 1, 10), (61, N'zona12_sp_c', @id_ihm, 1, 10),
    (62, N'zona13_sp_c', @id_ihm, 1, 10), (63, N'zona14_sp_c', @id_ihm, 1, 10),
    (64, N'zona15_sp_c', @id_ihm, 1, 10), (65, N'zona16_sp_c', @id_ihm, 1, 10),
    (66, N'zona17_sp_c', @id_ihm, 1, 10), (67, N'zona18_sp_c', @id_ihm, 1, 10),
    -- ---- Tempo (corre só com a máquina ligada) ----
    (70, N'tempo_s', @id_ihm, 1, 1),
    -- ---- Gêmeo digital (ver também cadastro_mes_twin.sql, versão aditiva p/ bancos existentes) ----
    (6,  N'rpm_pct_aplicado', @id_ihm, 1, 10),    -- x10 -> % da rotação nominal aplicada
    (7,  N'ajuste_sp_c',      @id_ihm, 1, 10),    -- x10, viés 50 -> °C de ajuste dos setpoints = valor - 50
    (17, N'vazao_kg_h',       @id_ihm, 1, 10),    -- x10 -> kg/h (estimada)
    (18, N'potencia_kw',      @id_ihm, 1, 10),    -- x10 -> kW
    (24, N'rpm_motor1', @id_ihm, 1, 10), (25, N'rpm_motor2', @id_ihm, 1, 10),   -- x10 -> RPM
    (26, N'rpm_motor3', @id_ihm, 1, 10), (27, N'rpm_motor4', @id_ihm, 1, 10),
    (100, N'comando',         @id_ihm, 1, 1);     -- ESCRITA: ver cadastro_mes_twin.sql
END

SELECT @id_ihm AS id_ihm_cadastrada, @id_linha AS id_linha,
       (SELECT COUNT(*) FROM dbo.tb_registrador WHERE id_ihm = @id_ihm) AS qtd_registradores;
GO
