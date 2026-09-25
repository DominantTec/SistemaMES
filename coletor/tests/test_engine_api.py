"""Coletor de ponta a ponta: API REST + WebSocket + engine lendo um servidor Modbus real."""
import struct

from conftest import MockPLC, wait_for


def device_body(plc, **extra):
    return {"id": "prensa-01", "host": "127.0.0.1", "port": plc.port, "poll_interval_ms": 100,
            "timeout_s": 1, "retries": 0, "labels": {"linha": "A"}, **extra}


def valor(client, dev, tag):
    r = client.get(f"/v1/devices/{dev}/values/{tag}")
    return r.json() if r.status_code == 200 else None


def test_le_tags_de_tipos_diferentes(client, plc):
    plc.set_holding(0, [0xFFFF, 400])                       # i16 = -1 ; u16 escalada
    hi, lo = struct.unpack(">HH", struct.pack(">f", 23.5))
    plc.set_holding(2, [lo, hi])
    assert client.post("/v1/devices", json=device_body(plc)).status_code == 201
    r = client.post("/v1/devices/prensa-01/tags", json=[
        {"name": "temp", "address": 0, "datatype": "i16", "unit": "C"},
        {"name": "desloc", "address": 1, "scale": 0.01, "unit": "mm"},
        {"name": "pressao", "address": 2, "datatype": "f32"},
    ])
    assert r.status_code == 201

    wait_for(lambda: (v := valor(client, "prensa-01", "pressao")) and v["quality"] == "good")
    assert valor(client, "prensa-01", "temp")["value"] == -1
    assert valor(client, "prensa-01", "desloc")["value"] == 4.0
    assert valor(client, "prensa-01", "pressao")["value"] == 23.5
    assert valor(client, "prensa-01", "temp")["unit"] == "C"

    dev = client.get("/v1/devices/prensa-01").json()
    assert dev["status"]["state"] == "online" and dev["tag_count"] == 3
    assert dev["labels"] == {"linha": "A"}
    assert client.get("/health").json()["devices_online"] == 1


def test_acompanha_mudanca_do_clp(client, plc):
    client.post("/v1/devices", json=device_body(plc))
    client.post("/v1/devices/prensa-01/tags", json={"name": "cont", "address": 5})
    wait_for(lambda: (valor(client, "prensa-01", "cont") or {}).get("quality") == "good")
    plc.set_holding(5, [42])
    wait_for(lambda: valor(client, "prensa-01", "cont")["value"] == 42)


def test_dispositivo_offline_fica_bad_e_se_recupera(client, plc):
    plc.set_holding(0, [7])
    client.post("/v1/devices", json=device_body(plc))
    client.post("/v1/devices/prensa-01/tags", json={"name": "x", "address": 0})
    wait_for(lambda: (valor(client, "prensa-01", "x") or {}).get("value") == 7)

    plc.stop()                                              # CLP some da rede
    v = wait_for(lambda: (v := valor(client, "prensa-01", "x")) and v["quality"] == "bad" and v)
    assert v["value"] == 7                                  # mantém o último valor bom
    assert v["last_good_ts"] is not None and v["error"]
    assert client.get("/v1/devices/prensa-01").json()["status"]["state"] == "offline"

    plc.start()                                             # CLP volta (mesma porta)
    plc.set_holding(0, [9])
    wait_for(lambda: (valor(client, "prensa-01", "x") or {}).get("value") == 9, timeout=15)
    st = client.get("/v1/devices/prensa-01").json()["status"]
    assert st["state"] == "online" and st["reconnects"] >= 1


def test_maquina_offline_nao_atrapalha_a_outra(client, plc):
    plc.set_holding(0, [11])
    client.post("/v1/devices", json=device_body(plc, id="viva"))
    client.post("/v1/devices", json={"id": "morta", "host": "127.0.0.1", "port": 1,
                                     "timeout_s": 1, "retries": 0})
    client.post("/v1/devices/viva/tags", json={"name": "x", "address": 0})
    client.post("/v1/devices/morta/tags", json={"name": "x", "address": 0})
    wait_for(lambda: (valor(client, "viva", "x") or {}).get("value") == 11)
    wait_for(lambda: client.get("/v1/devices/morta").json()["status"]["state"] == "offline")
    assert valor(client, "morta", "x")["quality"] == "bad"


