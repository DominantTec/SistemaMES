"""Servidor Modbus TCP de mentira, rodando numa thread própria — o coletor fala com ele
por socket de verdade, exatamente como falaria com um CLP."""
from __future__ import annotations

import asyncio
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pymodbus.datastore import (ModbusSequentialDataBlock, ModbusServerContext,
                                ModbusSlaveContext, ModbusSparseDataBlock)
from pymodbus.server import ModbusTcpServer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from coletor.api import create_app          # noqa: E402
from coletor.settings import Settings       # noqa: E402
from coletor.store import ConfigStore       # noqa: E402

FC_COIL, FC_HOLDING = 15, 16                # códigos usados por setValues para escrever


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class MockPLC:
    def __init__(self, sparse_holding: dict[int, int] | None = None):
        self.port = _free_port()
        # O datastore do pymodbus 3.8 usa base 1: o endereço de protocolo N mora na posição N+1.
        hr = (ModbusSparseDataBlock({a + 1: v for a, v in sparse_holding.items()})
              if sparse_holding is not None
              else ModbusSequentialDataBlock(0, [0] * 300))
        self.slave = ModbusSlaveContext(
            hr=hr, ir=ModbusSequentialDataBlock(0, [0] * 300),
            co=ModbusSequentialDataBlock(0, [False] * 300),
            di=ModbusSequentialDataBlock(0, [False] * 300))
        self.ctx = ModbusServerContext(slaves=self.slave, single=True)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._server: ModbusTcpServer | None = None

    def set_holding(self, address: int, values: list[int]) -> None:
        self.slave.setValues(FC_HOLDING, address, values)

    def get_holding(self, address: int, count: int = 1) -> list[int]:
        return list(self.slave.getValues(3, address, count))

    def start(self) -> None:
        ready = threading.Event()

        async def main() -> None:
            self._loop = asyncio.get_running_loop()
            self._server = ModbusTcpServer(self.ctx, address=("127.0.0.1", self.port))
            serving = asyncio.create_task(self._server.serve_forever())
            await asyncio.sleep(0.3)                      # dá tempo de abrir a porta
            ready.set()
            await serving

        self._thread = threading.Thread(target=lambda: asyncio.run(main()), daemon=True)
        self._thread.start()
        assert ready.wait(5)

    def stop(self) -> None:
        if not self._loop:
            return
        asyncio.run_coroutine_threadsafe(self._server.shutdown(), self._loop).result(5)
        self._thread.join(5)
        self._loop = None


@pytest.fixture
def plc():
    p = MockPLC()
    p.start()
    yield p
    p.stop()


@pytest.fixture
def client():
    settings = Settings(db_path=":memory:", admin_key=None, read_key=None, _env_file=None)
    app = create_app(settings, ConfigStore(":memory:"))
    with TestClient(app) as c:
        yield c


def wait_for(cond, timeout: float = 8.0, step: float = 0.05):
    """Espera uma condição assíncrona (o coletor roda em background)."""
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        resultado = cond()
        if resultado:
            return resultado
        time.sleep(step)
    raise AssertionError("condição não atendida a tempo")
