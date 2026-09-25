"""
Mock CLP — Extrusora ACM (painel composto de alumínio)  ·  servidor Modbus TCP em Python

Por que existe: a extrusora ainda não tem CLP acessível — só temos a foto da IHM
(tela "Operação", Delta) e a descrição do processo. Este script sobe um servidor Modbus TCP
que simula a linha inteira e expõe o mapa de registradores. Assim, DUAS coisas leem a MESMA
fonte de verdade:

    twin3d/bridge.py  (HTTP p/ o 3D)  ─┐
                                       ├──► mock_clp_extrusora.py  (Modbus TCP :5032)
    src/monitoramento (coletor do MES) ┘

Processo (ACM):
  canhão de 8 zonas -> TIDEY (matriz plana; sai a chapa de polímero) -> laminação (duas bobinas
  de alumínio entram por cima e por baixo) -> rolo de compressão (prensa as 3 camadas) ->
  esteira de ventiladores (resfriamento) -> guilhotina + encoder (o encoder conta a metragem e
  a guilhotina corta no comprimento programado) -> garra pick&place empilha as peças.

Contrato de endereçamento (mesmo estilo do Forno Mufla / AS300):
  - D(n) -> holding register n DIRETO (sem o offset 4096 da convenção DVP)
  - inteiros 16 bits SEM SINAL, escalados (o MES aplica nu_divisor p/ voltar à unidade)
  - comando: escreve D100; o CLP zera após tratar (handshake)

Ordem de produção vinda do PCP (D80..D95) — o sentido do dado se INVERTE aqui:
o resto do mapa é CLP->MES, este bloco é MES->CLP. Quem escreve é o coletor
(src/monitoramento/data_processor.py), exatamente como um MES escreve a receita
num CLP real. O CLP só obedece: partiu turno, produz; bateu a meta, para.

  D80  meta            (m)     alvo do turno — a "quantidade" do PCP é metragem aqui
  D82  turno_ativo     (0/1)   1 = turno em andamento no PCP
  D83  turno_id                id_ocorrencia do turno (rastreabilidade)
  D84..D95 turno_nome           nome do turno em ASCII, 2 chars por word

Texto em registrador não é gambiarra: é como as IHM Delta guardam string (2 bytes
por D). Manter o nome do turno no MESMO canal Modbus evita que o twin precise falar
com a API do MES — o contrato continua sendo um só.

Uso:
  python mock_clp_extrusora.py           # porta 5032
  python mock_clp_extrusora.py 5033      # outra porta
"""
import asyncio, sys
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext
from pymodbus.server import StartAsyncTcpServer

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5032

# ---------- ritmo da simulação ----------
DT = 0.05             # passo de parede (s)
SPEED = 12.0          # aceleração (12 s de máquina por 1 s real) — aquece em ~1 min de relógio
T_AMB = 25.0          # °C

# ---------- perfil térmico das 8 zonas do canhão (alimentação -> tidey) ----------
# Zona 1 = traseira (junto ao redutor, alimentação); zona 8 = dianteira (junto ao tidey).
ZONAS_SP   = [165.0, 180.0, 190.0, 195.0, 200.0, 205.0, 210.0, 215.0]
TIDEY_SP   = 220.0    # °C — tidey (matriz plana / die)
TRANSIC_SP = 210.0    # °C — adaptador de transição canhão->tidey
K_AQUEC    = 0.020    # 1/s — constante de 1ª ordem do aquecimento das bandas
K_RESFRIA  = 0.006    # 1/s — perda p/ o ambiente quando desligado
TOL_ZONA   = 3.0      # °C — tolerância p/ considerar a zona "no setpoint"
CALOR_VISC = 6.0      # °C acima do SP que o cisalhamento empurra em produção

# ---------- setpoints de operação (da IHM) ----------
ROSCA_RPM_SP   = 60.0    # RPM da rosca (extrusora)
DOSADOR_RPM_SP = 60.0    # RPM do dosador
VENTILADOR_HZ  = 40.0    # Hz dos ventiladores da esteira de resfriamento

# ---------- linha de laminação / corte (downstream ACM) ----------
VEL_LINHA_SP = 6.0       # m/min — velocidade da linha (rolos/esteira)
CORTE_LEN    = 3.0       # m — comprimento de corte (a guilhotina corta a cada 3 m)

