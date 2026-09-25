"""Sinks de histórico (Postgres/Timescale) e MQTT. Precisam de infra externa; pulam se ausente:

    docker run -d --name coletor-test-ts -e POSTGRES_PASSWORD=test -e POSTGRES_USER=test \
        -e POSTGRES_DB=hist -p 55433:5432 timescale/timescaledb:latest-pg16
    docker run -d --name coletor-test-mqtt -p 18830:1883 -v <dir com mosquitto.conf>:/mosquitto/config eclipse-mosquitto:2
    (mosquitto.conf: "listener 1883" + "allow_anonymous true")

Endereços configuráveis por COLETOR_TEST_PG_DSN e COLETOR_TEST_MQTT (host:porta).
"""
import json
import os
import socket
import threading
import time
import uuid

import paho.mqtt.client as paho
import psycopg
import pytest
from fastapi.testclient import TestClient

from conftest import wait_for
from coletor.api import create_app
from coletor.settings import Settings
from coletor.sinks.history import HistorySink, parse_bucket
from coletor.state import EventBus
from coletor.store import ConfigStore

PG_DSN = os.environ.get("COLETOR_TEST_PG_DSN", "postgresql://test:test@localhost:55433/hist")
MQTT_HOST, _, MQTT_PORT = os.environ.get("COLETOR_TEST_MQTT", "localhost:18830").partition(":")
MQTT_PORT = int(MQTT_PORT)


def _pg_up() -> bool:
    try:
        psycopg.connect(PG_DSN, connect_timeout=2).close()
        return True
    except Exception:
        return False


def _mqtt_up() -> bool:
    try:
        socket.create_connection((MQTT_HOST, MQTT_PORT), 2).close()
        return True
    except OSError:
        return False


needs_pg = pytest.mark.skipif(not _pg_up(), reason="PostgreSQL/Timescale de teste indisponível")
needs_mqtt = pytest.mark.skipif(not _mqtt_up(), reason="broker MQTT de teste indisponível")


def make_client(**overrides) -> TestClient:
    settings = Settings(db_path=":memory:", admin_key=None, read_key=None, _env_file=None, **overrides)
    return TestClient(create_app(settings, ConfigStore(":memory:")))


def cadastra(client, plc, dev="prensa-01", tags=None):
    client.post("/v1/devices", json={"id": dev, "host": "127.0.0.1", "port": plc.port,
                                     "poll_interval_ms": 100, "timeout_s": 1, "retries": 0})
    client.post(f"/v1/devices/{dev}/tags", json=tags or [
        {"name": "cont", "address": 0, "unit": "un", "heartbeat_s": 0},
        {"name": "meta", "address": 1, "access": "rw", "heartbeat_s": 0}])


# ── parse_bucket ──────────────────────────────────────────────────────────────

def test_parse_bucket():
    assert parse_bucket("30s") == 30 and parse_bucket("5m") == 300
    assert parse_bucket("1h") == 3600 and parse_bucket("2d") == 172800
    for ruim in ("", "5", "m", "0s", "1x", "-1s"):
        with pytest.raises(ValueError):
            parse_bucket(ruim)


# ── histórico ─────────────────────────────────────────────────────────────────

