/* =========================================================
   SEED DE DEMONSTRAÇÃO — linha ACM (uma instalação específica)
   =========================================================
   Dados de exemplo de UM cliente/linha (IP real de IHM, ~150 nomes de
   operadores/manutentores/engenheiros, motivos de parada daquela máquina, 5
   semanas de turnos gerados). NÃO é bootstrap genérico — não roda mais
   automático no boot do container (ver init.sql, que hoje só cria o banco vazio).

   Uso (depois de `alembic upgrade head` ter criado o schema) — o -d escolhe o
   banco-alvo; este script de propósito NÃO tem `USE <banco>`, para nunca ignorar
   silenciosamente o -d e escrever no banco errado:
     sqlcmd -S <host> -U sa -P <senha> -C -d MES_Core -i seed_dev_acm.sql

   Pensado para banco vazio — os INSERTs usam SET IDENTITY_INSERT e não checam
   "já existe?", então rodar duas vezes num banco que já tem esses dados falha
   (violação de UNIQUE) ou, em tabelas sem UNIQUE (ex. tb_turnos), duplica —
   não é idempotente de propósito, é seed de demonstração de uso único.
   ========================================================= */

-- -------------------------------------------------------
-- Linha de produção
-- -------------------------------------------------------
SET IDENTITY_INSERT dbo.tb_linha_producao ON;

INSERT INTO dbo.tb_linha_producao (id_linha_producao, tx_name) VALUES
(1, N'ACM');

SET IDENTITY_INSERT dbo.tb_linha_producao OFF;
GO

-- -------------------------------------------------------
-- IHM
-- ACM UM (real): ajuste o IP conforme o DIACom
-- -------------------------------------------------------
SET IDENTITY_INSERT dbo.tb_ihm ON;

INSERT INTO dbo.tb_ihm (id_ihm, tx_ip_address, tx_port_number, id_linha_producao, tx_name) VALUES
(1, '192.168.11.89', '502', 1, N'ACM UM');

SET IDENTITY_INSERT dbo.tb_ihm OFF;
GO

SET IDENTITY_INSERT dbo.tb_ftp_needed ON;

INSERT INTO dbo.tb_ftp_needed (id_ftp_needed, id_ihm, bl_needed) VALUES
(1, 1, 1);

SET IDENTITY_INSERT dbo.tb_ftp_needed OFF;
GO

-- -------------------------------------------------------
-- Registradores
--  0    = operador
--  3001 = produzido
--  3010 = reprovado
--  3000 = total_produzido
--  1000 = manutentor
--  1500 = engenheiro
--  2000 = status_maquina / motivo_parada
--  4000 = meta
--  4100 = modelo_peça
-- -------------------------------------------------------
INSERT INTO dbo.tb_registrador (nu_endereco, tx_descricao, id_ihm) VALUES
(0,    N'operador',        1),
(3001, N'produzido',       1),
(3010, N'reprovado',       1),
(3000, N'total_produzido', 1),
(1000, N'manutentor',      1),
(1500, N'engenheiro',      1),
(2000, N'status_maquina',  1),
(2000, N'motivo_parada',   1),
(4000, N'meta',            1),
(4100, N'modelo_peça',     1);

COMMIT;
GO

-- -------------------------------------------------------
-- Turnos: T1/T2/T3 para cada dia, 5 semanas passadas
-- + 1 futura, para a linha ACM.
-- -------------------------------------------------------
DECLARE @seed_start DATE = DATEADD(week, -5, CAST(GETDATE() AS DATE));
DECLARE @seed_end   DATE = DATEADD(week,  1, CAST(GETDATE() AS DATE));
DECLARE @d          DATE = @seed_start;

WHILE @d <= @seed_end
BEGIN
    DECLARE @base DATETIME2(0) = CAST(@d AS DATETIME2(0));

    INSERT INTO dbo.tb_turnos (tx_name, dt_inicio, dt_fim, id_linha_producao, bl_ativo)
    VALUES
      (N'T1', DATEADD(hour,  6, @base), DATEADD(hour, 14, @base), 1, 1),
      (N'T2', DATEADD(hour, 14, @base), DATEADD(hour, 22, @base), 1, 1),
      (N'T3', DATEADD(hour, 22, @base), DATEADD(hour, 30, @base), 1, 1);

    SET @d = DATEADD(day, 1, @d);
