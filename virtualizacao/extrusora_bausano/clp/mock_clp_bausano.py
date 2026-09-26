"""
Mock CLP — Extrusora Bausano (perfil/tubo plástico, monoss ou duplaraosca)  ·  servidor
Modbus TCP em Python

Por que existe: ainda não temos CLP/IHM acessível da Bausano do cliente — só a lista de
grandezas levantada em reunião. Este script sobe um servidor Modbus TCP que simula a
máquina inteira e expõe o mapa de registradores. Assim, DUAS coisas leem a MESMA fonte
de verdade:

    twin3d/bridge.py  (HTTP p/ o 3D legado)  ─┐
                                              ├──► mock_clp_bausano.py  (Modbus TCP :5033)
    src/monitoramento (coletor do MES)       ─┘

Diferente da Extrusora ACM já cadastrada no projeto: a Bausano NÃO é uma linha de ACM —
não tem tidey/laminação/esteira/guilhotina/pick&place. Termina na cabeça/matriz. É uma
extrusora "genérica" de perfil, com:
  - 18 zonas de temperatura no canhão (alimentação -> cabeça)
  - 2 OU 4 motores (NUM_MOTORES abaixo — "configurável" por instância da máquina)
  - pressão da cabeça, força e tonelada (mín/máx/atual, com pico/vale desde o último reset)
  - 2 alarmes FÍSICOS discretos e reais: aviso (toca e some sozinho) e parada (trava a
    máquina até o operador resetar) — não são limiares calculados pelo MES, são os sinais
    que o painel elétrico da própria Bausano dispara.

A FÍSICA (corrente × rotação, pressão × vazão × temperatura, vazão, potência) vem do mesmo
módulo que o gêmeo digital do PCP usa: src/api/services/twin/fisica_bausano.py. Assim o
mock e o modelo do twin não divergem — e, na máquina real, é a calibração do twin que
ajusta esses parâmetros.

Contrato de endereçamento (mesmo estilo do Forno Mufla / Extrusora ACM):
  - D(n) -> holding register n DIRETO (sem offset)
  - inteiros 16 bits SEM SINAL, escalados (o MES aplica nu_divisor p/ voltar à unidade)
  - comando: escreve D100; o CLP zera após tratar (handshake)

O achado-chave do design (ver memória do projeto): os 2 alarmes são registradores 0/1
NORMAIS (D1/D2). O coletor do MES já só grava uma linha em tb_log_registrador quando o
valor MUDA (dedupe-on-change) — então cada vez que um alarme toca/some já vira uma linha
com o timestamp exato, de graça, sem nenhum código de "detecção de borda" no coletor.

Uso:
  python mock_clp_bausano.py           # porta 5033
  python mock_clp_bausano.py 5034      # outra porta
  BAUSANO_MOTORES=2 python mock_clp_bausano.py   # simula a variante de 2 motores (default 4)
"""
import asyncio, importlib.util, math, os, random, sys
from pathlib import Path
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext
from pymodbus.server import StartAsyncTcpServer

# ---------- física compartilhada com o gêmeo digital ----------
_FISICA = Path(__file__).resolve().parents[3] / "src" / "api" / "services" / "twin" / "fisica_bausano.py"
_spec = importlib.util.spec_from_file_location("fisica_bausano", _FISICA)
fb = importlib.util.module_from_spec(_spec)
sys.modules["fisica_bausano"] = fb        # dataclasses precisa do módulo registrado
_spec.loader.exec_module(fb)

HOST = "0.0.0.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5033

# ---------- "configurabilidade" pedida pelo cliente ----------
# Só no mock por enquanto: quantos motores essa instância da máquina tem. O frontend lê
# D3 (num_motores) e desenha só os cards/eixos correspondentes — não é cadastro no banco.
NUM_MOTORES = int(os.environ.get("BAUSANO_MOTORES", "4"))
if NUM_MOTORES not in (2, 4):
    NUM_MOTORES = 4
NUM_ZONAS = 18   # fixo nesta demo — o cliente citou 18 zonas
P = fb.replace(fb.DEFAULT, n_motores=NUM_MOTORES, n_zonas=NUM_ZONAS)

