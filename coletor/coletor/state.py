"""Estado em memória (valor atual de cada tag, status de cada dispositivo) e barramento de eventos.

O barramento é o ponto de saída único: o WebSocket assina aqui, e os sinks das
próximas fases (histórico no Timescale, MQTT) assinam aqui também — todos recebem
exatamente os mesmos eventos.

Política de emissão (report-by-exception + heartbeat), por tag:
  * primeira leitura, ou mudança de qualidade  -> sempre emite;
  * valor mudou além do `deadband`             -> emite;
  * passou `heartbeat_s` desde o último evento -> emite mesmo sem mudança.
O valor atual (`GET /v1/values`) é SEMPRE atualizado a cada leitura, emitindo ou não.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Callable

from .models import (DeviceState, DeviceStatus, Quality, TagConfig, TagValue)


def utcnow() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


class Subscription:
    """Fila com descarte do mais antigo: em tempo real, um consumidor lento perde amostras
    antigas em vez de travar o coletor ou acumular memória."""

    def __init__(self, bus: "EventBus", accept: Callable[[dict[str, Any]], bool], maxsize: int):
        self._bus = bus
        self._accept = accept
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        self.dropped = 0

    def _offer(self, event: dict[str, Any]) -> None:
        if not self._accept(event):
            return
        if self.queue.full():
            self.queue.get_nowait()
            self.dropped += 1
        self.queue.put_nowait(event)

    async def get(self) -> dict[str, Any]:
        return await self.queue.get()

    def close(self) -> None:
        self._bus._subs.discard(self)


class EventBus:
    def __init__(self) -> None:
        self._subs: set[Subscription] = set()

    def subscribe(self, devices: set[str] | None = None, tags: set[str] | None = None,
                  maxsize: int = 1000) -> Subscription:
        def accept(ev: dict[str, Any]) -> bool:
            if devices and ev["device"] not in devices:
                return False
            if tags and ev["type"] == "value" and ev["tag"] not in tags:
                return False
            return True

        sub = Subscription(self, accept, maxsize)
        self._subs.add(sub)
        return sub

    def publish(self, event: dict[str, Any]) -> None:
        for sub in list(self._subs):
            sub._offer(event)


class _Emitted:
    """O que foi o último evento emitido de uma tag (base do deadband e do heartbeat)."""
    __slots__ = ("value", "quality", "mono")

    def __init__(self, value: Any, quality: Quality, mono: float):
        self.value, self.quality, self.mono = value, quality, mono


class RuntimeState:
    def __init__(self) -> None:
        self.bus = EventBus()
        self._values: dict[str, dict[str, TagValue]] = {}
        self._emitted: dict[tuple[str, str], _Emitted] = {}
        self._status: dict[str, DeviceStatus] = {}

    # ── leitura ───────────────────────────────────────────────────────────────
    def values(self, device: str | None = None) -> list[TagValue]:
        if device is not None:
            return list(self._values.get(device, {}).values())
        return [v for per_dev in self._values.values() for v in per_dev.values()]

    def value(self, device: str, tag: str) -> TagValue | None:
        return self._values.get(device, {}).get(tag)

    def status(self, device: str) -> DeviceStatus:
        return self._status.get(device) or DeviceStatus()

    def statuses(self) -> dict[str, DeviceStatus]:
        return dict(self._status)

    # ── escrita (chamada pelo engine) ─────────────────────────────────────────
    def seed_device(self, device: str, tags: list[TagConfig], motivo: str) -> None:
        """Cria o valor inicial (qualidade `bad`) para a tag já existir em GET /values."""
        now = utcnow()
        self._values[device] = {
            t.name: TagValue(device=device, tag=t.name, value=None, quality=Quality.bad,
                             ts=now, unit=t.unit, error=motivo)
            for t in tags
        }

    def drop_device(self, device: str) -> None:
        self._values.pop(device, None)
        self._status.pop(device, None)
        for key in [k for k in self._emitted if k[0] == device]:
            del self._emitted[key]

    def update(self, device: str, tag: TagConfig, value: Any, quality: Quality,
               error: str | None = None) -> None:
        now = utcnow()
        previo = self._values.get(device, {}).get(tag.name)
        if quality == Quality.good:
            novo = TagValue(device=device, tag=tag.name, value=value, quality=quality, ts=now,
                            last_good_ts=now, unit=tag.unit)
        else:
            novo = TagValue(device=device, tag=tag.name,
                            value=previo.value if previo else None, quality=quality, ts=now,
                            last_good_ts=previo.last_good_ts if previo else None,
                            unit=tag.unit, error=error)
        self._values.setdefault(device, {})[tag.name] = novo

        if self._deve_emitir(device, tag, novo):
            self._emitted[(device, tag.name)] = _Emitted(novo.value, novo.quality, time.monotonic())
            self.bus.publish({"type": "value", **novo.model_dump(mode="json")})

    def _deve_emitir(self, device: str, tag: TagConfig, novo: TagValue) -> bool:
        ultimo = self._emitted.get((device, tag.name))
        if ultimo is None or ultimo.quality != novo.quality:
            return True
        if tag.heartbeat_s and time.monotonic() - ultimo.mono >= tag.heartbeat_s:
            return True
        if novo.quality == Quality.bad:
            return False
        a, b = ultimo.value, novo.value
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) \
                and not isinstance(a, bool) and not isinstance(b, bool) and tag.deadband > 0:
            return abs(b - a) > tag.deadband
        return a != b

    def set_status(self, device: str, state: DeviceState | None = None, **changes: Any) -> None:
        st = self._status.setdefault(device, DeviceStatus())
        mudou_estado = False
        if state is not None and st.state != state:
            st.state, st.since, mudou_estado = state, utcnow(), True
        for campo, valor in changes.items():
            setattr(st, campo, valor)
        if mudou_estado:
            self.bus.publish({"type": "device", "device": device,
                              **st.model_dump(mode="json")})