END
GO

-- -------------------------------------------------------
-- De-para: peças
-- -------------------------------------------------------
INSERT INTO dbo.tb_depara_peca (nu_cod_peca, tx_peca, id_ihm) VALUES
(1, N'Eixo A-12', 1);
GO

-- -------------------------------------------------------
-- De-para: operadores
-- -------------------------------------------------------
INSERT INTO dbo.tb_depara_operador (nu_cod_operador, tx_operador, id_ihm) VALUES
(1,  N'Antonia Tomaz',      1),
(2,  N'Janice Souza',       1),
(3,  N'Daiane Godofredo',   1),
(5,  N'Claudia Almeida',    1),
(7,  N'Sueli Ferreira',     1),
(22, N'Janete Azevedo',     1),
(23, N'Andreia Vilela',     1),
(24, N'Joana Darc',         1),
(26, N'Carlos Cesar',       1),
(28, N'Katia da Silva',     1),
(34, N'Crisleide Oliveira', 1),
(45, N'Sueli Pereira',      1),
(46, N'Dislene da Silva',   1),
(47, N'Luciana Ribeiro',    1),
(48, N'Luziete Ribeiro',    1),
(49, N'Vanessa Michael',    1),
(50, N'Rosanfega de Jesus', 1),
(11, N'Clesia Maria',       1),
(6,  N'Doralice',           1),
(53, N'Luciano Barbeiro',   1);
GO

-- -------------------------------------------------------
-- De-para: manutentores
-- -------------------------------------------------------
INSERT INTO dbo.tb_depara_manutentor (nu_cod_manutentor, tx_manutentor, id_ihm) VALUES
(100, N'Hugo Cesar',         1),
(101, N'Cleberson Sarmento', 1),
(102, N'Tiago Bastos',       1),
(103, N'Mateus Braga',       1),
(104, N'Carlos Eduardo',     1),
(105, N'Rafel Rodrigues',    1),
(106, N'Alexandre Lima',     1),
(107, N'Wagner de Souza',    1),
(108, N'Roberto Satori',     1),
(109, N'Marcus Ribeiro',     1),
(110, N'Marcelo Ricardo',    1),
(111, N'Fernando Jose',      1),
(112, N'Edson da Luz',       1),
(113, N'Willian Marcos',     1),
(114, N'Johnny Neris',       1),
(115, N'Jose Carlos',        1),
(116, N'Gean Cardoso',       1),
(117, N'Ricardo Macena',     1),
(118, N'Diego Jose',         1),
(119, N'Maicon Ribeiro',     1),
(120, N'Flavio Balera',      1),
(121, N'Gildasio Reis',      1),
(122, N'Jonas Mendes',       1);
GO

-- -------------------------------------------------------
-- De-para: engenheiros
-- -------------------------------------------------------
INSERT INTO dbo.tb_depara_engenheiro (nu_cod_engenheiro, tx_engenheiro, id_ihm) VALUES
(500, N'Marcelo Francelino', 1),
(501, N'Willian Correa',     1),
(502, N'Yanke Vinicius',     1),
(503, N'Michael dos Santos', 1),
(504, N'Marcos Guimaraes',   1),
(505, N'Fabricio Santos',    1),
(506, N'Marcelo Ardito',     1),
(507, N'Antonia Tomaz',      1),
(508, N'Janice Souza',       1),
(509, N'Luciano Ribeiro',    1);
GO