# ---------- ritmo da simulação ----------
DT = 0.05
SPEED = 12.0     # 12 s de máquina por 1 s real -> aquece em ~1 min de relógio
T_AMB = fb.T_AMB

# ---------- perfil térmico das 18 zonas (alimentação -> cabeça) ----------
# Zona 1 = garganta de alimentação (costuma ser refrigerada a água -> mais fria);
# zonas seguintes sobem em rampa até a cabeça/matriz.
ZONAS_SP_BASE = [140.0] + [round(155.0 + i * 3.2, 1) for i in range(NUM_ZONAS - 1)]
# Constantes do modelo estão em 1/s REAL; o mock integra em tempo de MÁQUINA (×SPEED).
K_AQUEC   = P.k_aquec / SPEED
K_RESFRIA = P.k_resfria / SPEED
TOL_ZONA  = fb.TOL_ZONA
CALOR_VISC = P.calor_visc      # °C acima do SP que o cisalhamento empurra em produção

# ---------- acionamento ----------
ROSCA_RPM_SP  = P.rpm_nom

# ---------- dosador (alimentador gravimétrico/volumétrico) ----------
# Acompanha a rotação das roscas: alimenta proporcionalmente à vazão. Sem cadastro no modelo
# físico do twin — é só uma grandeza a mais publicada para a IHM (D28/D29).
DOSADOR_RPM_NOM = P.dosador_rpm_nom   # RPM em regime nominal das roscas (mesmo valor do modelo do twin)
DOSADOR_I0, DOSADOR_K_I = 1.5, 0.16   # A: corrente de vazio e por RPM

# ---------- limiares dos alarmes reais (organicamente disparados) ----------
AVISO_ZONA_DELTA  = P.aviso_zona_delta   # °C acima do SP -> aviso
PARADA_PRESSAO    = P.pressao_parada     # bar -> parada (trava até reset)

# ---------- pico térmico que dispara o aviso organicamente ----------
# UM evento por vez (zona sorteada), num intervalo em SEGUNDOS REAIS (não por zona, não por
# tick) e com duração/piso longos o bastante pra dar tempo de ver o alarme no MES e no twin.
SPIKE_INTERVALO_MIN_S   = 50.0   # segundos reais até o próximo pico (mínimo)
SPIKE_INTERVALO_MAX_S   = 110.0  # segundos reais até o próximo pico (máximo)
SPIKE_DURACAO_MAQ_S     = 70.0   # segundos de MÁQUINA que o pico térmico dura (~6s reais a 12x)
SPIKE_DEMO_MAQ_S        = 480.0  # pico "de demonstração" (comando 9xx): ~40 s reais
AVISO_DURACAO_MIN_MAQ_S = 36.0   # piso: uma vez ligado, o aviso fica pelo menos ~3s reais

# ---------- falha de motor (demo) ----------
# O motor degrada aos poucos (rolamento/enrolamento): a corrente sobe até FALHA_FATOR_MAX
# vezes o esperado pra mesma rotação. O resíduo vs. modelo é o que o twin usa p/ detectar.
FALHA_FATOR_MAX = 1.32
FALHA_TAXA_S    = 1 / 25.0       # fração da falha completa por segundo REAL

# ---------- etapas (progressão -> linha do tempo na tela) ----------
ETAPA_PARADO, ETAPA_AQUEC, ETAPA_PRONTO, ETAPA_PRODUZ, ETAPA_ALARME = 0, 1, 2, 3, 4

# ---- datastore (zero_mode: endereço == índice) ----
slave = ModbusSlaveContext(
    hr=ModbusSequentialDataBlock(0, [0] * 256),
    co=ModbusSequentialDataBlock(0, [0] * 256),
    di=ModbusSequentialDataBlock(0, [0] * 256),
    ir=ModbusSequentialDataBlock(0, [0] * 256),
)
context = ModbusServerContext(slaves=slave, single=True)


