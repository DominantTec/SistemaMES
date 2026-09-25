"""Publicação MQTT — o canal de nuvem do coletor.

Assina o barramento de eventos (os mesmos do WebSocket/histórico) e publica:

  {prefix}/{site}/{device}/{tag}            valor (JSON = TagValue), QoS 1, RETIDO
  {prefix}/{site}/{device}/_status          estado do dispositivo (JSON), QoS 1, RETIDO
  {prefix}/{site}/_coletor/status           "online"/"offline" (LWT), QoS 1, RETIDO
  {prefix}/{site}/{device}/{tag}/set        (opcional) comando de escrita -> só tags access=rw
  {prefix}/{site}/{device}/{tag}/set/result resposta do comando

Ids/nomes são slugs que não começam com '_', então `_status` e `_coletor` nunca colidem
com um dispositivo ou tag.

Store-and-forward: com o broker fora do ar os eventos ficam num buffer em memória
(limitado — descarta o mais antigo e conta), e saem em ordem quando a conexão volta. A cada
(re)conexão o estado atual de todas as tags é republicado, então um assinante novo sempre
recebe o retido correto mesmo que o buffer tenha estourado. O buffer NÃO sobrevive a um
restart do processo — para isso existe o histórico (`/v1/history`).

Usa paho-mqtt com thread de rede própria (o aiomqtt não roda no event loop padrão do Windows).
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from typing import Any

import paho.mqtt.client as mqtt

from ..engine import Engine, WriteError
from ..state import EventBus, RuntimeState
from ..store import NotFound

log = logging.getLogger("coletor.mqtt")


class MqttSink:
    def __init__(self, *, host: str, port: int, prefix: str, site: str, bus: EventBus,
                 state: RuntimeState, engine: Engine, username: str | None = None,
                 password: str | None = None, tls: bool = False, client_id: str | None = None,
                 commands: bool = False, buffer_max: int = 50_000, qos: int = 1):
        self.host, self.port = host, port
        self.base = f"{prefix.strip('/')}/{site.strip('/')}"
        self.bus, self.state, self.engine = bus, state, engine
        self.commands = commands
        self.buffer_max = buffer_max
        self.qos = qos
        self._buf: deque[tuple[str, str, bool]] = deque()
        self._connected = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sub = None
        self._tasks: list[asyncio.Task] = []
        self.published = 0
        self.dropped = 0
        self.last_error: str | None = None

        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id or f"coletor-{site}", clean_session=False)
        if username:
            self.client.username_pw_set(username, password)
        if tls:
            self.client.tls_set()
        self.client.will_set(f"{self.base}/_coletor/status", "offline", qos=1, retain=True)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    # ── ciclo de vida ─────────────────────────────────────────────────────────
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._sub = self.bus.subscribe(maxsize=20_000)
        self._tasks = [asyncio.create_task(self._collect(), name="mqtt:collect"),
                       asyncio.create_task(self._drain(), name="mqtt:drain")]
        self.client.connect_async(self.host, self.port, keepalive=30)
        self.client.loop_start()

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        if self._sub:
            self._sub.close()
        if self._connected.is_set():
            info = self.client.publish(f"{self.base}/_coletor/status", "offline", qos=1, retain=True)
            try:
                info.wait_for_publish(2)
            except Exception:
                pass
        self.client.disconnect()
        self.client.loop_stop()

    def status(self) -> dict[str, Any]:
        return {"connected": self._connected.is_set(), "queued": len(self._buf),
                "published": self.published, "dropped": self.dropped,
                "commands": self.commands, "last_error": self.last_error}

    # ── callbacks (thread de rede do paho) ────────────────────────────────────
    def _on_connect(self, client, _userdata, _flags, reason_code, _props) -> None:
        if reason_code.is_failure:
            self.last_error = f"broker recusou a conexão: {reason_code}"
            log.warning("mqtt: %s", self.last_error)
            return
        self.last_error = None
        client.publish(f"{self.base}/_coletor/status", "online", qos=1, retain=True)
        if self.commands:
            client.subscribe(f"{self.base}/+/+/set", qos=1)
        self._connected.set()
        log.info("mqtt: conectado a %s:%s (base '%s')", self.host, self.port, self.base)
        if self._loop:
            self._loop.call_soon_threadsafe(self._enqueue_snapshot)

    def _on_disconnect(self, _client, _userdata, _flags, reason_code, _props) -> None:
        self._connected.clear()
        if reason_code.is_failure:
            self.last_error = f"desconectado: {reason_code}"
            log.warning("mqtt: %s", self.last_error)

    def _on_message(self, _client, _userdata, msg) -> None:
        partes = msg.topic.removeprefix(self.base + "/").split("/")
        if not self.commands or len(partes) != 3 or partes[2] != "set" or self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(
            self._handle_set(partes[0], partes[1], msg.payload), self._loop)

    # ── comando de escrita ────────────────────────────────────────────────────
    async def _handle_set(self, device: str, tag: str, payload: bytes) -> None:
        resposta: dict[str, Any]
        try:
            try:
                valor = json.loads(payload)
            except ValueError:
                valor = payload.decode("utf-8", "replace")
            if isinstance(valor, dict) and "value" in valor:
                valor = valor["value"]
            escrito = await self.engine.write(device, tag, valor)
            resposta = {"ok": True, "value": escrito}
        except (NotFound, ValueError, WriteError) as exc:
            resposta = {"ok": False, "error": str(exc)}
        except Exception as exc:                        # nunca derruba o sink por um comando ruim
            log.exception("mqtt: erro inesperado no comando %s/%s", device, tag)
            resposta = {"ok": False, "error": f"erro interno: {exc}"}
        self._enqueue(f"{self.base}/{device}/{tag}/set/result", json.dumps(resposta), False)

    # ── fila ──────────────────────────────────────────────────────────────────
    def _enqueue(self, topic: str, payload: str, retain: bool) -> None:
        if len(self._buf) >= self.buffer_max:
            self._buf.popleft()
            self.dropped += 1
        self._buf.append((topic, payload, retain))

    def _enqueue_snapshot(self) -> None:
        for dev_id, st in self.state.statuses().items():
            self._enqueue(f"{self.base}/{dev_id}/_status",
                          json.dumps({"device": dev_id, **st.model_dump(mode="json")}), True)
        for v in self.state.values():
            self._enqueue(f"{self.base}/{v.device}/{v.tag}", v.model_dump_json(), True)

    async def _collect(self) -> None:
        while True:
            ev = await self._sub.get()
            if ev["type"] == "value":
                self._enqueue(f"{self.base}/{ev['device']}/{ev['tag']}",
                              json.dumps({k: v for k, v in ev.items() if k != "type"}), True)
            else:
                self._enqueue(f"{self.base}/{ev['device']}/_status",
                              json.dumps({k: v for k, v in ev.items() if k != "type"}), True)

    async def _drain(self) -> None:
        while True:
            if not self._connected.is_set() or not self._buf:
                await asyncio.sleep(0.1)
                continue
            for _ in range(min(200, len(self._buf))):
                topic, payload, retain = self._buf.popleft()
                info = self.client.publish(topic, payload, qos=self.qos, retain=retain)
                if info.rc != mqtt.MQTT_ERR_SUCCESS:      # caiu no meio: devolve e espera reconectar
                    self._buf.appendleft((topic, payload, retain))
                    break
                self.published += 1
            await asyncio.sleep(0.01)
