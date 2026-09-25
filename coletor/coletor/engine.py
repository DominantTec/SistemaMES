"""Motor de coleta: uma task assíncrona por dispositivo.

Garantias que o coletor antigo não dava:
  * dispositivo offline NÃO afeta os outros (cada um tem seu loop e seu backoff);
  * uma tag que falha vira `quality=bad` só ela — nunca derruba o lote nem o processo;
  * queda de conexão é detectada em qualquer SO (exceção/timeout do protocolo, não
    texto de erro do Windows);
  * dispositivos e tags mudam em runtime (`Engine.reload`) sem reiniciar nada.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time

from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException
from pymodbus.pdu import ExceptionResponse

from . import codec
from .blocks import Block, plan_blocks, split_block
from .models import (Access, DeviceConfig, DeviceState, Quality, RegisterKind, TagConfig)
from .state import RuntimeState, utcnow
from .store import ConfigStore, NotFound

log = logging.getLogger("coletor.engine")

_BACKOFF_MAX = 30.0


class DeviceOffline(Exception):
    """Falha de comunicação: sem conexão, sem resposta, timeout."""


class Rejected(Exception):
    """O dispositivo respondeu, mas recusou a requisição (ex.: endereço inexistente)."""

    def __init__(self, code: int):
        super().__init__(f"exceção Modbus {code}")
        self.code = code


class WriteError(Exception):
    pass


class _Group:
    """Tags que compartilham o mesmo intervalo de leitura."""

    def __init__(self, interval: float, blocks: list[Block]):
        self.interval = interval
        self.blocks = blocks
        self.next_due = 0.0


class DeviceRunner:
    def __init__(self, device: DeviceConfig, tags: list[TagConfig], state: RuntimeState):
        self.dev = device
        self.state = state
        self.tags = {t.name: t for t in tags}
        ativas = [t for t in tags if t.enabled]
        por_intervalo: dict[int, list[TagConfig]] = {}
        for t in ativas:
            por_intervalo.setdefault(t.poll_interval_ms or device.poll_interval_ms, []).append(t)
        self._groups = [
            _Group(ms / 1000, plan_blocks(ts, device.max_gap, device.max_block))
            for ms, ts in sorted(por_intervalo.items())
        ]
        self._active = ativas
        self._client: AsyncModbusTcpClient | None = None
        self._lock = asyncio.Lock()          # uma requisição por vez no mesmo socket
        self._wake = asyncio.Event()
        self._failures = 0
        self._latency: float | None = None

    # ── ciclo de vida ─────────────────────────────────────────────────────────
    async def run(self) -> None:
        dev = self.dev
        self.state.seed_device(dev.id, self._active, "aguardando primeira leitura")
        if not self._active:
            self.state.set_status(dev.id, DeviceState.idle)
            await asyncio.Event().wait()           # nada a fazer; só espera o cancel
        self.state.set_status(dev.id, DeviceState.connecting)
        backoff = 1.0
        while True:
            try:
                await self._connect()
                backoff = 1.0
                await self._poll_forever()
            except asyncio.CancelledError:
                await self._close()
                raise
            except Exception as exc:               # DeviceOffline ou bug inesperado: nunca morre
                if not isinstance(exc, DeviceOffline):
                    log.exception("[%s] erro inesperado no loop de coleta", dev.id)
                self._go_offline(str(exc) or exc.__class__.__name__)
            await self._close()
            await asyncio.sleep(backoff * random.uniform(0.8, 1.2))
            backoff = min(backoff * 2, _BACKOFF_MAX)

    async def _connect(self) -> None:
        dev = self.dev
        client = AsyncModbusTcpClient(
            dev.host, port=dev.port, timeout=dev.timeout_s, retries=dev.retries,
            reconnect_delay=0,                     # a reconexão é nossa (com backoff e status)
        )
        try:
            ok = await asyncio.wait_for(client.connect(), dev.timeout_s + 1)
        except (ModbusException, OSError, asyncio.TimeoutError) as exc:
            client.close()
            raise DeviceOffline(f"não conectou a {dev.host}:{dev.port} ({exc})") from exc
        if not ok:
            client.close()
            raise DeviceOffline(f"não conectou a {dev.host}:{dev.port}")
        self._client = client
        st = self.state.status(dev.id)
        self.state.set_status(dev.id, reconnects=st.reconnects + (1 if st.polls_ok else 0))
        log.info("[%s] conectado a %s:%s", dev.id, dev.host, dev.port)

    async def _close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    def _go_offline(self, motivo: str) -> None:
        self._failures += 1
        st = self.state.status(self.dev.id)
        self.state.set_status(
            self.dev.id, DeviceState.offline, last_error=motivo,
            consecutive_failures=self._failures, polls_error=st.polls_error + 1)
        for tag in self._active:
            self.state.update(self.dev.id, tag, None, Quality.bad, motivo)
        log.warning("[%s] offline: %s", self.dev.id, motivo)

    def _alive(self, latency_ms: float) -> None:
        """Chegou QUALQUER resposta do dispositivo (mesmo uma recusa) => está no ar."""
        self._failures = 0
        self._latency = latency_ms if self._latency is None else self._latency * 0.8 + latency_ms * 0.2
        st = self.state.status(self.dev.id)
        self.state.set_status(
            self.dev.id, DeviceState.online, last_ok=utcnow(), last_error=None,
            consecutive_failures=0, polls_ok=st.polls_ok + 1, latency_ms=round(self._latency, 1))

    # ── leitura ───────────────────────────────────────────────────────────────
    async def _poll_forever(self) -> None:
        inicio = time.monotonic()
        for g in self._groups:
            g.next_due = inicio
        while True:
            agora = time.monotonic()
            for g in self._groups:
                if g.next_due <= agora:
                    await self._poll_group(g)
                    g.next_due = max(g.next_due + g.interval, time.monotonic())
            espera = min(g.next_due for g in self._groups) - time.monotonic()
            if espera > 0:
                try:
                    await asyncio.wait_for(self._wake.wait(), espera)
                except asyncio.TimeoutError:
                    pass
            self._wake.clear()

    async def _poll_group(self, group: _Group) -> None:
        pendentes = list(group.blocks)
        while pendentes:
            block = pendentes.pop(0)
            t0 = time.monotonic()
            try:
                raw = await self._read_block(block)
            except Rejected as rej:
                self._alive((time.monotonic() - t0) * 1000)
                if len(block.tags) > 1:
                    # O vão entre tags pode cair em endereço não mapeado: desfaz a fusão
                    # e relê tag a tag (permanente — não repete o erro a cada ciclo).
                    log.info("[%s] bloco %s@%s rejeitado (%s); lendo tag a tag",
                             self.dev.id, block.kind.value, block.start, rej)
                    partes = split_block(block)
                    i = group.blocks.index(block)
                    group.blocks[i:i + 1] = partes
                    pendentes = partes + pendentes
                else:
                    for tag in block.tags:
                        self.state.update(self.dev.id, tag, None, Quality.bad, str(rej))
                continue
            self._alive((time.monotonic() - t0) * 1000)
            for tag in block.tags:
                off = tag.address - block.start
                try:
                    valor = codec.decode(tag, raw[off:off + tag.words])
                except Exception as exc:
                    self.state.update(self.dev.id, tag, None, Quality.bad, f"decode: {exc}")
                else:
                    self.state.update(self.dev.id, tag, valor, Quality.good)

    async def _request(self, call):
        """Uma requisição com trava de socket e teto de tempo (rede pendurada não trava o loop)."""
        teto = self.dev.timeout_s * (self.dev.retries + 1) + 2
        client = self._client
        if client is None:
            raise DeviceOffline("sem conexão")
        try:
            async with self._lock:
                rr = await asyncio.wait_for(call(client), teto)
        except (ModbusException, OSError, asyncio.TimeoutError) as exc:
            raise DeviceOffline(str(exc) or exc.__class__.__name__) from exc
        if rr.isError():
            if isinstance(rr, ExceptionResponse):
                raise Rejected(rr.exception_code)
            raise DeviceOffline(str(rr))
        return rr

    async def _read_block(self, b: Block) -> list:
        unit = self.dev.unit_id
        if b.kind == RegisterKind.holding:
            rr = await self._request(lambda c: c.read_holding_registers(b.start, count=b.count, slave=unit))
            return rr.registers
        if b.kind == RegisterKind.input:
            rr = await self._request(lambda c: c.read_input_registers(b.start, count=b.count, slave=unit))
            return rr.registers
        if b.kind == RegisterKind.coil:
            rr = await self._request(lambda c: c.read_coils(b.start, count=b.count, slave=unit))
        else:
            rr = await self._request(lambda c: c.read_discrete_inputs(b.start, count=b.count, slave=unit))
        return rr.bits[:b.count]

    # ── escrita ───────────────────────────────────────────────────────────────
    async def write(self, tag_name: str, value):
        tag = self.tags.get(tag_name)
        if tag is None:
            raise NotFound(f"tag '{tag_name}' não existe no dispositivo '{self.dev.id}'")
        if tag.access != Access.rw:
            raise WriteError(f"tag '{tag_name}' é somente leitura")
        if self._client is None:
            raise WriteError("dispositivo offline")
        try:
            raw = codec.encode(tag, value)
        except codec.CodecError as exc:
            raise ValueError(str(exc)) from exc
        unit = self.dev.unit_id
        try:
            if tag.kind == RegisterKind.coil:
                await self._request(lambda c: c.write_coil(tag.address, raw, slave=unit))
            else:
                await self._request(lambda c: c.write_registers(tag.address, raw, slave=unit))
        except Rejected as rej:
            raise WriteError(f"o dispositivo recusou a escrita ({rej})") from rej
        except DeviceOffline as exc:
            raise WriteError(f"falha de comunicação: {exc}") from exc
        # Reflete o valor escrito o quanto antes, em vez de esperar o próximo ciclo.
        for g in self._groups:
            if any(tag in b.tags for b in g.blocks):
                g.next_due = 0.0
        self._wake.set()
        return value


class Engine:
    def __init__(self, store: ConfigStore, state: RuntimeState):
        self.store = store
        self.state = state
        self._runners: dict[str, tuple[DeviceRunner, asyncio.Task]] = {}

    async def start(self) -> None:
        for dev in self.store.list_devices():
            self._spawn(dev)

    async def stop(self) -> None:
        for dev_id in list(self._runners):
            await self._stop_runner(dev_id)

    async def reload(self, device_id: str) -> None:
        """Reaplica a configuração de UM dispositivo (criado, editado, tags mudaram, apagado)."""
        await self._stop_runner(device_id)
        self.state.drop_device(device_id)
        try:
            dev = self.store.get_device(device_id)
        except NotFound:
            return
        self._spawn(dev)

    async def reload_many(self, device_ids: set[str]) -> None:
        for dev_id in sorted(device_ids):
            await self.reload(dev_id)

    async def write(self, device_id: str, tag: str, value):
        item = self._runners.get(device_id)
        if item is None:
            self.store.get_device(device_id)           # 404 se não existe
            raise WriteError("dispositivo desabilitado")
        return await item[0].write(tag, value)

    def _spawn(self, dev: DeviceConfig) -> None:
        if not dev.enabled:
            self.state.set_status(dev.id, DeviceState.disabled)
            return
        runner = DeviceRunner(dev, self.store.list_tags(dev.id), self.state)
        task = asyncio.create_task(runner.run(), name=f"coletor:{dev.id}")
        self._runners[dev.id] = (runner, task)

    async def _stop_runner(self, device_id: str) -> None:
        item = self._runners.pop(device_id, None)
        if item is None:
            return
        _, task = item
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