def set_word(dn, v):
    slave.setValues(3, dn, [max(0, min(int(round(v)), 65535))])


def get_word(dn):
    return int(slave.getValues(3, dn, 1)[0])


class Sim:
    def __init__(self):
        self._zerar_tudo()
        self.rpm_pct = 100.0      # ajuste operacional (comando 2xxxx) — % da rotação nominal
        self.offset_c = 0.0       # ajuste operacional (comando 3xxxx) — °C somados aos SPs
        self.offset_fer_c = 0.0   # ajuste extra da ferramenta, zonas 11..18 (comando 5xxxx) — °C
        self.alim_pct = 100.0     # alimentação do dosador (comando 4xxxx) — % do que a rosca consome

    def _zerar_tudo(self):
        self.tempo = 0.0
        self.zonas = [T_AMB] * NUM_ZONAS
        self.motor_rpm = [0.0] * NUM_MOTORES
        self.corrente = [0.0] * NUM_MOTORES
        self.dosador_rpm = 0.0
        self.t_pressao_alta = 0.0   # s reais com a pressão acima do limite de parada
        self.pressao = 0.0
        self.forca = 0.0
        self.tonelada_atual = 0.0
        self.tonelada_min = None
        self.tonelada_max = None
        self.ligado = False       # aquecimento ligado (partida dada)
        self.produzindo = False
        self.aviso = False        # alarme de aviso — some sozinho quando a causa passa
        self.parada = False       # alarme de parada — TRAVA até reset (comando 6)
        self.zona_spike = [0.0] * NUM_ZONAS   # segundos de MÁQUINA restantes de pico térmico por zona
        self.prox_spike_em = random.uniform(SPIKE_INTERVALO_MIN_S, SPIKE_INTERVALO_MAX_S)  # s reais
        self.aviso_ate = 0.0      # sim.tempo (máquina) até quando o aviso não pode desligar
        self.falha = [0.0] * NUM_MOTORES      # 0..1 — progresso da degradação de cada motor
        self.falha_alvo = [0.0] * NUM_MOTORES
        self.etapa = ETAPA_PARADO
        self.vazao = 0.0
        self.kw = 0.0


sim = Sim()


def zonas_sp():
    return fb.perfil_sp(P, ZONAS_SP_BASE, sim.offset_c, sim.offset_fer_c)


def _todas_zonas_prontas():
    return all(abs(pv - sp) <= TOL_ZONA for pv, sp in zip(sim.zonas, zonas_sp()))


def _tratar_comando():
    """D100 — 1=partida 2=parar 3=forçar aviso 4=forçar parada 5=zerar tonelada 6=reset geral
    e comandos com argumento embutido no valor (o registrador é o único ESCRITO pelo MES):
        701..704  degradar o motor N (falha gradual de corrente)
        800       limpar falhas dos motores
        901..918  superaquecer a zona N (pico térmico longo -> alarme de aviso)
        20000+10·p  rotação das roscas em p % da nominal (20..150 %)
        30000+10·(o+50)  ajuste de setpoint de todas as zonas em o °C (-30..+30)
        40000+10·a  alimentação do dosador em a % (20..100)
        50000+10·(o+50)  ajuste EXTRA da ferramenta (zonas 11..18) em o °C (-30..+30)
    """
    cmd = get_word(100)
    if cmd == 0:
        return
    if cmd == 1:                          # PARTIDA
        if not sim.parada:                # alarme de parada precisa de reset antes
            sim.ligado = True
    elif cmd == 2:                        # PARAR
        sim.ligado = False
        sim.produzindo = False
    elif cmd == 3:                        # forçar o alarme de AVISO (demo) — toggle
        if sim.aviso:
            sim.aviso = False
        else:
            sim.aviso = True
            sim.aviso_ate = sim.tempo + AVISO_DURACAO_MIN_MAQ_S   # mesmo piso do evento orgânico
    elif cmd == 4:                        # forçar o alarme de PARADA (demo) — sempre liga
        sim.parada = True
        sim.ligado = False
        sim.produzindo = False
    elif cmd == 5:                        # zera pico/vale de tonelada (novo lote/turno)
        sim.tonelada_min = None
        sim.tonelada_max = None
    elif cmd == 6:                        # RESET GERAL — limpa os 2 alarmes, mantém máquina parada
        sim.aviso = False
        sim.parada = False
    elif 701 <= cmd <= 700 + NUM_MOTORES:  # degradar motor N
        sim.falha_alvo[cmd - 701] = 1.0
    elif cmd == 800:                      # limpar falhas
        sim.falha_alvo = [0.0] * NUM_MOTORES
    elif 901 <= cmd <= 900 + NUM_ZONAS:   # superaquecer zona N
        sim.zona_spike[cmd - 901] = SPIKE_DEMO_MAQ_S
    elif 20000 <= cmd < 30000:            # rotação (% da nominal)
        sim.rpm_pct = max(20.0, min(150.0, (cmd - 20000) / 10.0))
    elif 30000 <= cmd < 40000:            # ajuste de setpoint (°C)
        sim.offset_c = max(-30.0, min(30.0, (cmd - 30000) / 10.0 - 50.0))
    elif 40000 <= cmd < 50000:            # alimentação do dosador (% do que a rosca consome)
        sim.alim_pct = max(20.0, min(100.0, (cmd - 40000) / 10.0))
    elif 50000 <= cmd < 60000:            # ajuste extra da ferramenta, zonas 11..18 (°C)
        sim.offset_fer_c = max(-30.0, min(30.0, (cmd - 50000) / 10.0 - 50.0))
    set_word(100, 0)