def test_endereco_invalido_so_afeta_a_propria_tag(client, plc):
    plc.set_holding(0, [3])
    client.post("/v1/devices", json=device_body(plc))
    client.post("/v1/devices/prensa-01/tags", json=[
        {"name": "ok", "address": 0}, {"name": "fantasma", "address": 5000}])
    wait_for(lambda: (valor(client, "prensa-01", "ok") or {}).get("value") == 3)
    v = wait_for(lambda: (v := valor(client, "prensa-01", "fantasma")) and v["error"] and v)
    assert v["quality"] == "bad" and "exceção Modbus" in v["error"]
    assert client.get("/v1/devices/prensa-01").json()["status"]["state"] == "online"


def test_vao_nao_mapeado_desfaz_a_fusao_do_bloco(client):
    plc = MockPLC(sparse_holding={5: 50, 6: 60, 8: 80, 9: 90})     # 7 não existe
    plc.start()
    try:
        client.post("/v1/devices", json=device_body(plc, max_gap=4))
        client.post("/v1/devices/prensa-01/tags", json=[
            {"name": "a", "address": 5}, {"name": "b", "address": 9}])   # fundidas em 5..9
        wait_for(lambda: (valor(client, "prensa-01", "b") or {}).get("value") == 90)
        assert valor(client, "prensa-01", "a")["value"] == 50
    finally:
        plc.stop()


def test_escrita_no_clp(client, plc):
    client.post("/v1/devices", json=device_body(plc))
    client.post("/v1/devices/prensa-01/tags", json=[
        {"name": "meta", "address": 10, "access": "rw"},
        {"name": "setpoint", "address": 20, "datatype": "f32", "access": "rw"},
        {"name": "so_leitura", "address": 30}])
    wait_for(lambda: (valor(client, "prensa-01", "meta") or {}).get("quality") == "good")

    assert client.post("/v1/devices/prensa-01/tags/meta/write", json={"value": 800}).status_code == 200
    assert plc.get_holding(10) == [800]
    wait_for(lambda: valor(client, "prensa-01", "meta")["value"] == 800)      # reflete no valor atual

    assert client.post("/v1/devices/prensa-01/tags/setpoint/write", json={"value": 12.5}).status_code == 200
    lo, hi = plc.get_holding(20, 2)
    assert struct.unpack(">f", struct.pack(">HH", hi, lo))[0] == 12.5

    r = client.post("/v1/devices/prensa-01/tags/so_leitura/write", json={"value": 1})
    assert r.status_code == 409 and "somente leitura" in r.json()["detail"]
    assert client.post("/v1/devices/prensa-01/tags/meta/write", json={"value": 99999}).status_code == 422
    assert client.post("/v1/devices/prensa-01/tags/nao_existe/write", json={"value": 1}).status_code == 404


def test_edicao_em_runtime_sem_reiniciar(client, plc):
    plc.set_holding(0, [10])
    client.post("/v1/devices", json=device_body(plc))
    client.post("/v1/devices/prensa-01/tags", json={"name": "x", "address": 0})
    wait_for(lambda: (valor(client, "prensa-01", "x") or {}).get("value") == 10)

    r = client.patch("/v1/devices/prensa-01/tags/x", json={"scale": 0.5})
    assert r.status_code == 200
    wait_for(lambda: (valor(client, "prensa-01", "x") or {}).get("value") == 5.0)

    client.patch("/v1/devices/prensa-01", json={"enabled": False})
    wait_for(lambda: client.get("/v1/devices/prensa-01").json()["status"]["state"] == "disabled")
    assert client.get("/v1/values").json() == []

    client.delete("/v1/devices/prensa-01/tags/x")
    assert client.get("/v1/devices/prensa-01/tags").json() == []
    assert client.delete("/v1/devices/prensa-01").status_code == 204
    assert client.get("/v1/devices/prensa-01").status_code == 404


