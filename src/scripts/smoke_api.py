"""Smoke de todos os GET da API (a partir do OpenAPI): loga, chama cada rota com ids de exemplo e
lista status/latência. Serve para provar que um backend novo (ex.: Postgres) responde como o antigo.

    python scripts/smoke_api.py --base http://localhost:8300 --user Bruno --senha '...' [--ids 1] [--json out.json]

Saída `--json`: {rota: {status, ms, corpo}} — dois arquivos (um por backend) alimentam `comparar_respostas.py`.
"""
from __future__ import annotations

import argparse
import json
import re
import time

import httpx

# Rotas que mudam o mundo ou são pesadas/streaming demais para smoke.
IGNORAR = re.compile(r"/ws\b|/ws/|/docs|/openapi|/redoc")


def rodar(base: str, user: str, senha: str, ids: dict[str, str], so: str | None = None) -> dict:
    c = httpx.Client(base_url=base, timeout=60)
    r = c.post("/api/auth/login", json={"tx_name": user, "senha": senha})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['token']}"
    paths = c.get("/openapi.json").json()["paths"]
    saida = {}
    for path, ops in sorted(paths.items()):
        if "get" not in ops or IGNORAR.search(path) or (so and so not in path):
            continue
        url = re.sub(r"\{(\w+)\}", lambda m: ids.get(m.group(1), "1"), path)
        t0 = time.perf_counter()
        try:
            resp = c.get(url)
            ms = round((time.perf_counter() - t0) * 1000)
            try:
                corpo = resp.json()
            except Exception:  # noqa: BLE001
                corpo = resp.text[:200]
            saida[path] = {"url": url, "status": resp.status_code, "ms": ms, "corpo": corpo}
        except Exception as e:  # noqa: BLE001
            saida[path] = {"url": url, "status": "ERRO", "ms": 0, "corpo": str(e)[:200]}
    return saida


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--senha", required=True)
    ap.add_argument("--ids", default="1", help="valor usado para {machine_id}/{line_id}/… (padrão 1)")
    ap.add_argument("--so", help="só rotas que contenham este texto")
    ap.add_argument("--json")
    a = ap.parse_args()
    res = rodar(a.base, a.user, a.senha, {"machine_id": a.ids, "line_id": a.ids, "id": a.ids}, a.so)
    for p, v in res.items():
        marca = "OK " if v["status"] == 200 else "!!!"
        print(f"{marca} {v['status']!s:>5} {v['ms']:>6} ms  {p}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1, default=str)