def _aproxima(pv, alvo, k, dt):
    return pv + (alvo - pv) * min(k * dt, 1.0)


def _passo(dt_real, dt):
    sps = zonas_sp()
    # ---- térmica das 18 zonas ----
    for i in range(NUM_ZONAS):
        if sim.zona_spike[i] > 0:
            sim.zona_spike[i] = max(0.0, sim.zona_spike[i] - dt)

        if sim.ligado:
            extra = (CALOR_VISC if sim.produzindo else 0.0) + (AVISO_ZONA_DELTA + 4 if sim.zona_spike[i] > 0 else 0.0)
            sim.zonas[i] = _aproxima(sim.zonas[i], sps[i] + extra, K_AQUEC, dt)
        else:
            sim.zonas[i] = _aproxima(sim.zonas[i], T_AMB, K_RESFRIA, dt)

    # ---- dispara UM pico térmico por vez, numa zona sorteada, em intervalo real ----
    if sim.ligado:
        sim.prox_spike_em -= dt_real
        if sim.prox_spike_em <= 0:
            zona = random.randrange(NUM_ZONAS)
            sim.zona_spike[zona] = SPIKE_DURACAO_MAQ_S
            sim.prox_spike_em = random.uniform(SPIKE_INTERVALO_MIN_S, SPIKE_INTERVALO_MAX_S)

    # ---- alarme de AVISO: liga sozinho quando alguma zona escapa do SP; só desliga
    # depois de um piso de duração (evita ligar/desligar em rajada perto do limiar) ----
    escapando = any(pv - sp > AVISO_ZONA_DELTA for pv, sp in zip(sim.zonas, sps))
    if escapando and not sim.aviso:
        sim.aviso = True
        sim.aviso_ate = sim.tempo + AVISO_DURACAO_MIN_MAQ_S
    if sim.aviso and not escapando and sim.tempo >= sim.aviso_ate:
        sim.aviso = False

    # ---- decide produção (auto-entra quando o canhão chega no perfil) ----
    if sim.ligado and not sim.parada and _todas_zonas_prontas():
        sim.produzindo = True
    if not sim.ligado or sim.parada:
        sim.produzindo = False

    # ---- acionamento dos motores (física compartilhada com o twin) ----
    alvo_rpm = ROSCA_RPM_SP * sim.rpm_pct / 100.0 if sim.produzindo else 0.0
    for i in range(NUM_MOTORES):
        if sim.produzindo and not sim.parada:
            # inversor com rampa (mesma do modelo do twin): a temperatura acompanha a rotação
            passo_max = P.rampa_rpm_por_s * dt_real
            sim.motor_rpm[i] += max(-passo_max, min(passo_max, alvo_rpm - sim.motor_rpm[i]))
        else:
            sim.motor_rpm[i] = _aproxima(sim.motor_rpm[i], alvo_rpm, 0.4, dt)   # desligada/parada: freia rápido
        # degradação gradual do motor (segue o alvo de falha na taxa configurada)
        d = FALHA_TAXA_S * dt_real
        sim.falha[i] += max(-d, min(d, sim.falha_alvo[i] - sim.falha[i]))
        base = fb.corrente(sim.motor_rpm[i], P)
        sim.corrente[i] = base * (1.0 + (FALHA_FATOR_MAX - 1.0) * sim.falha[i]) if base > 0 else 0.0

    # ---- dosador: segue a fração de rotação das roscas (com a mesma inércia) ----
    alim = sim.alim_pct / 100.0
    sim.dosador_rpm = _aproxima(sim.dosador_rpm, DOSADOR_RPM_NOM * fb.frac_rpm(sim.motor_rpm, P) * alim, 0.4, dt)

    # ---- pressão/força de cabeça: proporcionais à vazão e reduzidas pela temperatura
    # (viscosidade). Ondulação contínua (pulsação real de rosca/matriz) pra não travar num
    # número fixo em regime ----
    frac = fb.frac_rpm(sim.motor_rpm, P) * alim   # alimentação baixa: a rosca gira mas não enche
    ondulacao = 0.0
    if frac > 0.05:
        ondulacao = math.sin(sim.tempo * 0.35) * 0.03 + math.sin(sim.tempo * 1.1 + 1.7) * 0.012
    dt_rel = (sum(sim.zonas) / NUM_ZONAS - sum(ZONAS_SP_BASE) / NUM_ZONAS - CALOR_VISC) if sim.produzindo else 0.0
    alvo_pressao = fb.pressao(frac, dt_rel, P) * (1 + ondulacao)
    alvo_forca = fb.forca_kn(frac, dt_rel, P) * (1 + ondulacao)
    sim.pressao = _aproxima(sim.pressao, alvo_pressao, 0.6, dt)
    sim.forca = _aproxima(sim.forca, alvo_forca, 0.6, dt)

    # ---- alarme de PARADA: pressão crítica trava a máquina até reset manual ----
    # o CLP só trava se a pressão ficar acima do limite por `atraso_parada_s` (filtro do presostato)
    sim.t_pressao_alta = sim.t_pressao_alta + dt_real if sim.pressao > PARADA_PRESSAO else 0.0
    if sim.t_pressao_alta >= P.atraso_parada_s:
        sim.parada = True
        sim.ligado = False
        sim.produzindo = False

    # ---- tonelada (força convertida) com pico/vale desde o último reset ----
    sim.tonelada_atual = sim.forca / fb.KN_POR_TON
    if sim.produzindo:
        sim.tonelada_min = sim.tonelada_atual if sim.tonelada_min is None else min(sim.tonelada_min, sim.tonelada_atual)
        sim.tonelada_max = sim.tonelada_atual if sim.tonelada_max is None else max(sim.tonelada_max, sim.tonelada_atual)

    # ---- vazão estimada e potência elétrica ----
    sim.vazao = fb.vazao_kg_h(sim.motor_rpm, P) * alim
    sim.kw = fb.potencia_motores_kw(sim.corrente, P) + fb.potencia_aquecimento_kw(sim.zonas, sim.ligado, P)

    # ---- relógio só corre com a máquina ligada ----
    if sim.ligado:
        sim.tempo += dt

    # ---- etapa (linha do tempo / badge) ----
    if sim.parada:
        sim.etapa = ETAPA_ALARME
    elif sim.produzindo:
        sim.etapa = ETAPA_PRODUZ
    elif sim.ligado:
        sim.etapa = ETAPA_PRONTO if _todas_zonas_prontas() else ETAPA_AQUEC
    else:
        sim.etapa = ETAPA_PARADO