# ---------- constantes de acionamento (calibram p/ bater ~com a foto da IHM) ----------
I_MOTOR_BASE = 25.0      # A — corrente de vazio do motor da rosca
I_MOTOR_K    = 2.9       # A por RPM (60 RPM -> ~200 A)
PRESSAO_MAX  = 150.0     # bar — pressão de tidey em regime
TORQUE_MAX   = 8.0       # ton — leitura de torque/nível da rosca em regime
VAZAO_K      = 4.2       # kg/h por RPM (60 RPM -> ~252 kg/h)
I_DOSADOR    = 4.5       # A — corrente do dosador em trabalho

# ---------- etapas (progressão -> vira a linha do tempo na tela) ----------
ETAPA_PARADO, ETAPA_AQUEC, ETAPA_PRONTO, ETAPA_PRODUZ, ETAPA_LIMPEZA, ETAPA_RESFRIA = 0, 1, 2, 3, 4, 5

# ---------- códigos de status do contrato do MES ----------
# São os mesmos códigos das IHM reais (tb_depara_motivo_parada): o MES calcula OEE
# somando os intervalos em que status_maquina == 49. Publicar nesse código é o que
# faz a extrusora aparecer "Em Produção" no painel sem nenhum caso especial.
ST_PARADA, ST_LIMPEZA, ST_PRODUZINDO = 0, 4, 49

# ---------- bloco da ordem vinda do PCP ----------
D_META, D_TURNO_ATIVO, D_TURNO_ID, D_TURNO_NOME, N_NOME_WORDS = 80, 82, 83, 84, 12

# ---- datastore (zero_mode: endereço == índice) ----
slave = ModbusSlaveContext(
    hr=ModbusSequentialDataBlock(0, [0] * 256),
    co=ModbusSequentialDataBlock(0, [0] * 256),
    di=ModbusSequentialDataBlock(0, [0] * 256),
    ir=ModbusSequentialDataBlock(0, [0] * 256),
)
context = ModbusServerContext(slaves=slave, single=True)


def set_word(dn, v):
    """Grava um inteiro sem sinal, saturando em 0..65535 (word Modbus)."""
    slave.setValues(3, dn, [max(0, min(int(round(v)), 65535))])


def get_word(dn):
    return int(slave.getValues(3, dn, 1)[0])


class Sim:
    def __init__(self):
        self._zerar()

    def _zerar(self):
        self.tempo = 0.0
        self.zonas = [T_AMB] * 8
        self.tidey = T_AMB
        self.transicao = T_AMB
        self.rosca_rpm = 0.0
        self.dosador_rpm = 0.0
        self.pressao = 0.0
        self.torque = 0.0
        self.corrente = 0.0
        self.vazao = 0.0
        self.vel_linha = 0.0        # m/min — velocidade da linha
        self.metragem_atual = 0.0   # m — desde o último corte (o encoder zera a cada corte)
        self.cortes = 0             # nº de peças cortadas/empilhadas
        self.ligado = False         # aquecimento ligado (partida dada)
        self.produzindo = False     # rosca + dosador + laminação girando
        self.dosador = False
        self.degasagem = False
        self.limpeza = False
        self.etapa = ETAPA_PARADO
        # ---- ordem do PCP ----
        self.produzido = 0.0      # m — metragem do turno corrente (o que o MES conta)
        self.meta = 0.0           # m — alvo lido de D80
        self.meta_atingida = False
        self.origem_pcp = False   # a partida veio do PCP (e não do botão do twin)
        self.turno_ativo = False  # última borda vista em D82


sim = Sim()


def _todas_zonas_prontas():
    if any(abs(pv - sp) > TOL_ZONA for pv, sp in zip(sim.zonas, ZONAS_SP)):
        return False
    return abs(sim.tidey - TIDEY_SP) <= TOL_ZONA and abs(sim.transicao - TRANSIC_SP) <= TOL_ZONA