def test_validacao_e_conflitos(client, plc):
    assert client.post("/v1/devices", json=device_body(plc)).status_code == 201
    assert client.post("/v1/devices", json=device_body(plc)).status_code == 409
    assert client.post("/v1/devices", json={"id": "Nome Ruim", "host": "x"}).status_code == 422
    assert client.post("/v1/devices", json={"id": "ok", "host": "x", "campo_inventado": 1}).status_code == 422
    assert client.post("/v1/devices/prensa-01/tags", json={"name": "a", "address": 0}).status_code == 201
    assert client.post("/v1/devices/prensa-01/tags", json={"name": "a", "address": 1}).status_code == 409
    assert client.post("/v1/devices/nao-existe/tags", json={"name": "a", "address": 0}).status_code == 404
    assert client.patch("/v1/devices/prensa-01", json={"id": "outro"}).status_code == 422
    assert client.patch("/v1/devices/prensa-01/tags/a", json={"datatype": "string"}).status_code == 422


def test_export_e_import_yaml(client, plc):
    client.post("/v1/devices", json=device_body(plc))
    client.post("/v1/devices/prensa-01/tags", json=[
        {"name": "a", "address": 0, "unit": "bar"}, {"name": "b", "address": 1}])
    yaml_text = client.get("/v1/config", params={"format": "yaml"}).text
    assert "prensa-01" in yaml_text and "unit: bar" in yaml_text

    client.delete("/v1/devices/prensa-01")
    r = client.put("/v1/config", content=yaml_text)
    assert r.status_code == 200 and r.json() == {"devices": 1, "tags": 2}
    assert len(client.get("/v1/devices/prensa-01/tags").json()) == 2

    ruim = client.put("/v1/config", content="devices:\n  - id: x\n    host: h\n    tags:\n      - {name: t, address: -3}")
    assert ruim.status_code == 422
    assert client.put("/v1/config", content="devices: [{id: y, host: h}]", params={"replace": True}).status_code == 200
    assert [d["id"] for d in client.get("/v1/devices").json()] == ["y"]


def test_websocket_snapshot_e_eventos(client, plc):
    plc.set_holding(0, [1])
    client.post("/v1/devices", json=device_body(plc, id="ws-dev"))
    client.post("/v1/devices/ws-dev/tags", json={"name": "x", "address": 0, "heartbeat_s": 0})
    wait_for(lambda: (valor(client, "ws-dev", "x") or {}).get("value") == 1)

    with client.websocket_connect("/v1/ws?device=ws-dev") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["devices"]["ws-dev"]["state"] == "online"
        assert snap["values"][0]["tag"] == "x" and snap["values"][0]["value"] == 1

        plc.set_holding(0, [2])
        while True:
            evt = ws.receive_json()
            if evt["type"] == "value":
                break
        assert evt["device"] == "ws-dev" and evt["value"] == 2 and evt["quality"] == "good"


def test_autenticacao_por_chave():
    from fastapi.testclient import TestClient

    from coletor.api import create_app
    from coletor.settings import Settings
    from coletor.store import ConfigStore

    s = Settings(db_path=":memory:", admin_key="adm", read_key="leit", _env_file=None)
    with TestClient(create_app(s, ConfigStore(":memory:"))) as c:
        assert c.get("/health").status_code == 200                       # público
        assert c.get("/v1/devices").status_code == 401
        assert c.get("/v1/devices", headers={"X-API-Key": "leit"}).status_code == 200
        assert c.get("/v1/devices", headers={"Authorization": "Bearer leit"}).status_code == 200
        body = {"id": "d", "host": "h"}
        assert c.post("/v1/devices", json=body, headers={"X-API-Key": "leit"}).status_code == 403
        assert c.post("/v1/devices", json=body, headers={"X-API-Key": "adm"}).status_code == 201
        assert c.get("/v1/config", headers={"X-API-Key": "leit"}).status_code == 403
        try:
            with c.websocket_connect("/v1/ws"):
                raise AssertionError("WebSocket sem chave deveria ser recusado")
        except Exception as exc:
            assert "AssertionError" not in type(exc).__name__
        with c.websocket_connect("/v1/ws?api_key=leit") as ws:
            assert ws.receive_json()["type"] == "snapshot"