def _publicar():
    set_word(0, sim.etapa)                     # 0 parado 1 aquec 2 pronto 3 produz 4 alarme
    set_word(1, 1 if sim.aviso else 0)
    set_word(2, 1 if sim.parada else 0)
    set_word(3, NUM_MOTORES)
    set_word(4, NUM_ZONAS)
    # status_maquina: contrato padrão do MES (0 parada · 49 em produção) — não usamos o
    # bloco de ordem do PCP (D80+) nesta máquina, só o suficiente p/ o cabeçalho padrão.
    set_word(5, 49 if sim.produzindo else 0)
    set_word(6, sim.rpm_pct * 10)              # x10 -> % da rotação nominal (ajuste aplicado)
    set_word(7, (sim.offset_c + 50.0) * 10)    # x10, viés 50 -> °C de ajuste de setpoint = valor/10 − 50
    set_word(8, sim.alim_pct * 10)             # x10 -> % de alimentação do dosador (ajuste aplicado)
    set_word(9, (sim.offset_fer_c + 50.0) * 10)  # x10, viés 50 -> °C de ajuste extra da ferramenta

    set_word(10, sim.pressao * 10)             # x10 -> bar
    set_word(12, sim.forca * 10)               # x10 -> kN
    set_word(14, sim.tonelada_atual * 100)      # x100 -> t
    set_word(15, (sim.tonelada_min or 0.0) * 100)
    set_word(16, (sim.tonelada_max or 0.0) * 100)
    set_word(17, sim.vazao * 10)               # x10 -> kg/h (estimada)
    set_word(18, sim.kw * 10)                  # x10 -> kW

    for i in range(4):
        set_word(20 + i, (sim.corrente[i] * 10) if i < NUM_MOTORES else 0)   # x10 -> A
        set_word(24 + i, (sim.motor_rpm[i] * 10) if i < NUM_MOTORES else 0)  # x10 -> RPM

    set_word(28, sim.dosador_rpm * 10)                                   # x10 -> RPM do dosador
    set_word(29, (DOSADOR_I0 + DOSADOR_K_I * sim.dosador_rpm) * 10 if sim.dosador_rpm > 0.3 else 0)  # x10 -> A

    sps = zonas_sp()
    for i in range(NUM_ZONAS):
        set_word(30 + i, sim.zonas[i] * 10)    # x10 -> °C (PV)
        set_word(50 + i, sps[i] * 10)          # x10 -> °C (SP efetivo)

    set_word(70, sim.tempo)                    # s