def _tratar_comando():
    """D100: 1=partida 2=parar 3=dosador(toggle) 4=degasagem(toggle) 5=limpeza(toggle) 6=zerar."""
    cmd = get_word(100)
    if cmd == 0:
        return
    if cmd == 1:                       # PARTIDA: liga o aquecimento (produção entra sozinha ao aquecer)
        sim.ligado = True
        sim.limpeza = False
        sim.origem_pcp = False         # partida na mão, pelo botão do twin
        sim.meta_atingida = False      # destrava: o operador mandou rodar de novo
        if sim.etapa in (ETAPA_PARADO, ETAPA_RESFRIA):
            sim.etapa = ETAPA_AQUEC
    elif cmd == 2:                     # PARAR: derruba tudo e começa a esfriar
        sim.ligado = False
        sim.produzindo = False
        sim.dosador = False
        sim.limpeza = False
        sim.etapa = ETAPA_RESFRIA
    elif cmd == 3:
        sim.dosador = not sim.dosador
    elif cmd == 4:
        sim.degasagem = not sim.degasagem
    elif cmd == 5:                     # LIMPEZA: gira a rosca lento sem material p/ purgar
        sim.limpeza = not sim.limpeza
    elif cmd == 6:
        sim._zerar()
        # Re-sincroniza a borda com o registrador: sem isto, zerar com turno aberto
        # no PCP produziria uma borda de subida fantasma e a linha religaria sozinha.
        sim.turno_ativo = bool(get_word(D_TURNO_ATIVO))
    set_word(100, 0)


def _tratar_ordem_pcp():
    """Lê o bloco escrito pelo MES (D80/D82) e reage às bordas do turno.

    Borda de SUBIDA  -> a ordem chegou: zera a contagem e dá partida sozinha.
    Borda de DESCIDA -> o gerente finalizou o turno no PCP: para a linha.
    O CLP não sabe o que é um turno; ele só obedece a um bit e a um alvo — que é
    exatamente o que um CLP real recebe de um MES.
    """
    ativo = bool(get_word(D_TURNO_ATIVO))
    sim.meta = get_word(D_META)          # metragem alvo (a "quantidade" do PCP)

    if ativo and not sim.turno_ativo:     # subida: turno iniciado no PCP
        sim.produzido = 0.0
        sim.meta_atingida = False
        sim.origem_pcp = True
        sim.ligado = True
        sim.limpeza = False
        if sim.etapa in (ETAPA_PARADO, ETAPA_RESFRIA):
            sim.etapa = ETAPA_AQUEC
    elif not ativo and sim.turno_ativo:   # descida: turno finalizado no PCP
        sim.ligado = False
        sim.produzindo = False
        sim.dosador = False
        sim.origem_pcp = False
        sim.etapa = ETAPA_RESFRIA

    sim.turno_ativo = ativo


def _aproxima(pv, alvo, k, dt):
    return pv + (alvo - pv) * min(k * dt, 1.0)


