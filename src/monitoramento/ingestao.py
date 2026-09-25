"""Coletor -> MES: grava a telemetria em tb_log_registrador (PostgreSQL/TimescaleDB).

Semântica preservada do coletor antigo — as consultas do MES dependem dela:
  * quando QUALQUER registrador de uma máquina muda, grava o snapshot COMPLETO (todos os
    registradores) no mesmo segundo. Sem isso, "há quantos minutos está neste status" quebra,
    pois a duração é medida pela última linha com status diferente.
  * snapshot idêntico ao último gravado não gera linha (dedupe) — os heartbeats do Coletor
    não viram lixo no banco.
  * timestamp = hora local ingênua, resolução de segundo (TIMESTAMP(0)).

Diferença deliberada: tag com leitura ruim (quality != good) fica de fora do snapshot em vez de
derrubar o lote inteiro. Máquina offline não grava nada.
"""
import asyncio
import json
from datetime import datetime

import websockets

from database import Bancos
from logger import logger

FLUSH_S = 0.25


def _numero(valor):
    """Só números vão para tb_log_registrador (nu_valor_bruto); texto (ex.: nome do turno) não."""
    if isinstance(valor, bool):
        return 1.0 if valor else 0.0
    if isinstance(valor, (int, float)):
        return round(float(valor), 4)
    return None


class Ingestor:
    def __init__(self, cliente):
        self.cliente = cliente
        self.mapa: dict[str, dict] = {}          # device -> {"id_ihm": int, "tags": {tag: id_registrador}}
        self.valores: dict[str, dict[str, tuple]] = {}
        self.estado: dict[str, str] = {}
        self._sujos: set[str] = set()
        self._ultimo: dict[str, dict[int, float]] = {}
        self.gravados = 0

    # ── estado espelhado do Coletor ───────────────────────────────────────────
    def definir_mapa(self, mapa: dict[str, dict]) -> None:
        self.mapa = mapa
        self._ultimo = {d: v for d, v in self._ultimo.items() if d in mapa}

    def aplicar_snapshot(self, msg: dict) -> None:
        self.valores = {}
        for v in msg.get("values", []):
            self.valores.setdefault(v["device"], {})[v["tag"]] = (v["value"], v["quality"])
        self.estado = {d: st["state"] for d, st in msg.get("devices", {}).items()}
        self._sujos = set(self.estado) | set(self.valores)

    def aplicar_evento(self, msg: dict) -> None:
        dev = msg["device"]
        if msg["type"] == "value":
            self.valores.setdefault(dev, {})[msg["tag"]] = (msg["value"], msg["quality"])
            self._sujos.add(dev)
        elif msg["type"] == "device":
            self.estado[dev] = msg["state"]
            if msg["state"] == "online":
                self._sujos.add(dev)

    # ── decisão de gravar ─────────────────────────────────────────────────────
    def lote(self, device: str) -> dict[int, float] | None:
        """{id_registrador: valor} a gravar agora, ou None se não há o que gravar."""
        if device not in self._sujos:
            return None
        m = self.mapa.get(device)
        if m is None:
            return None                           # mapa ainda não chegou: mantém sujo
        self._sujos.discard(device)
        if self.estado.get(device) != "online":
            return None
        linhas: dict[int, float] = {}
        for tag, id_reg in m["tags"].items():
            valor, qualidade = self.valores.get(device, {}).get(tag, (None, "bad"))
            if qualidade != "good":
                continue
            n = _numero(valor)
            if n is not None:
                linhas[id_reg] = n
        if not linhas or linhas == self._ultimo.get(device):
            return None
        return linhas

    def confirmar(self, device: str, linhas: dict[int, float]) -> None:
        self._ultimo[device] = linhas
        self.gravados += 1

    # ── loops ─────────────────────────────────────────────────────────────────
    async def rodar_ws(self) -> None:
        while True:
            try:
                async with websockets.connect(self.cliente.ws_url(), ping_interval=20, max_size=None) as ws:
                    logger.info("ingestão: conectada ao stream do Coletor")
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg["type"] == "snapshot":
                            self.aplicar_snapshot(msg)
                        else:
                            self.aplicar_evento(msg)
            except Exception as exc:
                logger.warning("ingestão: stream do Coletor caiu (%s); reconectando em 3s", exc)
            await asyncio.sleep(3)

    async def rodar_flush(self) -> None:
        bancos = Bancos()
        while True:
            await asyncio.sleep(FLUSH_S)
            for dev in list(self._sujos):
                linhas = self.lote(dev)
                if linhas is None:
                    continue
                try:
                    await asyncio.to_thread(self._gravar, bancos, self.mapa[dev]["id_ihm"], linhas)
                    self.confirmar(dev, linhas)
                except Exception as exc:
                    bancos.descartar_ts()
                    self._sujos.add(dev)          # tenta de novo no próximo ciclo, com o valor mais novo
                    logger.warning("ingestão: falha ao gravar %s (%s)", dev, exc)
                    await asyncio.sleep(2)
                    break

    @staticmethod
    def _gravar(bancos: Bancos, id_ihm: int, linhas: dict[int, float]) -> None:
        dt = datetime.now().replace(microsecond=0)
        conn = bancos.ts()
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO tb_log_registrador (id_ihm, id_registrador, nu_valor_bruto, dt_created_at) "
                "VALUES (%s, %s, %s, %s)",
                [(id_ihm, id_reg, valor, dt) for id_reg, valor in linhas.items()])