async def updater():
    while True:
        _tratar_comando()
        _passo(DT, DT * SPEED)
        _publicar()
        await asyncio.sleep(DT)


async def main():
    _publicar()
    print(f"Mock CLP Extrusora Bausano — Modbus TCP em {HOST}:{PORT}")
    print(f"  {NUM_ZONAS} zonas {ZONAS_SP_BASE[0]:.0f}..{ZONAS_SP_BASE[-1]:.0f} °C · {NUM_MOTORES} motor(es) "
          f"{ROSCA_RPM_SP:.0f} RPM · {SPEED:.0f}x")
    print("  D(n) -> holding register n direto | words sem sinal, escaladas")
    print("  Comando D100: 1=partida 2=parar 3=forcar_aviso 4=forcar_parada 5=zerar_tonelada 6=reset_geral")
    print("                701..704=degradar motor · 800=limpar falhas · 901..918=superaquecer zona")
    print("                20000+10·%rotacao · 30000+10·(°C+50) · 40000+10·%alimentacao · 50000+10·(°C+50) ferramenta")
    print("  Alarmes D1 (aviso) / D2 (parada) — cada troca vira uma linha em tb_log_registrador (dedupe-on-change).")
    asyncio.create_task(updater())
    try:
        await StartAsyncTcpServer(context=context, address=(HOST, PORT))
    except OSError as e:
        print(f"ERRO ao abrir a porta {PORT}: {e}\nTente outra: python mock_clp_bausano.py 5034")


if __name__ == "__main__":
    asyncio.run(main())
