"""Contrato congelado da API do Coletor (PCP 2.0, Fase 0).

O MES (adaptador `src/monitoramento`), o Twin e integrações de terceiros dependem destas rotas.
Se um teste aqui quebrar, é uma quebra de contrato: versione (`/v2`) em vez de alterar `/v1`.
"""
from __future__ import annotations

from coletor.api import create_app
from coletor.settings import Settings
from coletor.store import ConfigStore

ROTAS_V1 = {
    ("DELETE", "/v1/devices/{device_id}"),
    ("DELETE", "/v1/devices/{device_id}/tags/{tag}"),
    ("GET", "/health"),
    ("GET", "/v1/config"),
    ("GET", "/v1/devices"),
    ("GET", "/v1/devices/{device_id}"),
    ("GET", "/v1/devices/{device_id}/tags"),
    ("GET", "/v1/devices/{device_id}/tags/{tag}"),
    ("GET", "/v1/devices/{device_id}/values"),
    ("GET", "/v1/devices/{device_id}/values/{tag}"),
    ("GET", "/v1/history"),
    ("GET", "/v1/values"),
    ("PATCH", "/v1/devices/{device_id}"),
    ("PATCH", "/v1/devices/{device_id}/tags/{tag}"),
    ("POST", "/v1/devices"),
    ("POST", "/v1/devices/{device_id}/tags"),
    ("POST", "/v1/devices/{device_id}/tags/{tag}/write"),
    ("PUT", "/v1/config"),
    ("WS", "/v1/ws"),
}

_DOCS = {"/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc"}


def _rotas(app) -> set[tuple[str, str]]:
    out = set()
    for r in app.routes:
        if r.path in _DOCS:
            continue
        for m in (getattr(r, "methods", None) or ["WS"]):
            if m not in ("HEAD", "OPTIONS"):
                out.add((m, r.path))
    return out


def test_tabela_de_rotas_do_coletor_nao_muda():
    app = create_app(Settings(db_path=":memory:", admin_key="a", read_key="r", _env_file=None),
                     ConfigStore(":memory:"))
    assert _rotas(app) == ROTAS_V1