@needs_pg
def test_historico_grava_e_consulta(plc):
    with psycopg.connect(PG_DSN, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS coletor_history")
    with make_client(history_dsn=PG_DSN, history_flush_s=0.2) as client:
        cadastra(client, plc)
        wait_for(lambda: client.get("/v1/devices/prensa-01/values/cont").json()["quality"] == "good")
        for n in (10, 20, 30):
            plc.set_holding(0, [n])
            wait_for(lambda n=n: (client.get("/v1/devices/prensa-01/values/cont").json()["value"] == n))
            time.sleep(0.3)
        wait_for(lambda: client.get("/health").json()["sinks"]["history"]["queued"] == 0
                 and client.get("/health").json()["sinks"]["history"]["written"] >= 4)
        h = client.get("/health").json()["sinks"]["history"]
        assert h["connected"] and h["timescale"] is True

        r = client.get("/v1/history", params={"device": "prensa-01", "tag": "cont"})
        assert r.status_code == 200
        s = r.json()["series"][0]
        assert s["tag"] == "cont" and s["unit"] == "un" and not s["truncated"]
        assert [p["value"] for p in s["points"]] == [0, 10, 20, 30]
        assert all(p["quality"] == "good" for p in s["points"])

        agg = client.get("/v1/history", params={
            "device": "prensa-01", "tag": ["cont", "meta"], "bucket": "1h", "agg": "max"}).json()
        assert agg["bucket_s"] == 3600 and agg["agg"] == "max"
        assert agg["series"][0]["points"][0]["value"] == 30.0
        assert len(agg["series"]) == 2

        last = client.get("/v1/history", params={
            "device": "prensa-01", "tag": "cont", "bucket": "1h", "agg": "last"}).json()
        assert last["series"][0]["points"][0]["value"] == 30.0

        pouco = client.get("/v1/history", params={"device": "prensa-01", "tag": "cont", "limit": 2}).json()
        assert pouco["series"][0]["truncated"] and len(pouco["series"][0]["points"]) == 2

        assert client.get("/v1/history", params={"device": "prensa-01", "tag": "nao"}).status_code == 404
        assert client.get("/v1/history", params={"device": "x", "tag": "cont"}).status_code == 404
        assert client.get("/v1/history", params={"device": "prensa-01", "tag": "cont", "bucket": "9x"}).status_code == 422
        assert client.get("/v1/history", params={"device": "prensa-01", "tag": "cont", "bucket": "1m", "agg": "zzz"}).status_code == 422
        assert client.get("/v1/history", params={"device": "prensa-01", "tag": "cont",
                                                 "start": "2030-01-02T00:00:00Z", "end": "2030-01-01T00:00:00Z"}).status_code == 422


@needs_pg
def test_historico_registra_qualidade_ruim(plc):
    with psycopg.connect(PG_DSN, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS coletor_history")
    with make_client(history_dsn=PG_DSN, history_flush_s=0.2) as client:
        cadastra(client, plc)
        wait_for(lambda: (client.get("/v1/devices/prensa-01/values/cont").json()["quality"] == "good"))
        plc.stop()
        wait_for(lambda: client.get("/v1/devices/prensa-01/values/cont").json()["quality"] == "bad")
        wait_for(lambda: client.get("/health").json()["sinks"]["history"]["queued"] == 0)
        pts = client.get("/v1/history", params={"device": "prensa-01", "tag": "cont"}).json()["series"][0]["points"]
        assert pts[-1]["quality"] == "bad" and pts[-1]["value"] is None
        plc.start()


def test_historico_sem_configurar_devolve_503(client):
    assert client.get("/v1/history", params={"device": "a", "tag": "b"}).status_code == 503


def test_historico_com_banco_fora_acumula_no_buffer():
    import asyncio

    async def go():
        bus = EventBus()
        sink = HistorySink("postgresql://x:y@127.0.0.1:1/nada", bus, flush_s=0.05, buffer_max=5)
        await sink.start()
        for i in range(8):
            bus.publish({"type": "value", "device": "d", "tag": "t", "value": i, "quality": "good",
                         "ts": "2026-01-01T00:00:00.000Z", "error": None})
        for _ in range(100):                     # esperando a 1ª tentativa falhar (no Windows leva ~2 s)
            await asyncio.sleep(0.1)
            if sink.status()["last_error"]:
                break
        st = sink.status()
        await sink.stop()
        return st

    st = asyncio.run(go())
    assert st["connected"] is False and st["queued"] == 5 and st["dropped"] == 3
    assert st["last_error"]


# ── MQTT ──────────────────────────────────────────────────────────────────────

class Espiao:
    """Assinante MQTT de teste: guarda tudo o que chega."""

    def __init__(self, filtro: str):
        self.msgs: list[tuple[str, str, bool]] = []
        self._c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"espiao-{uuid.uuid4().hex[:8]}")
        self._c.on_message = lambda _c, _u, m: self.msgs.append((m.topic, m.payload.decode(), m.retain))
        self._c.connect(MQTT_HOST, MQTT_PORT)
        self._c.subscribe(filtro, qos=1)
        self._c.loop_start()

    def find(self, topic):
        return [m for m in self.msgs if m[0] == topic]

    def close(self):
        self._c.loop_stop()
        self._c.disconnect()


def _limpa_retidos(site: str):
    """Remove retidos de execuções anteriores (payload vazio + retain apaga)."""
    esp = Espiao(f"pcp/{site}/#")
    time.sleep(0.6)
    c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"limpa-{uuid.uuid4().hex[:6]}")
    c.connect(MQTT_HOST, MQTT_PORT)
    c.loop_start()
    for topic, _, retain in list(esp.msgs):
        if retain:
            c.publish(topic, b"", qos=1, retain=True).wait_for_publish(2)
    c.loop_stop()
    esp.close()


