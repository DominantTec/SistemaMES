"""
Bridge do Twin 3D — Extrusora:  Modbus TCP <-> HTTP (telemetria + comandos)

Ponte FINA: não tem física nenhuma. A simulação inteira mora no mock Modbus
(../clp/mock_clp_extrusora.py), que é a ÚNICA fonte de verdade — o coletor do MES lê
o mesmo servidor Modbus, então o 3D e os dashboards nunca divergem.

  navegador (three.js) ──HTTP──► bridge.py ──Modbus──► mock_clp_extrusora.py ◄──Modbus── coletor MES
     twin3d.html         telemetria/comando   poller 20Hz      :5032                     (docker)

Contrato HTTP (mesmo do forno — o front não muda de forma):
  GET  /                 -> página 3D
  GET  /telemetria       -> JSON do estado atual
  POST /comando/<acao>   -> escreve D100 no CLP; acao em COMANDOS

Uso:
  1) python ../clp/mock_clp_extrusora.py    (CLP virtual em :5032)
  2) python bridge.py                        (ponte em http://127.0.0.1:8012)
"""
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pymodbus.client import ModbusTcpClient

CLP_HOST = os.environ.get("CLP_HOST", "127.0.0.1")
CLP_PORT = int(os.environ.get("CLP_PORT", "5032"))
SERVE_HOST = os.environ.get("SERVE_HOST", "127.0.0.1")
# 8012 = extrusora. MES=8000, forno=8010, tração=8011 — todos rodam juntos sem colidir.
SERVE_PORT = int(os.environ.get("SERVE_PORT", "8012"))

# nome -> (endereço D, divisor de escala). Bloco lido de uma vez: 0..70.
TELE = {
    "modo":          (0,  1),   # 0 parado 1 aquecendo 2 produzindo 3 limpeza
    "ligado":        (1,  1),
    "dosador":       (2,  1),
    "degasagem":     (3,  1),
    "limpeza":       (4,  1),
    "etapa":         (5,  1),
    "pronto":        (6,  1),
    "pressao_bar":   (10, 10),
    "torque_ton":    (12, 10),
    "corrente_a":    (14, 10),
    "rosca_rpm":     (16, 10),
    "dosador_rpm":   (18, 10),
    "dosador_a":     (20, 10),
    "ventilador_hz": (22, 10),   # ventiladores da esteira de resfriamento
    "vazao_kg_h":    (24, 1),
    "tidey_pv":      (50, 10),
    "tidey_sp":      (51, 10),
    "transic_pv":    (52, 10),
    "transic_sp":    (53, 10),
    # laminação / corte (ACM)
    "aluminio":      (60, 1),
    "compressao":    (61, 1),
    "vent_esteira":  (62, 1),
    "guilhotina":    (63, 1),
    "vel_linha":     (64, 10),   # m/min
    "metragem_atual":(65, 10),   # m — desde o último corte
    "corte_len":     (66, 10),   # m — comprimento de corte
    "cortes":        (67, 1),    # nº de peças cortadas/empilhadas
    "tempo":         (70, 1),
    # contrato padrão do MES + ordem vinda do PCP
    "status_maquina":(71, 1),    # 0 parada · 4 limpeza · 49 em produção
    "produzido_m":   (72, 1),    # m produzidos no turno
    "meta_atingida": (75, 1),
    "origem_pcp":    (76, 1),    # a ordem veio do PCP (e não do botão daqui)
    "meta_m":        (80, 1),    # alvo do turno, escrito pelo coletor
    "turno_ativo":   (82, 1),
    "turno_id":      (83, 1),
}
# nome do turno: 12 words ASCII (2 chars por word) escritas pelo coletor
NOME_BASE, NOME_WORDS = 84, 12
# zonas do canhão: 8 PV (D30..D37) + 8 SP (D40..D47), montadas em listas no poller
ZONA_PV_BASE, ZONA_SP_BASE, N_ZONAS = 30, 40, 8
BOOLS = ("ligado", "dosador", "degasagem", "limpeza", "pronto",
         "aluminio", "compressao", "vent_esteira", "guilhotina",
         "meta_atingida", "origem_pcp", "turno_ativo")

COMANDOS = {"partida": 1, "parar": 2, "dosador": 3, "degasagem": 4, "limpeza": 5, "zerar": 6}
CMD_ADDR = 100

_lock = threading.Lock()
_client = ModbusTcpClient(CLP_HOST, port=CLP_PORT, timeout=1)
STATE = {"conectado": False}


def _poller():
    while True:
        with _lock:
            try:
                if not _client.connected:
                    _client.connect()
                # bloco único 0..95 — uma leitura por ciclo (zonas, downstream, ordem do PCP)
                r = _client.read_holding_registers(address=0, count=NOME_BASE + NOME_WORDS)
                if r.isError():
                    raise IOError("leitura Modbus falhou")
                regs = r.registers

                data = {}
                for nome, (addr, div) in TELE.items():
                    data[nome] = round(regs[addr] / div, 4) if div != 1 else regs[addr]
                for b in BOOLS:
                    data[b] = bool(data[b])

                # zonas -> listas paralelas [{pv, sp}, ...]
                data["zonas"] = [
                    {"pv": round(regs[ZONA_PV_BASE + i] / 10, 1),
                     "sp": round(regs[ZONA_SP_BASE + i] / 10, 1)}
                    for i in range(N_ZONAS)
                ]

                # metragem total (derivada): não ocupa registrador (a word estouraria)
                data["metragem_total"] = round(data["cortes"] * data["corte_len"] + data["metragem_atual"], 1)

                # nome do turno: desempacota o ASCII escrito pelo coletor (2 chars/word)
                b = bytearray()
                for w in regs[NOME_BASE:NOME_BASE + NOME_WORDS]:
                    b += bytes((w >> 8, w & 0xFF))
                data["turno_nome"] = b.split(b"\x00")[0].decode("ascii", "replace")

                meta = data["meta_m"]
                data["progresso_pct"] = round(min(data["produzido_m"] / meta * 100, 100), 1) if meta else 0.0

                data["conectado"] = True
                STATE.clear(); STATE.update(data)
            except Exception as e:
                STATE.clear(); STATE.update({"conectado": False, "erro": str(e)[:80]})
        time.sleep(0.05)


def _enviar_comando(acao):
    v = COMANDOS.get(acao)
    if v is None:
        return False
    with _lock:
        try:
            if not _client.connected:
                _client.connect()
            _client.write_register(CMD_ADDR, v)
            return True
        except Exception:
            return False


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")   # edições no twin3d.html aparecem no F5
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            html = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "twin3d.html"),
                        encoding="utf-8").read()
            self._send(200, html, "text/html; charset=utf-8")
        elif path == "/telemetria":
            with _lock:
                data = dict(STATE)
            self._send(200, json.dumps(data))
        else:
            self._send(404, '{"erro":"nao encontrado"}')

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/comando/"):
            acao = path.split("/comando/", 1)[1]
            ok = _enviar_comando(acao)
            self._send(200 if ok else 400, json.dumps({"ok": ok, "acao": acao}))
        else:
            self._send(404, '{"erro":"nao encontrado"}')

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=_poller, daemon=True).start()
    srv = ThreadingHTTPServer((SERVE_HOST, SERVE_PORT), Handler)
    srv.daemon_threads = True
    print(f"Extrusora — twin 3D  ->  http://{SERVE_HOST}:{SERVE_PORT}")
    print(f"  lendo o CLP em {CLP_HOST}:{CLP_PORT} (rode o mock_clp_extrusora.py antes)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrando bridge.")
