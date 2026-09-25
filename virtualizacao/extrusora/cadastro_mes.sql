-- ============================================================================
-- Cadastro da máquina Extrusora no MES
-- ----------------------------------------------------------------------------
-- Fonte de dados: mock_clp_extrusora.py (servidor Modbus TCP em Python, porta 5032)
-- rodando no HOST Windows. NÃO há CLP acessível nesta máquina — a simulação
-- inteira vive no mock, e o coletor lê exatamente como leria um CLP real.
--
-- IMPORTANTE — tx_ip_address = 'host.docker.internal':
--   o coletor (src/monitoramento) roda DENTRO de um container. '127.0.0.1' ali
--   é o próprio container, não a sua máquina. host.docker.internal é o nome que
--   o Docker dá ao host. Quando houver CLP físico: troque só tx_ip_address/tx_port_number.
--
-- Contrato dos registradores (ver ../clp/mock_clp_extrusora.py):
--   * D(n) -> holding register n DIRETO (sem o offset 4096 da convenção DVP)
--   * words 16 bits SEM SINAL, escaladas -> nu_divisor devolve a unidade
--   * zonas do canhão: D30..D37 (PV) e D40..D47 (SP); tidey/transição D50..D53;
--     laminação/corte D60..D67; comando D100
--   * a metragem total NÃO é registrador (a word estouraria) — a API deriva de cortes*corte_len
--
-- Idempotente: pode rodar quantas vezes quiser. Só recria os registradores se o
-- mapa estiver diferente/ausente, e nesse caso limpa os logs antigos.
-- ============================================================================
SET NOCOUNT ON;

-- 0) Colunas de escala (1=WORD/2=REAL; divisor). Mesmas usadas pelo forno/tração.
IF COL_LENGTH('dbo.tb_registrador', 'nu_qtd_words') IS NULL
    ALTER TABLE dbo.tb_registrador ADD nu_qtd_words INT NOT NULL DEFAULT 1;
IF COL_LENGTH('dbo.tb_registrador', 'nu_divisor') IS NULL
    ALTER TABLE dbo.tb_registrador ADD nu_divisor DECIMAL(18,4) NOT NULL DEFAULT 1;
GO

DECLARE @id_linha INT, @id_ihm INT;

-- 1) Linha de produção
SELECT @id_linha = id_linha_producao FROM dbo.tb_linha_producao WHERE tx_name = N'Extrusão';
IF @id_linha IS NULL
BEGIN
    INSERT INTO dbo.tb_linha_producao (tx_name) VALUES (N'Extrusão');
    SET @id_linha = SCOPE_IDENTITY();
END

-- 2) Máquina (IHM)
SELECT @id_ihm = id_ihm FROM dbo.tb_ihm WHERE tx_name = N'Extrusora';
IF @id_ihm IS NULL
BEGIN
    INSERT INTO dbo.tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name)
    VALUES ('host.docker.internal', '5032', @id_linha, N'Extrusora');
    SET @id_ihm = SCOPE_IDENTITY();
END
ELSE
BEGIN
    UPDATE dbo.tb_ihm
       SET tx_ip_address = 'host.docker.internal', tx_port_number = '5032'
     WHERE id_ihm = @id_ihm;
END

-- tipo de máquina: é o que faz o MES escolher a tela da extrusora.
IF COL_LENGTH('dbo.tb_ihm', 'tx_tipo_maquina') IS NOT NULL
    UPDATE dbo.tb_ihm SET tx_tipo_maquina = N'Extrusora' WHERE id_ihm = @id_ihm;

