"""Cliente HTTP autenticado + relatório de verificações + acesso direto ao banco (só para simular o coletor e auditar invariantes)."""
from __future__ import annotations

import os
import time
import traceback
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import psycopg
import requests

API = os.getenv("SIM_API", "http://localhost:8031")
PG_HOST = os.getenv("SIM_PG_HOST", "localhost")
PG_PORT = int(os.getenv("SIM_PG_PORT", "55710"))
PG_NAME = os.getenv("SIM_PG_NAME", "pcp_sim")
USUARIO = os.getenv("SIM_USER", "sim_gestor")
SENHA = os.getenv("SIM_PASS", "Sim!Gestor2026")


def _senha_pg() -> str:
    if os.getenv("SIM_PG_PASSWORD"):
        return os.environ["SIM_PG_PASSWORD"]
    env = Path(__file__).resolve().parents[2] / ".env.v2"
    for linha in env.read_text(encoding="utf-8").splitlines():
        if linha.startswith("PG_PASSWORD="):
            return linha.split("=", 1)[1].strip()
    raise RuntimeError("Defina SIM_PG_PASSWORD")


def D(x) -> Decimal:
    return Decimal(str(x))


@dataclass
class Achado:
    cenario: str
    titulo: str
    detalhe: str
    severidade: str = "bug"      # bug | atencao | lacuna


@dataclass
class Relatorio:
    passou: int = 0
    falhou: int = 0
    achados: list[Achado] = field(default_factory=list)
    atual: str = ""
    latencias: dict[str, list[float]] = field(default_factory=dict)

    def cenario(self, nome: str) -> None:
        self.atual = nome
        print(f"\n=== {nome}")

    def ok(self, cond: bool, titulo: str, detalhe: str = "", severidade: str = "bug") -> bool:
        if cond:
            self.passou += 1
            print(f"  ok   {titulo}")
        else:
            self.falhou += 1
            print(f"  FAIL {titulo}  {detalhe}")
            self.achados.append(Achado(self.atual, titulo, detalhe, severidade))
        return cond

    def nota(self, titulo: str, detalhe: str, severidade: str = "atencao") -> None:
        print(f"  NOTA {titulo}  {detalhe}")
        self.achados.append(Achado(self.atual, titulo, detalhe, severidade))


class Resp:
    def __init__(self, r: requests.Response):
        self.status = r.status_code
        try:
            self.json = r.json()
        except Exception:
            self.json = None
        self.text = r.text

    @property
    def erro(self) -> str:
        j = self.json
        if isinstance(j, dict):
            return str(j.get("detail") or j.get("erro") or j.get("mensagem") or j)
        return self.text[:200]

    def __repr__(self):
        return f"<{self.status} {self.text[:160]}>"


class Cliente:
    def __init__(self, rel: Relatorio, usuario: str = USUARIO, senha: str = SENHA):
        self.rel = rel
        self.s = requests.Session()
        self.usuario, self.senha = usuario, senha
        self.token = None

    def login(self) -> "Cliente":
        r = self.s.post(f"{API}/api/auth/login", json={"tx_name": self.usuario, "senha": self.senha})
        r.raise_for_status()
        self.token = r.json()["token"]
        self.s.headers["Authorization"] = f"Bearer {self.token}"
        return self

    def req(self, metodo: str, caminho: str, **kw) -> Resp:
        t0 = time.perf_counter()
        try:
            r = self.s.request(metodo, API + caminho, timeout=60, **kw)
        except Exception as e:                      # noqa: BLE001
            self.rel.ok(False, f"{metodo} {caminho} sem resposta", repr(e))
            raise
        dt = (time.perf_counter() - t0) * 1000
        chave = f"{metodo} {caminho.split('?')[0]}"
        self.rel.latencias.setdefault(chave, []).append(dt)
        if r.status_code >= 500:
            self.rel.ok(False, f"HTTP {r.status_code} em {metodo} {caminho}", r.text[:300])
        return Resp(r)

    def get(self, c, **kw): return self.req("GET", c, **kw)
    def post(self, c, corpo=None, **kw): return self.req("POST", c, json=corpo if corpo is not None else {}, **kw)
    def put(self, c, corpo=None, **kw): return self.req("PUT", c, json=corpo, **kw)
    def patch(self, c, corpo=None, **kw): return self.req("PATCH", c, json=corpo, **kw)
    def delete(self, c, **kw): return self.req("DELETE", c, **kw)

    # atalhos que exigem sucesso (fase de preparação)
    def obrigar(self, r: Resp, quero=(200, 201)) -> Resp:
        if r.status not in quero:
            raise RuntimeError(f"esperava {quero}, veio {r.status}: {r.text[:300]}")
        return r


def pg():
    return psycopg.connect(host=PG_HOST, port=PG_PORT, dbname=PG_NAME, user="pcp", password=_senha_pg(), autocommit=True)


def sql(q: str, *args):
    with pg() as c, c.cursor() as cur:
        cur.execute(q, args or None)
        return cur.fetchall() if cur.description else None


def escalar(q: str, *args):
    r = sql(q, *args)
    return r[0][0] if r else None
