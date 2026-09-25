"""Histórico de telemetria em PostgreSQL/TimescaleDB.

Assina o mesmo barramento de eventos do WebSocket e grava em lote. O banco é do
COLETOR (tabela `coletor_history`) — quem consome pergunta pela API (`/v1/history`),
não lê a tabela direto.

Resiliência: se o banco cair, os eventos ficam num buffer em memória (limitado; o mais
antigo é descartado e contado) e são gravados quando a conexão volta.

Usa `psycopg` SÍNCRONO numa thread: o driver assíncrono não roda no event loop padrão do
Windows, e o coletor precisa rodar igual em Windows e em Docker/Linux.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

import psycopg

from ..state import EventBus

log = logging.getLogger("coletor.history")

_AGGS = {
    "avg": "avg(value_num)",
    "min": "min(value_num)",
    "max": "max(value_num)",
    "sum": "sum(value_num)",
    "count": "count(value_num)",
    "first": "(array_agg(value_num ORDER BY ts) FILTER (WHERE value_num IS NOT NULL))[1]",
    "last": "(array_agg(value_num ORDER BY ts DESC) FILTER (WHERE value_num IS NOT NULL))[1]",
}
AGGREGATIONS = tuple(_AGGS)

_BUCKET_RE = re.compile(r"^(\d+)(s|m|h|d)$")
_UNIT_S = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_bucket(text: str) -> int:
    """'30s', '5m', '1h', '1d' -> segundos."""
    m = _BUCKET_RE.match(text.strip().lower())
    if not m or int(m.group(1)) == 0:
        raise ValueError("bucket inválido: use número + s|m|h|d (ex.: 30s, 5m, 1h)")
    return int(m.group(1)) * _UNIT_S[m.group(2)]


def _parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class HistorySink:
    def __init__(self, dsn: str, bus: EventBus, *, retention_days: int | None = None,
                 batch: int = 500, flush_s: float = 1.0, buffer_max: int = 100_000):
        self.dsn = dsn
        self.bus = bus
        self.retention_days = retention_days
        self.batch = batch
        self.flush_s = flush_s
        self.buffer_max = buffer_max
        self._buf: deque[tuple] = deque()
        self._inflight = 0                          # lote retirado da fila, ainda sendo gravado
        self._conn: psycopg.Connection | None = None
        self._lock = threading.Lock()               # a conexão é usada por 1 thread por vez
        self._tasks: list[asyncio.Task] = []
        self._sub = None
        self.connected = False
        self.written = 0
        self.dropped = 0
        self.last_error: str | None = None
        self.timescale = False

    # ── ciclo de vida ─────────────────────────────────────────────────────────
    async def start(self) -> None:
        self._sub = self.bus.subscribe(maxsize=20_000)
        self._tasks = [asyncio.create_task(self._collect(), name="history:collect"),
                       asyncio.create_task(self._flush_loop(), name="history:flush")]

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
        try:
            await asyncio.to_thread(self._flush_sync)   # última tentativa de esvaziar o buffer
        except Exception:
            pass
        await asyncio.to_thread(self._close)

    def status(self) -> dict[str, Any]:
        return {"connected": self.connected, "queued": len(self._buf) + self._inflight, "written": self.written,
                "dropped": self.dropped, "timescale": self.timescale, "last_error": self.last_error}

    # ── gravação ──────────────────────────────────────────────────────────────
    async def _collect(self) -> None:
        while True:
            ev = await self._sub.get()
            if ev["type"] != "value":
                continue
            valor = ev["value"] if ev["quality"] == "good" else None
            num, txt = None, None
            if isinstance(valor, bool):
                num = 1.0 if valor else 0.0
            elif isinstance(valor, (int, float)):
                num = float(valor)
            else:
                txt = valor
            if len(self._buf) >= self.buffer_max:
                self._buf.popleft()
                self.dropped += 1
            self._buf.append((_parse_ts(ev["ts"]), ev["device"], ev["tag"], num, txt,
                              ev["quality"], ev.get("error")))

    async def _flush_loop(self) -> None:
        backoff, espera = 1.0, self.flush_s
        while True:
            await asyncio.sleep(espera)
            if not self._buf:
                espera = self.flush_s
                continue
            try:
                await asyncio.to_thread(self._flush_sync)
                backoff, espera = 1.0, self.flush_s
            except Exception as exc:                     # banco fora: mantém o buffer, tenta depois
                self.connected = False
                self.last_error = str(exc)
                espera, backoff = backoff, min(backoff * 2, 30.0)
                log.warning("histórico: falha ao gravar (%s); %d em buffer", exc, len(self._buf))

    def _connect(self) -> psycopg.Connection:
        if self._conn is not None and not self._conn.closed:
            return self._conn
        conn = psycopg.connect(self.dsn, autocommit=True, connect_timeout=5)
        self._ensure_schema(conn)
        self._conn = conn
        self.connected = True
        self.last_error = None
        log.info("histórico: conectado (timescaledb=%s)", self.timescale)
        return conn

    def _close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
            self.connected = False

    def _ensure_schema(self, conn: psycopg.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS coletor_history (
                ts         TIMESTAMPTZ      NOT NULL,
                device     TEXT             NOT NULL,
                tag        TEXT             NOT NULL,
                value_num  DOUBLE PRECISION,
                value_text TEXT,
                quality    TEXT             NOT NULL,
                error      TEXT
            )""")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_coletor_history_series "
                     "ON coletor_history (device, tag, ts DESC)")
        try:
            conn.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
            conn.execute("SELECT create_hypertable('coletor_history', 'ts', if_not_exists => TRUE)")
            self.timescale = True
            if self.retention_days:
                conn.execute("SELECT add_retention_policy('coletor_history', "
                             "make_interval(days => %s), if_not_exists => TRUE)", (self.retention_days,))
        except Exception as exc:                        # Postgres puro: funciona, só sem hypertable
            self.timescale = False
            log.warning("histórico: TimescaleDB indisponível, usando tabela comum (%s)", exc)

    def _flush_sync(self) -> None:
        with self._lock:
            while self._buf:
                lote = [self._buf.popleft() for _ in range(min(self.batch, len(self._buf)))]
                self._inflight = len(lote)
                try:
                    conn = self._connect()
                    with conn.cursor() as cur:
                        cur.executemany(
                            "INSERT INTO coletor_history (ts, device, tag, value_num, value_text, quality, error) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s)", lote)
                    self.written += len(lote)
                    self._inflight = 0
                except Exception:
                    self._inflight = 0
                    self._buf.extendleft(reversed(lote))     # devolve ao início, na ordem original
                    if self._conn is not None:
                        try:
                            self._conn.close()
                        except Exception:
                            pass
                        self._conn = None
                    raise

    # ── consulta ──────────────────────────────────────────────────────────────
    def query_sync(self, device: str, tag: str, start: datetime, end: datetime,
                   bucket_s: int | None, agg: str, limit: int) -> tuple[list[dict], bool]:
        """Devolve (pontos, truncado). Sem `bucket_s`: leituras cruas; com: agregado por janela."""
        with self._lock:
            conn = self._connect()
            with conn.cursor() as cur:
                if bucket_s is None:
                    cur.execute(
                        "SELECT ts, value_num, value_text, quality FROM coletor_history "
                        "WHERE device = %s AND tag = %s AND ts >= %s AND ts < %s "
                        "ORDER BY ts LIMIT %s", (device, tag, start, end, limit + 1))
                    rows = cur.fetchall()
                    pontos = [{"ts": _iso(ts), "value": num if txt is None else txt, "quality": q}
                              for ts, num, txt, q in rows[:limit]]
                    return pontos, len(rows) > limit
                cur.execute(
                    f"SELECT date_bin(make_interval(secs => %s), ts, TIMESTAMPTZ '2000-01-01') AS b, "
                    f"{_AGGS[agg]} FROM coletor_history "
                    "WHERE device = %s AND tag = %s AND ts >= %s AND ts < %s "
                    "GROUP BY b ORDER BY b LIMIT %s", (bucket_s, device, tag, start, end, limit + 1))
                rows = cur.fetchall()
                pontos = [{"ts": _iso(b), "value": v} for b, v in rows[:limit] if v is not None]
                return pontos, len(rows) > limit
