# Mapa de registradores — Extrusora Bausano

Contrato: todos os registradores são **holding registers** Modbus (função 03 leitura /
06,16 escrita), `D(n)` → registrador `n` DIRETO (sem offset). Words de 16 bits sem sinal;
grandezas decimais usam escala (o MES devolve a unidade dividindo por `nu_divisor`).

| Endereço | tx_descricao      | Sentido | Unidade/Escala      | Observação |
|---------:|-------------------|:-------:|----------------------|------------|
| 0        | `etapa`           | R       | 0..4                 | 0 parado · 1 aquecendo · 2 pronto · 3 produzindo · 4 alarme de parada |
| 1        | `alarme_aviso`    | R       | 0/1                  | Sinal físico real — toca e some sozinho quando a causa passa |
| 2        | `alarme_parada`   | R       | 0/1                  | Sinal físico real — trava até reset manual (comando 6) |
| 3        | `num_motores`     | R       | 2 ou 4               | Capacidade da instância — constante na sessão, lida pelo frontend |
| 4        | `num_zonas`       | R       | inteiro (18 na demo) | Capacidade da instância |
| 5        | `status_maquina`  | R       | 0 ou 49              | Contrato padrão do MES (0 parada · 49 em produção) — cabeçalho/uptime |
| 6        | `rpm_pct_aplicado` | R      | ×10 → %              | Rotação aplicada, em % da nominal (eco do comando `2xxxx`) |
| 7        | `ajuste_sp_c`     | R       | ×10, viés 50 → °C    | Ajuste aplicado a todos os setpoints: `°C = valor/10 − 50` (eco do comando `3xxxx`) |
| 8        | `alimentacao_pct_aplicado` | R | ×10 → %           | Alimentação do dosador aplicada (eco do comando `4xxxx`); 100 % = a rosca enche por completo |
| 9        | `ajuste_ferramenta_c` | R    | ×10, viés 50 → °C     | Ajuste EXTRA dos setpoints da ferramenta (zonas 11–18): `°C = valor/10 − 50` (eco do comando `5xxxx`) |
| 10       | `pressao_cabeca_bar` | R    | ×10 → bar            | Pressão na cabeça/matriz |
| 12       | `forca_kn`        | R       | ×10 → kN              | Força na cabeça |
| 14       | `tonelada_atual`  | R       | ×100 → t              | Força convertida em toneladas |
| 15       | `tonelada_min`    | R       | ×100 → t              | Pico mínimo desde o último "zerar tonelada" |
| 16       | `tonelada_max`    | R       | ×100 → t              | Pico máximo desde o último "zerar tonelada" |
| 17       | `vazao_kg_h`      | R       | ×10 → kg/h            | Vazão **estimada** pelo modelo (gêmeo digital) |
| 18       | `potencia_kw`     | R       | ×10 → kW              | Potência elétrica estimada (motores + resistências) |
| 20..23   | `corrente_motor1..4` | R    | ×10 → A               | Corrente no inversor de cada motor; só os primeiros `num_motores` têm valor real (os demais ficam 0) |
| 24..27   | `rpm_motor1..4`   | R       | ×10 → RPM             | Rotação de cada rosca (separa carga de rotação — base da calibração do twin) |
| 28       | `rpm_dosador`     | R       | ×10 → RPM             | Rotação do dosador (alimentador); acompanha a rotação das roscas |
| 29       | `corrente_dosador` | R      | ×10 → A               | Corrente do motor do dosador |
| 30..47   | `zona1..18_pv_c`  | R       | ×10 → °C              | Temperatura atual de cada zona (alimentação → cabeça) |
| 50..67   | `zona1..18_sp_c`  | R       | ×10 → °C              | Setpoint de cada zona |
| 70       | `tempo_s`         | R       | segundos              | Só corre com a máquina ligada |
| 100      | `comando`         | W       | inteiro               | 1 partida · 2 parar · 3 forçar aviso · 4 forçar parada · 5 zerar tonelada · 6 reset geral. Comandos com argumento embutido: `701..704` degradar motor N · `800` limpar falhas · `901..918` superaquecer zona N · `20000+10·%` rotação · `30000+10·(°C+50)` ajuste de setpoint · `40000+10·%` alimentação do dosador (20–100) · `50000+10·(°C+50)` ajuste extra da ferramenta. O CLP zera o registrador após tratar (handshake) |

## Sobre os 2 alarmes físicos

`alarme_aviso` e `alarme_parada` são registradores booleanos NORMAIS — não é preciso
nenhuma tabela ou detector de borda novo no MES. O coletor (`src/monitoramento/
data_processor.py`) já só grava uma linha em `tb_log_registrador` quando o valor de um
registrador MUDA (dedupe-on-change); então toda vez que um alarme toca (0→1) ou some
(1→0), o coletor grava exatamente uma linha com o timestamp real da mudança — que já É
o histórico de disparos, sem código novo. O relatório de período (`get_bausano_periodo`
em `_core.py`) só precisa ler essas 2 séries no intervalo e diferenciar as bordas de
subida/descida para montar a lista de eventos.

## Como isto vira linhas no banco

Cada linha da tabela acima vira uma linha em `tb_registrador` (`id_ihm` = a máquina
cadastrada em `tb_ihm`, `nu_endereco` = a coluna Endereço, `tx_descricao` = a coluna
tx_descricao, `nu_divisor` = a escala). Ver `cadastro_pg.sql`.
