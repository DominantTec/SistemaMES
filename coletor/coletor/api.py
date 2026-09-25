"""API do Coletor — o contrato para qualquer consumidor (MES, ERP, frontends de terceiros).

    GET    /health                                  sem autenticação
    GET    /v1/devices                              lista dispositivos (+ status)
    POST   /v1/devices                              cria
    GET    /v1/devices/{id}                         detalhe
    PATCH  /v1/devices/{id}                         edita (parcial)
    DELETE /v1/devices/{id}                         apaga (e suas tags)
    GET    /v1/devices/{id}/tags                    lista tags (+ valor atual)
    POST   /v1/devices/{id}/tags                    cria uma tag ou uma lista
    PATCH  /v1/devices/{id}/tags/{tag}              edita
    DELETE /v1/devices/{id}/tags/{tag}              apaga
    POST   /v1/devices/{id}/tags/{tag}/write        escreve no CLP (só tags access=rw)
    GET    /v1/values                               valores atuais (filtros: device, tag, quality)
    GET    /v1/devices/{id}/values[/{tag}]          valores atuais de um dispositivo / de uma tag
    GET    /v1/history                              série temporal (?device=&tag=&start=&end=&bucket=&agg=)
    GET    /v1/config                               exporta tudo (?format=yaml|json)
    PUT    /v1/config                               importa YAML/JSON (?replace=true apaga o resto)
    WS     /v1/ws                                   snapshot + stream de eventos (?device=&tag=&api_key=)

Autenticação: `X-API-Key` (ou `Authorization: Bearer`, ou `?api_key=` no WebSocket).
`COLETOR_READ_KEY` só lê; `COLETOR_ADMIN_KEY` faz tudo.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import yaml
from fastapi import (Depends, FastAPI, HTTPException, Query, Request, Response,
                     WebSocket, WebSocketDisconnect)
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from . import __version__
from .engine import Engine, WriteError
from .models import (ConfigDoc, DeviceConfig, DeviceOut, DeviceState, DeviceStatus, Quality,
                     TagConfig, TagOut, TagValue, WriteRequest, WriteResult)
from .settings import Settings
from .sinks.history import AGGREGATIONS, HistorySink, parse_bucket
from .sinks.mqtt import MqttSink
from .state import RuntimeState
from .store import Conflict, ConfigStore, NotFound

log = logging.getLogger("coletor.api")


def _invalid(exc: ValidationError | ValueError) -> HTTPException:
    if isinstance(exc, ValidationError):
        return HTTPException(422, json.loads(exc.json(include_url=False, include_context=False)))
    return HTTPException(422, str(exc))


def create_app(settings: Settings | None = None, store: ConfigStore | None = None) -> FastAPI:
    settings = settings or Settings()
    store = store or ConfigStore(settings.db_path)
    state = RuntimeState()
    engine = Engine(store, state)

    if store.count_devices() == 0 and settings.seed_file:
        with open(settings.seed_file, encoding="utf-8") as fh:
            store.import_doc(ConfigDoc.model_validate(yaml.safe_load(fh)))
        log.info("configuração inicial importada de %s", settings.seed_file)

    if not (settings.admin_key or settings.read_key):
        log.warning("COLETOR_ADMIN_KEY/COLETOR_READ_KEY não definidas: API ABERTA (só para bancada)")

    history = HistorySink(
        settings.history_dsn, state.bus, retention_days=settings.history_retention_days,
        batch=settings.history_batch, flush_s=settings.history_flush_s,
        buffer_max=settings.history_buffer_max) if settings.history_dsn else None
    mqtt_sink = MqttSink(
        host=settings.mqtt_host, port=settings.mqtt_port, prefix=settings.mqtt_prefix,
        site=settings.site, bus=state.bus, state=state, engine=engine,
        username=settings.mqtt_username, password=settings.mqtt_password,
        tls=settings.mqtt_tls, client_id=settings.mqtt_client_id,
        commands=settings.mqtt_commands, buffer_max=settings.mqtt_buffer_max,
    ) if settings.mqtt_host else None
    sinks = [x for x in (history, mqtt_sink) if x is not None]

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        for sink in sinks:                 # assinam o barramento ANTES do engine emitir o 1º evento
            await sink.start()
        await engine.start()
        try:
            yield
        finally:
            await engine.stop()
            for sink in reversed(sinks):   # depois do engine: esvazia o que sobrou
                await sink.stop()
            store.close()

    app = FastAPI(
        title="Coletor PCP", version=__version__, lifespan=lifespan,
        description="Coleta industrial parametrizável (Modbus TCP) exposta por REST e WebSocket.")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list,
                       allow_methods=["*"], allow_headers=["*"])

    # ── autenticação ──────────────────────────────────────────────────────────
    def _key(headers, query) -> str | None:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return headers.get("x-api-key") or query.get("api_key")

    def _nivel(chave: str | None) -> str | None:
        """'admin', 'read' ou None. Sem chaves configuradas, todo mundo é admin."""
        if not (settings.admin_key or settings.read_key):
            return "admin"
        if chave:
            if settings.admin_key and hmac.compare_digest(chave, settings.admin_key):
                return "admin"
            if settings.read_key and hmac.compare_digest(chave, settings.read_key):
                return "read"
        return None

    def exige(nivel: str):
        def dep(request: Request) -> None:
            atual = _nivel(_key(request.headers, request.query_params))
            if atual is None:
                raise HTTPException(401, "chave de API ausente ou inválida")
            if nivel == "admin" and atual != "admin":
                raise HTTPException(403, "esta operação exige a chave de administrador")
        return Depends(dep)

    leitura, admin = exige("read"), exige("admin")

    # ── helpers ───────────────────────────────────────────────────────────────
    def _device_out(cfg: DeviceConfig) -> DeviceOut:
        return DeviceOut(**cfg.model_dump(), tag_count=store.count_tags(cfg.id),
                         status=state.status(cfg.id))

    def _tag_out(device_id: str, cfg: TagConfig) -> TagOut:
        return TagOut(**cfg.model_dump(), device_id=device_id, current=state.value(device_id, cfg.name))

    def _lookup(fn, *args):
        try:
            return fn(*args)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc

    # ── health ────────────────────────────────────────────────────────────────
    @app.get("/health", tags=["sistema"])
    def health() -> dict[str, Any]:
        devs = store.list_devices()
        online = sum(1 for d in devs if state.status(d.id).state == DeviceState.online)
        out: dict[str, Any] = {"status": "ok", "version": __version__,
                               "devices_total": len(devs), "devices_online": online}
        if sinks:
            out["sinks"] = {name: sink.status() for name, sink in
                            (("history", history), ("mqtt", mqtt_sink)) if sink is not None}
        return out

    # ── dispositivos ──────────────────────────────────────────────────────────
    @app.get("/v1/devices", response_model=list[DeviceOut], tags=["dispositivos"], dependencies=[leitura])
    def list_devices() -> list[DeviceOut]:
        return [_device_out(d) for d in store.list_devices()]

    @app.post("/v1/devices", response_model=DeviceOut, status_code=201, tags=["dispositivos"],
              dependencies=[admin])
    async def create_device(body: DeviceConfig) -> DeviceOut:
        try:
            store.add_device(body)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        await engine.reload(body.id)
        return _device_out(body)

    @app.get("/v1/devices/{device_id}", response_model=DeviceOut, tags=["dispositivos"],
             dependencies=[leitura])
    def get_device(device_id: str) -> DeviceOut:
        return _device_out(_lookup(store.get_device, device_id))

    @app.patch("/v1/devices/{device_id}", response_model=DeviceOut, tags=["dispositivos"],
               dependencies=[admin])
    async def patch_device(device_id: str, patch: dict[str, Any]) -> DeviceOut:
        try:
            novo = _lookup(store.update_device, device_id, patch)
        except (ValidationError, ValueError) as exc:
            raise _invalid(exc) from exc
        await engine.reload(device_id)
        return _device_out(novo)

    @app.delete("/v1/devices/{device_id}", status_code=204, tags=["dispositivos"], dependencies=[admin])
    async def delete_device(device_id: str) -> Response:
        _lookup(store.delete_device, device_id)
        await engine.reload(device_id)
        return Response(status_code=204)

    # ── tags ──────────────────────────────────────────────────────────────────
    @app.get("/v1/devices/{device_id}/tags", response_model=list[TagOut], tags=["tags"],
             dependencies=[leitura])
    def list_tags(device_id: str) -> list[TagOut]:
        return [_tag_out(device_id, t) for t in _lookup(store.list_tags, device_id)]

    @app.post("/v1/devices/{device_id}/tags", response_model=list[TagOut], status_code=201,
              tags=["tags"], dependencies=[admin])
    async def create_tags(device_id: str, body: TagConfig | list[TagConfig]) -> list[TagOut]:
        novas = body if isinstance(body, list) else [body]
        nomes = [t.name for t in novas]
        if len(nomes) != len(set(nomes)):
            raise HTTPException(422, "nomes de tag repetidos na requisição")
        try:
            _lookup(store.add_tags, device_id, novas)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        await engine.reload(device_id)
        return [_tag_out(device_id, t) for t in novas]

    @app.get("/v1/devices/{device_id}/tags/{tag}", response_model=TagOut, tags=["tags"],
             dependencies=[leitura])
    def get_tag(device_id: str, tag: str) -> TagOut:
        return _tag_out(device_id, _lookup(store.get_tag, device_id, tag))

    @app.patch("/v1/devices/{device_id}/tags/{tag}", response_model=TagOut, tags=["tags"],
               dependencies=[admin])
    async def patch_tag(device_id: str, tag: str, patch: dict[str, Any]) -> TagOut:
        try:
            novo = _lookup(store.update_tag, device_id, tag, patch)
        except (ValidationError, ValueError) as exc:
            raise _invalid(exc) from exc
        await engine.reload(device_id)
        return _tag_out(device_id, novo)

    @app.delete("/v1/devices/{device_id}/tags/{tag}", status_code=204, tags=["tags"],
                dependencies=[admin])
    async def delete_tag(device_id: str, tag: str) -> Response:
        _lookup(store.delete_tag, device_id, tag)
        await engine.reload(device_id)
        return Response(status_code=204)

    @app.post("/v1/devices/{device_id}/tags/{tag}/write", response_model=WriteResult, tags=["tags"],
              dependencies=[admin])
    async def write_tag(device_id: str, tag: str, body: WriteRequest) -> WriteResult:
        try:
            escrito = await engine.write(device_id, tag, body.value)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except WriteError as exc:
            raise HTTPException(409, str(exc)) from exc
        return WriteResult(device=device_id, tag=tag, written=escrito)

    # ── valores atuais ────────────────────────────────────────────────────────
    @app.get("/v1/values", response_model=list[TagValue], tags=["valores"], dependencies=[leitura])
    def get_values(device: list[str] | None = Query(None), tag: list[str] | None = Query(None),
                   quality: Quality | None = None) -> list[TagValue]:
        vals = state.values()
        if device:
            vals = [v for v in vals if v.device in device]
        if tag:
            vals = [v for v in vals if v.tag in tag]
        if quality:
            vals = [v for v in vals if v.quality == quality]
        return sorted(vals, key=lambda v: (v.device, v.tag))

    @app.get("/v1/devices/{device_id}/values", response_model=list[TagValue], tags=["valores"],
             dependencies=[leitura])
    def get_device_values(device_id: str) -> list[TagValue]:
        _lookup(store.get_device, device_id)
        return sorted(state.values(device_id), key=lambda v: v.tag)

    @app.get("/v1/devices/{device_id}/values/{tag}", response_model=TagValue, tags=["valores"],
             dependencies=[leitura])
    def get_tag_value(device_id: str, tag: str) -> TagValue:
        _lookup(store.get_device, device_id)
        val = state.value(device_id, tag)
        if val is None:
            raise HTTPException(404, f"sem valor para '{device_id}/{tag}' (tag inexistente ou desabilitada)")
        return val

    # ── histórico ─────────────────────────────────────────────────────────────
    @app.get("/v1/history", tags=["histórico"], dependencies=[leitura])
    async def get_history(
        device: str,
        tag: list[str] = Query(..., description="Repita para várias tags do mesmo dispositivo"),
        start: datetime | None = Query(None, description="ISO 8601; padrão: 1 hora antes de `end`"),
        end: datetime | None = Query(None, description="ISO 8601; padrão: agora"),
        bucket: str | None = Query(None, description="Agrega por janela: 30s, 5m, 1h, 1d. Sem isto, devolve leituras cruas"),
        agg: str = Query("avg", description="avg|min|max|sum|count|first|last (só com bucket)"),
        limit: int = Query(10_000, ge=1, le=100_000),
    ) -> dict[str, Any]:
        if history is None:
            raise HTTPException(503, "histórico não configurado (defina COLETOR_HISTORY_DSN)")
        if agg not in AGGREGATIONS:
            raise HTTPException(422, f"agg inválido; use um de {', '.join(AGGREGATIONS)}")
        try:
            bucket_s = parse_bucket(bucket) if bucket else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        _lookup(store.get_device, device)
        configs = {t.name: t for t in store.list_tags(device)}
        faltando = [t for t in tag if t not in configs]
        if faltando:
            raise HTTPException(404, f"tag(s) inexistente(s) em '{device}': {', '.join(faltando)}")

        fim = end or datetime.now(timezone.utc)
        ini = start or fim - timedelta(hours=1)
        fim, ini = (d if d.tzinfo else d.replace(tzinfo=timezone.utc) for d in (fim, ini))
        if ini >= fim:
            raise HTTPException(422, "start deve ser anterior a end")

        series = []
        try:
            for nome in tag:
                pontos, truncado = await asyncio.to_thread(
                    history.query_sync, device, nome, ini, fim, bucket_s, agg, limit)
                series.append({"tag": nome, "unit": configs[nome].unit,
                               "truncated": truncado, "points": pontos})
        except Exception as exc:
            raise HTTPException(503, f"histórico indisponível: {exc}") from exc
        return {"device": device, "start": ini.isoformat(), "end": fim.isoformat(),
                "bucket_s": bucket_s, "agg": agg if bucket_s else None, "series": series}

    # ── configuração como documento ───────────────────────────────────────────
    @app.get("/v1/config", tags=["configuração"], dependencies=[admin])
    def export_config(format: str = Query("json", pattern="^(json|yaml)$")) -> Response:
        dados = store.export_doc().model_dump(mode="json", exclude_none=True)
        if format == "yaml":
            texto = yaml.safe_dump(dados, sort_keys=False, allow_unicode=True)
            return Response(texto, media_type="application/x-yaml")
        return Response(json.dumps(dados, ensure_ascii=False, indent=2), media_type="application/json")

    @app.put("/v1/config", tags=["configuração"], dependencies=[admin])
    async def import_config(request: Request, replace: bool = False) -> dict[str, int]:
        """Corpo em YAML ou JSON (YAML ⊃ JSON). Formato: o mesmo de GET /v1/config."""
        try:
            doc = ConfigDoc.model_validate(yaml.safe_load(await request.body()))
        except yaml.YAMLError as exc:
            raise HTTPException(422, f"YAML/JSON inválido: {exc}") from exc
        except (ValidationError, ValueError) as exc:
            raise _invalid(exc) from exc
        afetados = store.import_doc(doc, replace=replace)
        await engine.reload_many(afetados)
        return {"devices": len(doc.devices), "tags": sum(len(d.tags) for d in doc.devices)}

    # ── WebSocket ─────────────────────────────────────────────────────────────
    @app.websocket("/v1/ws")
    async def ws_stream(ws: WebSocket) -> None:
        """Envia `{"type":"snapshot", ...}` ao conectar e depois um evento por mudança:
        `{"type":"value", ...}` (uma tag) e `{"type":"device", ...}` (online/offline).
        Filtros: `?device=a&device=b&tag=temp`. Chave: `?api_key=` (navegador não manda header)."""
        if _nivel(_key(ws.headers, ws.query_params)) is None:
            await ws.close(code=1008)
            return
        await ws.accept()
        devices = set(ws.query_params.getlist("device")) or None
        tags = set(ws.query_params.getlist("tag")) or None
        sub = state.bus.subscribe(devices, tags)          # assina ANTES do snapshot: não perde evento
        try:
            snap_vals = [v for v in state.values()
                         if (not devices or v.device in devices) and (not tags or v.tag in tags)]
            snap_devs = {d: s for d, s in state.statuses().items() if not devices or d in devices}
            await ws.send_json({
                "type": "snapshot",
                "devices": {d: s.model_dump(mode="json") for d, s in snap_devs.items()},
                "values": [v.model_dump(mode="json") for v in snap_vals],
            })
            recv = asyncio.create_task(ws.receive_text())     # só para notar a desconexão
            evt: asyncio.Task | None = None
            while True:
                evt = asyncio.create_task(sub.get())
                pronto, _ = await asyncio.wait({evt, recv}, return_when=asyncio.FIRST_COMPLETED)
                if evt in pronto:
                    await ws.send_json(evt.result())
                else:
                    evt.cancel()
                if recv in pronto:
                    recv.result()                             # levanta WebSocketDisconnect
                    recv = asyncio.create_task(ws.receive_text())  # ignora texto do cliente
        except WebSocketDisconnect:
            pass
        finally:
            sub.close()
            for t in (locals().get("recv"), locals().get("evt")):
                if t is not None and not t.done():
                    t.cancel()

    return app