-- 3) Registradores — recria se o mapa não bater com o esperado.
--    Marcador: 'turno_ativo'. Cadastros anteriores sem ele são recriados. Pare o
--    coletor antes de rodar (a FK barra se ele inserir log entre os DELETEs).
IF NOT EXISTS (
    SELECT 1 FROM dbo.tb_registrador
     WHERE id_ihm = @id_ihm AND tx_descricao = N'turno_ativo'
)
BEGIN
    DELETE FROM dbo.tb_log_registrador WHERE id_ihm = @id_ihm;
    DELETE FROM dbo.tb_registrador     WHERE id_ihm = @id_ihm;

    INSERT INTO dbo.tb_registrador (nu_endereco, tx_descricao, id_ihm, nu_qtd_words, nu_divisor) VALUES
    -- ---- Estado ----
    (0,  N'modo',           @id_ihm, 1, 1),      -- 0 parado 1 aquecendo 2 produzindo 3 limpeza
    (1,  N'ligado',         @id_ihm, 1, 1),      -- 0/1 aquecimento ligado
    (2,  N'dosador',        @id_ihm, 1, 1),      -- 0/1
    (3,  N'degasagem',      @id_ihm, 1, 1),      -- 0/1
    (4,  N'limpeza',        @id_ihm, 1, 1),      -- 0/1 modo limpeza
    (5,  N'etapa',          @id_ihm, 1, 1),      -- 0 parado 1 aquec 2 pronto 3 produz 4 limpeza 5 resfria
    (6,  N'perfil_pronto',  @id_ihm, 1, 1),      -- 0/1 todas as zonas no setpoint
    -- ---- Operação ----
    (10, N'pressao_bar',    @id_ihm, 1, 10),     -- x10  -> bar (pressão de tidey)
    (12, N'torque_ton',     @id_ihm, 1, 10),     -- x10  -> ton (torque/nível rosca)
    (14, N'corrente_a',     @id_ihm, 1, 10),     -- x10  -> A (motor da extrusora)
    (16, N'rosca_rpm',      @id_ihm, 1, 10),     -- x10  -> RPM
    (18, N'dosador_rpm',    @id_ihm, 1, 10),     -- x10  -> RPM
    (20, N'dosador_a',      @id_ihm, 1, 10),     -- x10  -> A
    (22, N'ventilador_hz',  @id_ihm, 1, 10),     -- x10  -> Hz (ventiladores da esteira de resfriamento)
    (24, N'vazao_kg_h',     @id_ihm, 1, 1),      --      -> kg/h
    -- ---- Zonas do canhão (1..8, alimentação -> tidey) — PV ----
    (30, N'zona1_pv_c',     @id_ihm, 1, 10),     -- x10 -> °C
    (31, N'zona2_pv_c',     @id_ihm, 1, 10),
    (32, N'zona3_pv_c',     @id_ihm, 1, 10),
    (33, N'zona4_pv_c',     @id_ihm, 1, 10),
    (34, N'zona5_pv_c',     @id_ihm, 1, 10),
    (35, N'zona6_pv_c',     @id_ihm, 1, 10),
    (36, N'zona7_pv_c',     @id_ihm, 1, 10),
    (37, N'zona8_pv_c',     @id_ihm, 1, 10),
    -- ---- Zonas do canhão — SP ----
    (40, N'zona1_sp_c',     @id_ihm, 1, 10),
    (41, N'zona2_sp_c',     @id_ihm, 1, 10),
    (42, N'zona3_sp_c',     @id_ihm, 1, 10),
    (43, N'zona4_sp_c',     @id_ihm, 1, 10),
    (44, N'zona5_sp_c',     @id_ihm, 1, 10),
    (45, N'zona6_sp_c',     @id_ihm, 1, 10),
    (46, N'zona7_sp_c',     @id_ihm, 1, 10),
    (47, N'zona8_sp_c',     @id_ihm, 1, 10),
    -- ---- Tidey (matriz plana) / transição ----
    (50, N'tidey_pv_c',     @id_ihm, 1, 10),     -- x10 -> °C
    (51, N'tidey_sp_c',     @id_ihm, 1, 10),
    (52, N'transicao_pv_c', @id_ihm, 1, 10),
    (53, N'transicao_sp_c', @id_ihm, 1, 10),
    -- ---- Laminação / corte (ACM) ----
    (60, N'aluminio',       @id_ihm, 1, 1),      -- 0/1 (as duas bobinas alimentando)
    (61, N'compressao',     @id_ihm, 1, 1),      -- 0/1 (rolo de compressão)
    (62, N'vent_esteira',   @id_ihm, 1, 1),      -- 0/1 (esteira de ventiladores)
    (63, N'guilhotina',     @id_ihm, 1, 1),      -- 0/1 (habilitada)
    (64, N'vel_linha',      @id_ihm, 1, 10),     -- x10 -> m/min
    (65, N'metragem_atual', @id_ihm, 1, 10),     -- x10 -> m (desde o último corte; o encoder zera a cada corte)
    (66, N'corte_len',      @id_ihm, 1, 10),     -- x10 -> m (comprimento de corte)
    (67, N'cortes',         @id_ihm, 1, 1),      --      -> nº de peças cortadas/empilhadas
    -- ---- Tempo (corre só com a máquina ativa) ----
    (70, N'tempo_s',        @id_ihm, 1, 1),      --      -> s
    -- ---- Contrato PADRÃO do MES (mesmos nomes das IHM reais) ----
    -- Não são "registradores da extrusora": são os que o núcleo do MES procura por
    -- NOME para montar OEE, produzido x meta e a linha do tempo. Publicando-os, a
    -- extrusora entra no painel padrão sem nenhum caso especial no código.
    (71, N'status_maquina', @id_ihm, 1, 1),      -- 0 parada · 4 limpeza · 49 em produção
    (72, N'produzido',      @id_ihm, 1, 1),      --      -> m produzidos no turno (aprovado)
    (73, N'total_produzido',@id_ihm, 1, 1),      --      -> m totais
    (74, N'reprovado',      @id_ihm, 1, 1),      --      -> refugo (sempre 0 nesta linha)
    (75, N'meta_atingida',  @id_ihm, 1, 1),      -- 0/1 a linha parou por ter batido a meta
    (76, N'origem_pcp',     @id_ihm, 1, 1),      -- 0/1 a ordem veio do PCP (não do botão do twin)
    -- ---- Ordem vinda do PCP (MES -> CLP; escrito pelo coletor) ----
    -- 'meta' é nome de contrato: update_machine_config grava o valor da tela em
    -- tb_log_registrador e o coletor (sync_meta_to_ihm) o escreve no CLP sozinho.
    (80, N'meta',           @id_ihm, 1, 1),      --      -> m — alvo do turno
    (82, N'turno_ativo',    @id_ihm, 1, 1),      -- 0/1 turno em andamento no PCP
    (83, N'turno_id',       @id_ihm, 1, 1),      --      -> id_ocorrencia do turno
    -- Bloco de TEXTO: 12 words = 24 chars ASCII, 2 chars por word (como as IHM Delta
    -- guardam string). nu_qtd_words > 2 marca "não é número" — o coletor escreve, mas
    -- não tenta virar log numérico.
    (84, N'turno_nome',     @id_ihm, 12, 1);     --      -> nome do turno em ASCII
END

SELECT @id_ihm AS id_ihm_cadastrada, @id_linha AS id_linha,
       (SELECT COUNT(*) FROM dbo.tb_registrador WHERE id_ihm = @id_ihm) AS qtd_registradores;
GO
