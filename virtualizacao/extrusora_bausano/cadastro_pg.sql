-- ============================================================================
-- Cadastro da Extrusora Bausano (virtual) no MES — PostgreSQL
-- ----------------------------------------------------------------------------
-- Substitui o cadastro_mes.sql antigo (T-SQL, SQL Server), que não roda mais.
-- Gerado a partir do banco real (65 registradores); mapa em mapa_registradores.md.
--
-- Idempotente: pode rodar quantas vezes quiser; só insere o que falta.
-- tx_ip_address = 'host.docker.internal': o adaptador roda em container e o mock
-- (mock_clp_bausano.py, :5033) roda na máquina hospedeira. Com CLP físico, troque
-- só tx_ip_address / tx_port_number.
--
-- Uso (a partir de src/):
--   docker exec -i pcp-v2-pg psql -U pcp -d pcp < ../virtualizacao/extrusora_bausano/cadastro_pg.sql
-- ============================================================================
BEGIN;

INSERT INTO tb_tipo_maquina (nome, descricao)
VALUES ('Extrusora Bausano', 'Extrusora de perfil/tubo — 18 zonas, 2 ou 4 motores')
ON CONFLICT (nome) DO NOTHING;

INSERT INTO tb_linha_producao (tx_name)
VALUES ('Extrusão Bausano')
ON CONFLICT (tx_name) DO NOTHING;

INSERT INTO tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name, tx_tipo_maquina)
SELECT 'host.docker.internal', '5033', l.id_linha_producao, 'Extrusora Bausano', 'Extrusora Bausano'
FROM tb_linha_producao l
WHERE l.tx_name = 'Extrusão Bausano'
  AND NOT EXISTS (SELECT 1 FROM tb_ihm WHERE tx_name = 'Extrusora Bausano');

INSERT INTO tb_registrador (nu_endereco, tx_descricao, id_ihm, nu_qtd_words, nu_divisor)
SELECT v.nu_endereco, v.tx_descricao, i.id_ihm, v.nu_qtd_words, v.nu_divisor
FROM tb_ihm i
CROSS JOIN (VALUES
    (0, 'etapa', 1, 1.0000),
    (1, 'alarme_aviso', 1, 1.0000),
    (2, 'alarme_parada', 1, 1.0000),
    (3, 'num_motores', 1, 1.0000),
    (4, 'num_zonas', 1, 1.0000),
    (5, 'status_maquina', 1, 1.0000),
    (6, 'rpm_pct_aplicado', 1, 10.0000),
    (7, 'ajuste_sp_c', 1, 10.0000),
    (8, 'alimentacao_pct_aplicado', 1, 10.0000),
    (9, 'ajuste_ferramenta_c', 1, 10.0000),
    (10, 'pressao_cabeca_bar', 1, 10.0000),
    (12, 'forca_kn', 1, 10.0000),
    (14, 'tonelada_atual', 1, 100.0000),
    (15, 'tonelada_min', 1, 100.0000),
    (16, 'tonelada_max', 1, 100.0000),
    (17, 'vazao_kg_h', 1, 10.0000),
    (18, 'potencia_kw', 1, 10.0000),
    (20, 'corrente_motor1', 1, 10.0000),
    (21, 'corrente_motor2', 1, 10.0000),
    (22, 'corrente_motor3', 1, 10.0000),
    (23, 'corrente_motor4', 1, 10.0000),
    (24, 'rpm_motor1', 1, 10.0000),
    (25, 'rpm_motor2', 1, 10.0000),
    (26, 'rpm_motor3', 1, 10.0000),
    (27, 'rpm_motor4', 1, 10.0000),
    (28, 'rpm_dosador', 1, 10.0000),
    (29, 'corrente_dosador', 1, 10.0000),
    (30, 'zona1_pv_c', 1, 10.0000),
    (31, 'zona2_pv_c', 1, 10.0000),
    (32, 'zona3_pv_c', 1, 10.0000),
    (33, 'zona4_pv_c', 1, 10.0000),
    (34, 'zona5_pv_c', 1, 10.0000),
    (35, 'zona6_pv_c', 1, 10.0000),
    (36, 'zona7_pv_c', 1, 10.0000),
    (37, 'zona8_pv_c', 1, 10.0000),
    (38, 'zona9_pv_c', 1, 10.0000),
    (39, 'zona10_pv_c', 1, 10.0000),
    (40, 'zona11_pv_c', 1, 10.0000),
    (41, 'zona12_pv_c', 1, 10.0000),
    (42, 'zona13_pv_c', 1, 10.0000),
    (43, 'zona14_pv_c', 1, 10.0000),
    (44, 'zona15_pv_c', 1, 10.0000),
    (45, 'zona16_pv_c', 1, 10.0000),
    (46, 'zona17_pv_c', 1, 10.0000),
    (47, 'zona18_pv_c', 1, 10.0000),
    (50, 'zona1_sp_c', 1, 10.0000),
    (51, 'zona2_sp_c', 1, 10.0000),
    (52, 'zona3_sp_c', 1, 10.0000),
    (53, 'zona4_sp_c', 1, 10.0000),
    (54, 'zona5_sp_c', 1, 10.0000),
    (55, 'zona6_sp_c', 1, 10.0000),
    (56, 'zona7_sp_c', 1, 10.0000),
    (57, 'zona8_sp_c', 1, 10.0000),
    (58, 'zona9_sp_c', 1, 10.0000),
    (59, 'zona10_sp_c', 1, 10.0000),
    (60, 'zona11_sp_c', 1, 10.0000),
    (61, 'zona12_sp_c', 1, 10.0000),
    (62, 'zona13_sp_c', 1, 10.0000),
    (63, 'zona14_sp_c', 1, 10.0000),
    (64, 'zona15_sp_c', 1, 10.0000),
    (65, 'zona16_sp_c', 1, 10.0000),
    (66, 'zona17_sp_c', 1, 10.0000),
    (67, 'zona18_sp_c', 1, 10.0000),
    (70, 'tempo_s', 1, 1.0000),
    (100, 'comando', 1, 1.0000)
) AS v (nu_endereco, tx_descricao, nu_qtd_words, nu_divisor)
WHERE i.tx_name = 'Extrusora Bausano'
  AND NOT EXISTS (
      SELECT 1 FROM tb_registrador r
      WHERE r.id_ihm = i.id_ihm AND r.tx_descricao = v.tx_descricao
  );

COMMIT;
