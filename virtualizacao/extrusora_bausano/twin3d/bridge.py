"""
Bridge do Twin 3D — Extrusora Bausano:  Modbus TCP <-> HTTP (telemetria + comandos)

Ponte FINA: não tem física nenhuma. A simulação inteira mora no mock Modbus
(../clp/mock_clp_bausano.py), que é a ÚNICA fonte de verdade — o coletor do MES lê o
mesmo servidor Modbus, então o 3D e o painel do MES nunca divergem.

  navegador (three.js) ──HTTP──► bridge.py ──Modbus──► mock_clp_bausano.py ◄──Modbus── coletor MES
     twin3d.html         telemetria/comando   poller 20Hz      :5033                    (docker)

Contrato HTTP (mesmo do forno/extrusora ACM — o front não muda de forma):
  GET  /                 -> página 3D
  GET  /telemetria       -> JSON do estado atual
  POST /comando/<acao>   -> escreve D100 no CLP; acao em COMANDOS

Uso:
  1) python ../clp/mock_clp_bausano.py    (CLP virtual em :5033)
  2) python bridge.py                      (ponte em http://127.0.0.1:8013)
"""
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pymodbus.client import ModbusTcpClient

CLP_HOST = os.environ.get("CLP_HOST", "127.0.0.1")
CLP_PORT = int(os.environ.get("CLP_PORT", "5033"))
SERVE_HOST = os.environ.get("SERVE_HOST", "127.0.0.1")
# 8013 = Bausano. MES=8000, forno=8010, tração=8011, extrusora ACM=8012 — todos rodam juntos.
SERVE_PORT = int(os.environ.get("SERVE_PORT", "8013"))

# nome -> (endereço D, divisor de escala). Bloco lido de uma vez: 0..70.
TELE = {
    "etapa":          (0,  1),   # 0 parado 1 aquec 2 pronto 3 produz 4 alarme
    "aviso":          (1,  1),
    "parada":         (2,  1),
    "num_motores":    (3,  1),
    "num_zonas":      (4,  1),
    "status_maquina": (5,  1),   # 0 parada · 49 em produção
    "pressao_bar":    (10, 10),
    "forca_kn":       (12, 10),
    "tonelada_atual": (14, 100),
    "tonelada_min":   (15, 100),
    "tonelada_max":   (16, 100),
    "tempo_s":        (70, 1),
}
BOOLS = ("aviso", "parada")

CORRENTE_BASE, N_MOTORES_MAX = 20, 4
ZONA_PV_BASE, ZONA_SP_BASE, N_ZONAS_MAX = 30, 50, 18
BLOCO_COUNT = 71   # endereços 0..70

COMANDOS = {"partida": 1, "parar": 2, "forcar_aviso": 3, "forcar_parada": 4,
            "zerar_tonelada": 5, "reset_geral": 6}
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
                r = _client.read_holding_registers(address=0, count=BLOCO_COUNT)
                if r.isError():
                    raise IOError("leitura Modbus falhou")
                regs = r.registers

                data = {}
                for nome, (addr, div) in TELE.items():
                    data[nome] = round(regs[addr] / div, 4) if div != 1 else regs[addr]
                for b in BOOLS:
                    data[b] = bool(data[b])

                num_motores = data["num_motores"] or 4
                data["motores"] = [
                    round(regs[CORRENTE_BASE + i] / 10, 1) for i in range(min(num_motores, N_MOTORES_MAX))
                ]

                num_zonas = data["num_zonas"] or N_ZONAS_MAX
                data["zonas"] = [
                    {"pv": round(regs[ZONA_PV_BASE + i] / 10, 1), "sp": round(regs[ZONA_SP_BASE + i] / 10, 1)}
                    for i in range(min(num_zonas, N_ZONAS_MAX))
                ]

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
        self.send_header("Cache-Control", "no-store")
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
    print(f"Extrusora Bausano — twin 3D  ->  http://{SERVE_HOST}:{SERVE_PORT}")
    print(f"  lendo o CLP em {CLP_HOST}:{CLP_PORT} (rode o mock_clp_bausano.py antes)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrando bridge.")
