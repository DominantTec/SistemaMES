# Extrusora — virtualização

Twin 3D + CLP virtual de uma **linha de extrusão de ACM** (painel composto de alumínio; IHM
Delta, tela *Operação*). Mesmo molde do Forno Mufla e da Tração e Flexão: não temos acesso ao
CLP — só a foto da IHM e a descrição do processo — então a máquina inteira vive num mock
Modbus TCP, e o mesmo servidor alimenta o 3D **e** o coletor do MES. É pra apresentação ao
cliente: mostra os dados da IHM no software e a representação 3D animada da linha inteira
(canhão → tidey → laminação de alumínio → compressão → esteira de resfriamento → guilhotina +
encoder → pick&place empilhando).

## Estrutura
```
extrusora/
├── clp/
│   └── mock_clp_extrusora.py   # servidor Modbus TCP :5032 — simula a linha inteira
├── twin3d/
│   ├── bridge.py               # ponte Modbus<->HTTP :8012
│   ├── twin3d.html             # cena three.js + painel estilo IHM
│   └── README.md               # detalhes do twin, modelo e contrato da API
├── cadastro_mes.sql            # registra a máquina + registradores no MES
└── README.md                   # este arquivo
```

## Rodar (apresentação)
```powershell
python clp/mock_clp_extrusora.py     # janela 1 — a máquina
python twin3d/bridge.py              # janela 2 — a ponte do 3D
# abra http://127.0.0.1:8012
```
A linha começa parada. **▶ Partida** roda em modo livre (sem meta); para produzir contra
uma meta, use o fluxo pelo PCP descrito abaixo.

## Produção comandada pelo PCP

A linha **parte parada**. Quem manda produzir é o MES: o gerente configura a meta da
máquina e inicia o turno, e a ordem desce até o CLP.

```
tela de config        API           coletor (Modbus)          mock CLP :5032
  meta (m)     ─► tb_ihm + log ─► sync_meta_to_ihm   ─► D80  meta
  iniciar turno ─► tb_turno_    ─► sync_turno_to_ihm ─► D82  turno_ativo  ─┐
                   ocorrencia                          D83  turno_id      │ borda de
                                                       D84+ nome (ASCII)  │ subida
                                                                          ▼
                                            aquece o canhão → produz → para na meta
                                                                          │
  painel ◄── API ◄── tb_log_registrador ◄── coletor ◄── D71..D76 (status_maquina,
                                                        produzido, meta_atingida…)
```

**Por que o sentido inverte aqui.** O resto do mapa é CLP→MES. Este bloco é MES→CLP —
é o que um MES real faz ao liberar produção para um CLP. O twin não consulta a API do
MES em momento nenhum: o nome do turno e a meta que ele mostra vieram dos registradores,
então o banner só aparece se a ordem **realmente chegou na máquina**.

O bloco `D71..D76` usa os **nomes de contrato do MES** (`status_maquina`, `produzido`,
`meta`, …), os mesmos das IHM reais. É isso que faz OEE, produzido × meta e a linha do
tempo funcionarem no painel padrão sem nenhum código específico de extrusora.

`status_maquina` publica 49 (Em Produção), 0 (Parada) ou 4 (Limpeza) — os códigos que o
cálculo de OEE do MES já entende.

### Roteiro da demonstração
1. Suba o mock, a ponte e o stack do PCP.
2. Abra o twin (`:8012`) e o PCP (`/maquina/1009`) lado a lado.
3. No PCP → **Configurações**: defina a meta da Extrusora (em metros) e crie um turno
   para a linha *Extrusão*.
4. **Inicie o turno**. Em segundos o twin mostra o banner com o nome do turno e a meta,
   e o canhão começa a aquecer (~1 min até o perfil).
5. A linha produz; a metragem sobe nas duas telas. Ao bater a meta ela **para sozinha**
   e o banner vira "meta atingida".

Meta 0 não desce para o CLP: o caminho de meta do MES ignora zeros de propósito (a IHM
real devolve 0 no registrador, e o valor bom é sempre o último que o usuário definiu).

## Portas (rodam junto sem colidir)
| Serviço | Porta |
|---|---|
| API do MES | 8000 |
| Twin Forno Mufla | 8010 |
| Twin Tração e Flexão | 8011 |
| **Twin Extrusora** | **8012** |
| Mock Modbus Extrusora | 5032 |

Detalhes de máquina, modelo e mapa Modbus em [`twin3d/README.md`](twin3d/README.md).
