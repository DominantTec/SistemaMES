"""Escrita no CLP pelo gêmeo digital — sempre via Coletor (REST), nunca direto no Modbus.

Duas famílias de comando, ambas gravadas no registrador `comando` (o único que o MES escreve):
  • OPERAÇÃO (rpm, ajuste_sp): "aplicar recomendação do twin" — exige `twin:gerenciar` e que o
    CLP publique o eco do ajuste (`rpm_pct_aplicado`), ou seja, que saiba tratar esses códigos.
  • DEMONSTRAÇÃO (falha de motor, superaquecer zona, forçar aviso/parada...): só em máquina
    VIRTUAL (CLP no mesmo host — mock) — numa máquina real, o endereço é de rede e a demo é recusada.

`TWIN_DEMO_COMANDOS=false` desliga a demonstração mesmo em máquina virtual.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from api.services.db import run_query

COLETOR_URL = os.environ.get("COLETOR_URL", "http://coletor:8100").rstrip("/")
HOSTS_VIRTUAIS = {"host.docker.internal", "127.0.0.1", "localhost", "::1"}

# ação -> (codigo(arg) -> valor do registrador, demo?, faixa do argumento)
ACOES = {
    "partida":          (lambda a: 1, False, None),
    "parar":            (lambda a: 2, False, None),
    "zerar_tonelada":   (lambda a: 5, False, None),
    "reset":            (lambda a: 6, False, None),
    "rpm":              (lambda a: 20000 + round(a * 10), False, (20.0, 150.0)),
    "ajuste_sp":        (lambda a: 30000 + round((a + 50.0) * 10), False, (-30.0, 30.0)),
    "alimentacao":      (lambda a: 40000 + round(a * 10), False, (20.0, 100.0)),
    "ajuste_ferramenta": (lambda a: 50000 + round((a + 50.0) * 10), False, (-30.0, 30.0)),
    "aviso":            (lambda a: 3, True, None),
    "parada":           (lambda a: 4, True, None),
    "falha_motor":      (lambda a: 700 + int(a), True, (1, 4)),
    "limpar_falhas":    (lambda a: 800, True, None),
    "superaquecer_zona": (lambda a: 900 + int(a), True, (1, 18)),
}


class ComandoInvalido(Exception):
    pass


def demo_permitida_para_ip(ip: str) -> bool:
    """Demonstração só em CLP virtual (no mesmo host) e se não desligada por TWIN_DEMO_COMANDOS."""
    if os.environ.get("TWIN_DEMO_COMANDOS", "").lower() in ("0", "false", "nao", "não"):
        return False
    return (ip or "").strip().lower() in HOSTS_VIRTUAIS


def demo_habilitada(machine_id: int) -> bool:
    df = run_query("SELECT tx_ip_address FROM dbo.tb_ihm WHERE id_ihm = :id", {"id": machine_id})
    return (not df.empty) and demo_permitida_para_ip(str(df.iloc[0]["tx_ip_address"]))


def _escrever(machine_id: int, valor: int) -> None:
    chave = os.environ.get("COLETOR_ADMIN_KEY", "")
    req = urllib.request.Request(
        f"{COLETOR_URL}/v1/devices/ihm-{machine_id}/tags/comando/write",
        data=json.dumps({"value": int(valor)}).encode(), method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": chave},
    )
    try:
        urllib.request.urlopen(req, timeout=8).read()
    except urllib.error.HTTPError as e:
        raise ComandoInvalido(f"o coletor recusou o comando ({e.code})")
    except OSError as e:
        raise ComandoInvalido(f"coletor inalcançável ({e})")


def executar(machine_id: int, acao: str, arg: Optional[float] = None) -> Dict[str, Any]:
    if acao not in ACOES:
        raise ComandoInvalido(f"ação desconhecida: {acao}")
    codigo, demo, faixa = ACOES[acao]
    if demo and not demo_habilitada(machine_id):
        raise ComandoInvalido("ação de demonstração só é permitida em máquina virtual (mock)")
    if faixa is not None:
        if arg is None or not (faixa[0] <= arg <= faixa[1]):
            raise ComandoInvalido(f"'{acao}' exige argumento entre {faixa[0]} e {faixa[1]}")
    valor = codigo(arg if arg is not None else 0)
    _escrever(machine_id, valor)
    return {"ok": True, "acao": acao, "arg": arg, "registrador": valor}


def aplicar(machine_id: int, rpm_pct: float, offset_c: float, offset_ferramenta_c: float = 0.0,
            alimentacao_pct: float = 100.0) -> Dict[str, Any]:
    """Aplica o cenário: rotação, ajuste de setpoint, ajuste extra da ferramenta e alimentação do dosador
    (quatro escritas em sequência — o CLP zera `comando` ao tratar; a folga garante que uma não
    sobrescreva a anterior)."""
    regs = []
    for i, (acao, arg) in enumerate((("rpm", rpm_pct), ("ajuste_sp", offset_c),
                                     ("ajuste_ferramenta", offset_ferramenta_c), ("alimentacao", alimentacao_pct))):
        if i:
            time.sleep(0.9)
        regs.append(executar(machine_id, acao, arg)["registrador"])
    return {"ok": True, "aplicado": {"rpm_pct": rpm_pct, "offset_c": offset_c,
                                     "offset_ferramenta_c": offset_ferramenta_c, "alimentacao_pct": alimentacao_pct},
            "registradores": regs}
