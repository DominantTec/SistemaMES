-- ============================================================================
-- Registradores ADICIONAIS da Extrusora Bausano para o gêmeo digital (twin)
-- ----------------------------------------------------------------------------
-- Aditivo e idempotente: só INSERE o que falta (não apaga nada, não mexe em logs).
-- Use em bancos que já têm a máquina cadastrada (cadastro_mes.sql já rodou). Em um
-- banco novo, o próprio cadastro_mes.sql já inclui estas linhas.
--
-- Depois de rodar: reinicie o mock (mock_clp_bausano.py) para ele publicar os novos
-- valores e o adaptador (monitoramento) para sincronizar as tags com o coletor.
-- ============================================================================
SET NOCOUNT ON;

DECLARE @id_ihm INT;
SELECT @id_ihm = id_ihm FROM dbo.tb_ihm WHERE tx_name = N'Extrusora Bausano';
IF @id_ihm IS NULL
BEGIN
    RAISERROR('Extrusora Bausano não cadastrada — rode cadastro_mes.sql primeiro.', 16, 1);
    RETURN;
END

DECLARE @novos TABLE (nu_endereco INT, tx_descricao NVARCHAR(100), nu_divisor DECIMAL(18,4));
INSERT INTO @novos VALUES
    (6,   N'rpm_pct_aplicado', 10),   -- x10 -> % da rotação nominal (ajuste aplicado)
    (7,   N'ajuste_sp_c',      10),   -- x10, viés 50 -> °C de ajuste dos setpoints = valor - 50
    (17,  N'vazao_kg_h',       10),   -- x10 -> kg/h (estimada pelo modelo)
    (18,  N'potencia_kw',      10),   -- x10 -> kW (motores + resistências)
    (24,  N'rpm_motor1',       10),   -- x10 -> RPM
    (25,  N'rpm_motor2',       10),
    (26,  N'rpm_motor3',       10),
    (27,  N'rpm_motor4',       10),
    (100, N'comando',           1);   -- ESCRITA (MES -> CLP): 1 partida 2 parar 3 aviso 4 parada 5 zerar ton 6 reset,
                                      -- 701..704 degradar motor, 800 limpar, 901..918 superaquecer zona,
                                      -- 20000+10*% rotação, 30000+10*(°C+50) ajuste de setpoint

INSERT INTO dbo.tb_registrador (nu_endereco, tx_descricao, id_ihm, nu_qtd_words, nu_divisor)
SELECT n.nu_endereco, n.tx_descricao, @id_ihm, 1, n.nu_divisor
  FROM @novos n
 WHERE NOT EXISTS (SELECT 1 FROM dbo.tb_registrador r
                    WHERE r.id_ihm = @id_ihm AND r.tx_descricao = n.tx_descricao);

SELECT @@ROWCOUNT AS registradores_inseridos,
       (SELECT COUNT(*) FROM dbo.tb_registrador WHERE id_ihm = @id_ihm) AS total;