def _passo(dt):
    # ---- térmica das zonas / tidey ----
    aquece = sim.ligado or sim.limpeza
    for i in range(8):
        if aquece:
            alvo = ZONAS_SP[i] + (CALOR_VISC * min(sim.vazao / 200.0, 1.0) if sim.produzindo else 0.0)
            sim.zonas[i] = _aproxima(sim.zonas[i], alvo, K_AQUEC, dt)
        else:
            sim.zonas[i] = _aproxima(sim.zonas[i], T_AMB, K_RESFRIA, dt)
    sim.tidey = _aproxima(sim.tidey, TIDEY_SP if aquece else T_AMB, K_AQUEC, dt)
    sim.transicao = _aproxima(sim.transicao, TRANSIC_SP if aquece else T_AMB, K_AQUEC, dt)

    # ---- decide produção (auto-entra quando o canhão chega no perfil) ----
    # o dosador só liga AO ENTRAR em produção (uma vez) — depois o operador pode
    # desligá-lo pelo botão sem que o passo seguinte religue sozinho.
    if sim.ligado and not sim.limpeza and not sim.meta_atingida and _todas_zonas_prontas():
        if not sim.produzindo:
            sim.produzindo = True
            sim.dosador = True
    if not sim.ligado:
        sim.produzindo = False

    # ---- acionamento da rosca ----
    if sim.produzindo:
        sim.rosca_rpm = _aproxima(sim.rosca_rpm, ROSCA_RPM_SP, 0.5, dt)
        sim.dosador_rpm = _aproxima(sim.dosador_rpm, DOSADOR_RPM_SP if sim.dosador else 0.0, 0.5, dt)
    elif sim.limpeza:                  # purga: rosca a ~30% sem dosador
        sim.rosca_rpm = _aproxima(sim.rosca_rpm, ROSCA_RPM_SP * 0.3, 0.4, dt)
        sim.dosador_rpm = _aproxima(sim.dosador_rpm, 0.0, 0.6, dt)
    else:
        sim.rosca_rpm = _aproxima(sim.rosca_rpm, 0.0, 0.6, dt)
        sim.dosador_rpm = _aproxima(sim.dosador_rpm, 0.0, 0.6, dt)

    alvo_vazao = VAZAO_K * sim.rosca_rpm if (sim.produzindo and sim.dosador) else 0.0
    sim.vazao = _aproxima(sim.vazao, alvo_vazao, 0.3, dt)

    # pressão de tidey acompanha a vazão (material comprimido contra a matriz plana)
    frac = sim.rosca_rpm / ROSCA_RPM_SP if ROSCA_RPM_SP else 0.0
    alvo_pressao = PRESSAO_MAX * (sim.vazao / (VAZAO_K * ROSCA_RPM_SP)) if sim.produzindo else \
                   (PRESSAO_MAX * 0.15 * frac if sim.limpeza else 0.0)
    sim.pressao = _aproxima(sim.pressao, alvo_pressao, 0.25, dt)

    carga = 0.5 * frac + 0.5 * (sim.pressao / PRESSAO_MAX if PRESSAO_MAX else 0.0)
    sim.corrente = I_MOTOR_BASE + I_MOTOR_K * sim.rosca_rpm * (0.7 + 0.3 * carga) if sim.rosca_rpm > 0.5 else 0.0
    sim.torque = _aproxima(sim.torque, TORQUE_MAX * carga if sim.rosca_rpm > 0.5 else 0.0, 0.3, dt)

    # ---- linha de laminação / esteira / corte ----
    # sem dosador não há material -> a linha para de avançar (não sai chapa pelo tidey)
    alvo_vel = VEL_LINHA_SP if (sim.produzindo and sim.dosador) else 0.0
    sim.vel_linha = _aproxima(sim.vel_linha, alvo_vel, 0.3, dt)
    avanco = sim.vel_linha * dt / 60.0          # metros que a linha avançou nesse passo
    sim.metragem_atual += avanco
    sim.produzido += avanco                      # metragem do turno (contador do MES)
    while sim.metragem_atual >= CORTE_LEN:       # o encoder atingiu o comprimento -> corta
        sim.metragem_atual -= CORTE_LEN
        sim.cortes += 1

    # ---- meta batida -> a linha para sozinha ----
    # Só vale para ordem vinda do PCP: partida na mão é produção livre, sem alvo.
    if sim.origem_pcp and sim.meta > 0 and not sim.meta_atingida and sim.produzido >= sim.meta:
        sim.meta_atingida = True
        sim.ligado = False
        sim.produzindo = False
        sim.dosador = False
        sim.etapa = ETAPA_RESFRIA

    # o relógio só corre com a máquina ativa -> a linha do tempo do gráfico fica limpa
    if sim.ligado or sim.limpeza:
        sim.tempo += dt

    # ---- etapa (linha do tempo) ----
    if sim.limpeza:
        sim.etapa = ETAPA_LIMPEZA
    elif sim.produzindo:
        sim.etapa = ETAPA_PRODUZ
    elif sim.ligado:
        sim.etapa = ETAPA_PRONTO if _todas_zonas_prontas() else ETAPA_AQUEC
    else:
        sim.etapa = ETAPA_RESFRIA if max(sim.zonas) > T_AMB + 5 else ETAPA_PARADO