@needs_mqtt
def test_mqtt_publica_valores_status_e_retidos(plc):
    site = f"t{uuid.uuid4().hex[:6]}"
    plc.set_holding(0, [5])
    esp = Espiao(f"pcp/{site}/#")
    try:
        with make_client(mqtt_host=MQTT_HOST, mqtt_port=MQTT_PORT, site=site) as client:
            cadastra(client, plc)
            wait_for(lambda: esp.find(f"pcp/{site}/_coletor/status"))
            assert esp.find(f"pcp/{site}/_coletor/status")[0][1] == "online"

            wait_for(lambda: esp.find(f"pcp/{site}/prensa-01/cont"))
            topic, payload, _ = esp.find(f"pcp/{site}/prensa-01/cont")[-1]
            v = json.loads(payload)
            assert v["value"] == 5 and v["quality"] == "good" and v["unit"] == "un"

            plc.set_holding(0, [6])
            wait_for(lambda: json.loads(esp.find(f"pcp/{site}/prensa-01/cont")[-1][1])["value"] == 6)

            wait_for(lambda: esp.find(f"pcp/{site}/prensa-01/_status"))
            assert json.loads(esp.find(f"pcp/{site}/prensa-01/_status")[-1][1])["state"] == "online"

            h = client.get("/health").json()["sinks"]["mqtt"]
            assert h["connected"] and h["published"] >= 3

            # assinante que chega DEPOIS recebe o estado atual (retido)
            tarde = Espiao(f"pcp/{site}/prensa-01/cont")
            wait_for(lambda: tarde.msgs)
            assert tarde.msgs[0][2] is True and json.loads(tarde.msgs[0][1])["value"] == 6
            tarde.close()
        # ao encerrar o coletor, o status vira offline (retido)
        wait_for(lambda: esp.find(f"pcp/{site}/_coletor/status")[-1][1] == "offline")
    finally:
        esp.close()
        _limpa_retidos(site)


@needs_mqtt
def test_mqtt_comando_de_escrita(plc):
    site = f"t{uuid.uuid4().hex[:6]}"
    esp = Espiao(f"pcp/{site}/#")
    pub = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"pub-{uuid.uuid4().hex[:6]}")
    pub.connect(MQTT_HOST, MQTT_PORT)
    pub.loop_start()
    try:
        with make_client(mqtt_host=MQTT_HOST, mqtt_port=MQTT_PORT, site=site, mqtt_commands=True) as client:
            cadastra(client, plc)
            wait_for(lambda: esp.find(f"pcp/{site}/prensa-01/meta"))
            time.sleep(0.5)                                   # dá tempo da assinatura de comandos
            pub.publish(f"pcp/{site}/prensa-01/meta/set", json.dumps({"value": 777}), qos=1).wait_for_publish(2)
            wait_for(lambda: plc.get_holding(1) == [777])
            wait_for(lambda: esp.find(f"pcp/{site}/prensa-01/meta/set/result"))
            assert json.loads(esp.find(f"pcp/{site}/prensa-01/meta/set/result")[-1][1])["ok"] is True

            pub.publish(f"pcp/{site}/prensa-01/cont/set", "9", qos=1).wait_for_publish(2)   # tag somente leitura
            wait_for(lambda: esp.find(f"pcp/{site}/prensa-01/cont/set/result"))
            r = json.loads(esp.find(f"pcp/{site}/prensa-01/cont/set/result")[-1][1])
            assert r["ok"] is False and "somente leitura" in r["error"]
            assert plc.get_holding(0) != [9]
    finally:
        pub.loop_stop()
        esp.close()
        _limpa_retidos(site)


@needs_mqtt
def test_mqtt_comando_desligado_por_padrao(plc):
    site = f"t{uuid.uuid4().hex[:6]}"
    pub = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"pub-{uuid.uuid4().hex[:6]}")
    pub.connect(MQTT_HOST, MQTT_PORT)
    pub.loop_start()
    try:
        with make_client(mqtt_host=MQTT_HOST, mqtt_port=MQTT_PORT, site=site) as client:
            cadastra(client, plc)
            wait_for(lambda: client.get("/health").json()["sinks"]["mqtt"]["published"] >= 2)
            pub.publish(f"pcp/{site}/prensa-01/meta/set", "555", qos=1).wait_for_publish(2)
            time.sleep(1.0)
            assert plc.get_holding(1) == [0]
    finally:
        pub.loop_stop()
        _limpa_retidos(site)


def test_mqtt_com_broker_fora_acumula_e_nao_derruba(plc):
    """Broker inalcançável: o coletor segue coletando, o buffer cresce (limitado) e o status informa."""
    with make_client(mqtt_host="127.0.0.1", mqtt_port=1, site="x", mqtt_buffer_max=3) as client:
        cadastra(client, plc)
        plc.set_holding(0, [1])
        wait_for(lambda: client.get("/health").json()["sinks"]["mqtt"]["dropped"] >= 1)
        h = client.get("/health").json()["sinks"]["mqtt"]
        assert h["connected"] is False and h["queued"] == 3
        assert client.get("/v1/devices/prensa-01/values/cont").json()["quality"] == "good"