-- -------------------------------------------------------
-- De-para: motivos de parada
-- -------------------------------------------------------
INSERT INTO dbo.tb_depara_motivo_parada (nu_cod_motivo_parada, tx_motivo_parada, id_ihm) VALUES
(0,  N'Máquina Parada',                     1),
(1,  N'Passar Padrão',                      1),
(2,  N'Troca de Caixa de Saida',            1),
(3,  N'Abastecimento de Material',          1),
(4,  N'Limpeza Geral da Máquina',           1),
(5,  N'DDS / Ginástica',                    1),
(6,  N'Refeição',                           1),
(7,  N'Troca de Operador',                  1),
(8,  N'Ausência do Posto de Trabalho',      1),
(9,  N'Reunião',                            1),
(10, N'Disco Enroscado no Alimentador',     1),
(11, N'Borboleta Enroscada no Alimentador', 1),
(12, N'Registro Enroscado no Alimentador',  1),
(13, N'Inspeção de Torque',                 1),
(14, N'Falta de Material para Produção',    1),
(15, N'Treinamento',                        1),
(16, N'Troca de EPI',                       1),
(17, N'Troca do Anel ORING',                1),
(18, N'Aguardando Qualidade',               1),
(19, N'Testes da Qualidade',                1),
(20, N'Limpeza do Vedante',                 1),
(21, N'Abastecimento de Vedante',           1),
(22, N'Falha no Ciclo',                     1),
(23, N'Baixa Pressão de Ar',                1),
(24, N'Ajuste',                             1),
(25, N'Aguardando Engenharia',              1),
(26, N'Testes da Engenharia',               1),
(27, N'Teste de Tração',                    1),
(28, N'Falha na Tampa',                     1),
(29, N'Falha na Mola',                      1),
(30, N'Falha no Corpo',                     1),
(31, N'Falha na Sobretampa (506)',           1),
(32, N'Corpo Enroscado no Alimentador',     1),
(49, N'Máquina Produzindo',                 1),
(50, N'Máquina Liberada',                   1),
(51, N'Aguardando Manutentor',              1),
(52, N'Máquina em Manutenção',              1),
(53, N'Alteração de Parâmetros',            1),
-- Códigos de manutenção
(3300, N'Falha no sensor / Cabo',                 1),
(3301, N'Falha no aparelho de teste',             1),
(3302, N'Falha no comando',                       1),
(3310, N'Falha na valvula',                       1),
(3311, N'Falha na mangueira',                     1),
(3312, N'Falha na conexão pneumatica',            1),
(3313, N'Falha na conexão do posto',              1),
(3314, N'Falha na valvula reguladora de fluxo',   1),
(3315, N'Falha no atuador horizontal',            1),
(3316, N'Alinhamento',                            1),
(3317, N'Falha no aparelho de teste',             1),
(3320, N'Falha no sensor / Cabo',                 1),
(3321, N'Falha no aparelho de teste',             1),
(3322, N'Falha no comando',                       1),
(3330, N'Falha na valvula',                       1),
(3331, N'Falha na mangueira',                     1),
(3332, N'Falha na conexão pneumatica',            1),
(3333, N'Falha na conexão do posto',              1),
(3334, N'Falha na valvula reguladora de fluxo',   1),
(3335, N'Falha no atuador horizontal',            1),
(3336, N'Alinhamento',                            1),
(3337, N'Falha no aparelho de teste',             1),
(3340, N'Falha no sensor / Cabo',                 1),
(3341, N'Falha no aparelho de teste',             1),
(3342, N'Falha no comando',                       1),
(3343, N'Falha no motor de passo / driver',       1),
(3350, N'Falha na valvula',                       1),
(3351, N'Falha na mangueira',                     1),
(3352, N'Falha na conexão pneumatica',            1),
(3353, N'Falha na conexão do posto',              1),
(3354, N'Falha na valvula reguladora de fluxo',   1),
(3355, N'Falha no atuador horizontal',            1),
(3356, N'Alinhamento',                            1),
(3357, N'Falha no aparelho de teste',             1),
(3360, N'Falha no sensor / Cabo',                 1),
(3361, N'Falha no aparelho de teste',             1),
(3362, N'Falha no comando',                       1),
(3363, N'Falha no motor de passo / driver',       1),
(3370, N'Falha na valvula',                       1),
(3371, N'Falha na mangueira',                     1),
(3372, N'Falha na conexão pneumatica',            1),
(3373, N'Falha na conexão do posto',              1),
(3374, N'Falha na valvula reguladora de fluxo',   1),
(3375, N'Falha no atuador horizontal',            1),
(3376, N'Alinhamento',                            1),
(3377, N'Falha no aparelho de teste',             1),
(3380, N'Falha no sensor / Cabo',                 1),
(3381, N'Falha no aparelho de teste',             1),
(3382, N'Falha no comando',                       1),
(3383, N'Falha no motor de passo / driver',       1),
(3390, N'Falha na valvula',                       1),
(3391, N'Falha na mangueira',                     1),
(3392, N'Ajuste',                                 1),
(3393, N'Falha na conexão pneumatica',            1),
(3394, N'Falha na conexão do posto',              1),
(3395, N'Falha na valvula reguladora de fluxo',   1),
(3396, N'Falha no transdutor',                    1),
(3397, N'Falha no atuador horizontal',            1),
(3398, N'Alinhamento',                            1),
(3400, N'Falha no sensor / Cabo',                 1),
(3401, N'Falha no aparelho de teste',             1),
(3402, N'Falha no comando',                       1),
(3403, N'Falha no motor de passo / driver',       1),
(3410, N'Falha na valvula',                       1),
(3411, N'Falha na mangueira',                     1),
(3412, N'Ajuste',                                 1),
(3413, N'Falha na conexão pneumatica',            1),
(3414, N'Falha na conexão do posto',              1),
(3415, N'Falha na valvula reguladora de fluxo',   1),
(3416, N'Falha no transdutor',                    1),
(3417, N'Falha no atuador horizontal',            1),
(3418, N'Alinhamento',                            1),
(3420, N'Falha no sensor / Cabo',                 1),
(3421, N'Falha no aparelho de teste',             1),
(3422, N'Falha no comando',                       1),
(3430, N'Falha na valvula',                       1),
(3431, N'Falha na mangueira',                     1),
(3432, N'Ajuste',                                 1),
(3433, N'Falha na conexão pneumatica',            1),
(3434, N'Falha na conexão do posto',              1),
(3435, N'Falha na valvula reguladora de fluxo',   1),
(3436, N'Falha no transdutor',                    1),
(3437, N'Falha no atuador horizontal',            1),
(3438, N'Alinhamento',                            1),
(3440, N'Falha no sensor / Cabo',                 1),
(3441, N'Falha no aparelho de teste',             1),
(3442, N'Falha no comando',                       1),
(3450, N'Falha na valvula',                       1),
(3451, N'Falha na mangueira',                     1),
(3452, N'Ajuste',                                 1),
(3453, N'Falha na conexão pneumatica',            1),
(3454, N'Falha na conexão do posto',              1),
(3455, N'Falha na valvula reguladora de fluxo',   1),
(3456, N'Falha no transdutor',                    1),
(3457, N'Falha no atuador horizontal',            1),
(3458, N'Alinhamento',                            1),
(3460, N'Falha no sensor / Cabo',                 1),
(3461, N'Falha no aparelho de teste',             1),
(3462, N'Falha no comando',                       1),
(3470, N'Falha na valvula',                       1),
(3471, N'Falha na mangueira',                     1),
(3472, N'Ajuste',                                 1),
(3473, N'Falha na conexão pneumatica',            1),
(3474, N'Falha na conexão do posto',              1),
(3475, N'Falha na valvula reguladora de fluxo',   1),
(3476, N'Falha no transdutor',                    1),
(3477, N'Falha no atuador horizontal',            1),
(3478, N'Alinhamento',                            1),
(3480, N'Falha no sensor / Cabo',                 1),
(3481, N'Falha no aparelho de teste',             1),
(3482, N'Falha no comando',                       1),
(3490, N'Falha na valvula',                       1),
(3491, N'Falha na mangueira',                     1),
(3492, N'Ajuste',                                 1),
(3493, N'Falha na conexão pneumatica',            1),
(3494, N'Falha na conexão do posto',              1),
(3495, N'Falha na valvula reguladora de fluxo',   1),
(3496, N'Falha no transdutor',                    1),
(3497, N'Falha no atuador horizontal',            1),
(3498, N'Alinhamento',                            1),
(3500, N'Falha no sensor / Cabo',                 1),
(3501, N'Falha no aparelho de teste',             1),
(3502, N'Falha no comando',                       1),
(3510, N'Falha na valvula',                       1),
(3511, N'Falha na mangueira',                     1),
(3512, N'Ajuste',                                 1),
(3513, N'Falha na conexão pneumatica',            1),
(3514, N'Falha na conexão do posto',              1),
(3515, N'Falha na valvula reguladora de fluxo',   1),
(3516, N'Falha no transdutor',                    1),
(3517, N'Falha no atuador horizontal',            1),
(3518, N'Alinhamento',                            1),
(3540, N'Falha no sensor / Cabo',                 1),
(3541, N'Falha no comando',                       1),
(3542, N'Falha na panela vibratoria',             1),
(3543, N'Falha no controlador vibratorio',        1),
(3550, N'Falha na mangueira',                     1),
(3551, N'Falha na conexão',                       1),
(3552, N'Falha no atuador vertical',              1),
(3553, N'Falha no atuador horizontal',            1),
(3554, N'Falha na panela vibratoria',             1),
(3555, N'Falha na conexão pneumatica',            1),
(3556, N'Falha na guia linear',                   1),
(3557, N'Ajuste',                                 1),
(3558, N'Alinhamento',                            1),
(3560, N'Falha no sensor / Cabo',                 1),
(3561, N'Falha no comando',                       1),
(3562, N'Falha na panela vibratoria',             1),
(3563, N'Falha no controlador vibratorio',        1),
(3570, N'Falha na mangueira',                     1),
(3571, N'Falha na conexão',                       1),
(3572, N'Falha no atuador vertical',              1),
(3573, N'Falha no atuador horizontal',            1),
(3574, N'Falha na panela vibratoria',             1),
(3575, N'Falha na conexão pneumatica',            1),
(3576, N'Falha na guia linear',                   1),
(3577, N'Ajuste',                                 1),
(3578, N'Alinhamento',                            1),
(3580, N'Falha no sensor / Cabo',                 1),
(3581, N'Falha no comando',                       1),
(3590, N'Falha na mangueira',                     1),
(3591, N'Falha na conexão pneumatica',            1),
(3592, N'Falha no atuador vertical',              1),
(3593, N'Falha no atuador horizontal',            1),
(3594, N'Falha na guia linear',                   1),
(3595, N'Falha na calha',                         1),
(3596, N'Falha na garra',                         1),
(3597, N'Ajuste',                                 1),
(3598, N'Alinhamento',                            1),
(3600, N'Falha no botão de emergencia',           1),
(3601, N'Falha na cortina de luz',                1),
(3610, N'Falha no IHM',                           1),
(3611, N'Falha nos botoes',                       1),
(3620, N'Falha no CLP',                           1),
(3621, N'Falha no Rele',                          1),
(3622, N'Falha na ventoinha',                     1),
(3623, N'Falha no disjuntor',                     1),
(3624, N'Falha na fonte 24VDC',                   1),
(3625, N'Falha no contator',                      1),
(3626, N'Falha na chave geral',                   1),
(3627, N'Falha nos bornes',                       1),
(3628, N'Mal contato',                            1),
(3630, N'Falha no conector',                      1),
(3631, N'Falha no solenoide',                     1),
(3632, N'Falha no cabo eletrico',                 1),
(3633, N'Falha na mangueira',                     1),
(3634, N'Falha na conexao',                       1),
(3635, N'Falha na valvula',                       1),
(3636, N'Falha no silenciador',                   1),
(3637, N'Falha no bloco monifold',                1),
(3638, N'Falha no lubrifil',                      1),
(3639, N'Falha na unidade de conservacao',        1),
(3640, N'Falha no servomotor',                    1),
(3641, N'Falha no redutor',                       1),
(3642, N'Falha no passe',                         1),
(3643, N'Falha na corrente',                      1),
(3644, N'Falha no berco',                         1),
(3645, N'Falha no sensor',                        1),
(3646, N'Falha no comando',                       1),
(3647, N'Falha no rolamento',                     1),
(3648, N'Falha no driver',                        1);
GO
