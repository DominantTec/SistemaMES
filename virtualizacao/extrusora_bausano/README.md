# Extrusora Bausano — virtualização

Twin 3D + CLP virtual de uma **extrusora Bausano de perfil/tubo** (2 ou 4 motores, 18 zonas
de temperatura no canhão, pressão de cabeça, força/tonelada, 2 alarmes físicos reais —
aviso e parada). Mesmo molde do Forno Mufla / Tração e Flexão / Extrusora ACM: sem acesso
ao CLP do cliente — só a lista de grandezas levantada em reunião — então a máquina inteira
vive num mock Modbus TCP, e o mesmo servidor alimenta o 3D **e** o coletor do MES.

Diferente da 'Extrusora' (ACM) já cadastrada no projeto: esta é uma máquina **e um tipo de
máquina novo e separado** ('Extrusora Bausano') — não é uma linha de ACM, termina na
cabeça/matriz (sem laminação/esteira/guilhotina/pick&place).

## Estrutura
```
extrusora_bausano/
├── clp/
│   └── mock_clp_bausano.py     # servidor Modbus TCP :5033 — simula a máquina inteira
├── MODELO_MODBUS.md             # modelo da máquina e contrato de comandos
├── cadastro_pg.sql              # registra a máquina + tipo + 61 registradores no MES (PostgreSQL)
├── mapa_registradores.md        # mapa completo Modbus <-> tb_registrador
└── README.md                    # este arquivo
```

## Rodar (apresentação)
```powershell
python clp/mock_clp_bausano.py       # janela 1 — a máquina (2/4 motores via BAUSANO_MOTORES)
```
`▶ Partida` aquece as 18 zonas (~1 min de relógio) e entra em produção sozinha quando todas
estiverem no setpoint. `⚠ Forçar aviso` e `⛔ Forçar parada` disparam os 2 alarmes físicos
sob demanda (ótimo para a demo); eles também disparam organicamente (zona escapando do
setpoint → aviso; pressão crítica → parada). `✓ Reset alarmes` limpa os dois. `⟲ Zerar
tonelada` zera o pico/vale de tonelada (novo lote).

## Cadastro no MES + coletor real
```
1. Rode cadastro_pg.sql no banco (cria linha "Extrusão Bausano", máquina "Extrusora
   Bausano" apontando pro mock, tipo no catálogo e os 61 registradores). Idempotente.
2. O adaptador (src/monitoramento) copia a máquina para o Coletor em até 60 s.
3. Abra a máquina no PCP — a tela usa o componente ExtrusoraBausanoView (aba Tempo Real +
   aba Relatório de período, com export Excel).
```

## Os 2 alarmes físicos — por que não precisou de tabela nova

`alarme_aviso`/`alarme_parada` são registradores booleanos normais. O coletor do MES já só
grava uma linha em `tb_log_registrador` quando o valor de um registrador MUDA
(dedupe-on-change) — então cada vez que um alarme toca ou some, já vira uma linha com o
timestamp exato, de graça. O relatório de período só precisa ler essas 2 séries e detectar
as bordas de subida/descida (mesma técnica que outras telas do projeto já usam para achar
"nº de ensaios" ou "início do turno corrente" a partir de `tb_log_registrador`).

## Portas (rodam junto sem colidir)
| Serviço | Porta |
|---|---|
| API do MES | 8000 |
| Mock Modbus Extrusora ACM | 5032 |
| **Mock Modbus Extrusora Bausano** | **5033** |

Detalhes do twin e do mapa Modbus em [`MODELO_MODBUS.md`](MODELO_MODBUS.md) e
[`mapa_registradores.md`](mapa_registradores.md).