def _publicar():
    if sim.limpeza:
        modo = 3
    elif sim.produzindo:
        modo = 2
    elif sim.ligado:
        modo = 1
    else:
        modo = 0

    down = 1 if sim.produzindo else 0   # laminação/compressão/esteira/guilhotina seguem a produção

    # ---- estado ----
    set_word(0, modo)                          # 0 parado 1 aquecendo 2 produzindo 3 limpeza
    set_word(1, 1 if (sim.ligado or sim.limpeza) else 0)
    set_word(2, 1 if sim.dosador else 0)
    set_word(3, 1 if sim.degasagem else 0)
    set_word(4, 1 if sim.limpeza else 0)
    set_word(5, sim.etapa)                     # 0 parado 1 aquec 2 pronto 3 produz 4 limpeza 5 resfria
    set_word(6, 1 if _todas_zonas_prontas() else 0)
    # ---- processo ----
    set_word(10, sim.pressao * 10)             # x10  -> bar
    set_word(12, sim.torque * 10)              # x10  -> ton
    set_word(14, sim.corrente * 10)            # x10  -> A (motor da extrusora)
    set_word(16, sim.rosca_rpm * 10)           # x10  -> RPM (rosca)
    set_word(18, sim.dosador_rpm * 10)         # x10  -> RPM (dosador)
    set_word(20, (I_DOSADOR if sim.dosador_rpm > 1 else 0.0) * 10)  # x10 -> A (dosador)
    set_word(22, (VENTILADOR_HZ if sim.produzindo else 0.0) * 10)   # x10 -> Hz (ventiladores da esteira)
    set_word(24, sim.vazao)                    #      -> kg/h
    # ---- zonas do canhão (1..8, alimentação -> tidey) ----
    for i in range(8):
        set_word(30 + i, sim.zonas[i] * 10)    # x10 -> °C  (PV)
        set_word(40 + i, ZONAS_SP[i] * 10)     # x10 -> °C  (SP)
    # ---- tidey / transição ----
    set_word(50, sim.tidey * 10)               # x10 -> °C
    set_word(51, TIDEY_SP * 10)
    set_word(52, sim.transicao * 10)           # x10 -> °C
    set_word(53, TRANSIC_SP * 10)
    # ---- laminação / corte ----
    set_word(60, down)                         # alumínio (as duas bobinas alimentando)
    set_word(61, down)                         # rolo de compressão
    set_word(62, down)                         # esteira de ventiladores (resfriamento)
    set_word(63, down)                         # guilhotina habilitada
    set_word(64, sim.vel_linha * 10)           # x10 -> m/min
    set_word(65, sim.metragem_atual * 10)      # x10 -> m (desde o último corte)
    set_word(66, CORTE_LEN * 10)               # x10 -> m (comprimento de corte)
    set_word(67, sim.cortes)                   #      -> nº de peças cortadas/empilhadas
    # ---- tempo ----
    set_word(70, sim.tempo)                    #      -> s

    # ---- contrato padrão do MES (mesmos nomes das IHM reais) ----
    # É este bloco que acende OEE, produzido x meta e a linha do tempo do painel
    # sem nenhum código específico de extrusora do lado do MES.
    if sim.limpeza:
        status = ST_LIMPEZA
    elif sim.produzindo:
        status = ST_PRODUZINDO
    else:
        status = ST_PARADA
    set_word(71, status)                       #      -> 0 parada · 4 limpeza · 49 em produção
    set_word(72, sim.produzido)                #      -> m produzidos no turno (aprovado)
    set_word(73, sim.produzido)                #      -> m totais (sem refugo nesta linha)
    set_word(74, 0)                            #      -> refugo
    set_word(75, 1 if sim.meta_atingida else 0)
    set_word(76, 1 if sim.origem_pcp else 0)   #      -> a ordem veio do PCP


async def updater():
    while True:
        _tratar_comando()
        _tratar_ordem_pcp()
        _passo(DT * SPEED)
        _publicar()
        await asyncio.sleep(DT)


async def main():
    sim._zerar()
    _publicar()
    print(f"Mock CLP Extrusora ACM — Modbus TCP em {HOST}:{PORT}")
    print(f"  8 zonas {ZONAS_SP[0]:.0f}..{ZONAS_SP[-1]:.0f} °C · tidey {TIDEY_SP:.0f} °C · "
          f"rosca {ROSCA_RPM_SP:.0f} RPM · linha {VEL_LINHA_SP:.0f} m/min · corte {CORTE_LEN:.0f} m · {SPEED:.0f}x")
    print("  D(n) -> holding register n direto | words sem sinal, escaladas")
    print("  Comando D100: 1=partida 2=parar 3=dosador 4=degasagem 5=limpeza 6=zerar")
    print("  Ordem do PCP: D80=meta(m) D82=turno_ativo D83=turno_id D84..D95=nome (ASCII)")
    print("  A linha parte na borda de subida de D82 e para sozinha ao bater a meta.")
    asyncio.create_task(updater())
    try:
        await StartAsyncTcpServer(context=context, address=(HOST, PORT))
    except OSError as e:
        print(f"ERRO ao abrir a porta {PORT}: {e}\nTente outra: python mock_clp_extrusora.py 5033")


if __name__ == "__main__":
    asyncio.run(main())
