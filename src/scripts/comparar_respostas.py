"""Compara dois JSONs gerados por `cenario_paridade.py` (backend A × backend B) e lista as diferenças.

    python scripts/comparar_respostas.py legado.json pg.json [--tol 0.02]

Regras: números comparam com tolerância relativa; chaves de tempo/latência e strings ISO de data/hora são
ignoradas (o "agora" difere entre as duas rodadas); listas comparam posição a posição.
"""
from __future__ import annotations

import json
import re
import sys

IGNORAR_CHAVES = re.compile(r"(^ms$|^now$|^agora$|timestamp|_em$|^dt_|^data|hora|ultima_atualizacao|gerado|duracao|tempo_|minutos|^t$|^ts$|^x$)", re.I)
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")


def diff(a, b, caminho="", tol=0.02, out=None):
    out = out if out is not None else []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if IGNORAR_CHAVES.search(str(k)):
                continue
            if k not in a:
                out.append((f"{caminho}.{k}", "<ausente no A>", b[k]))
            elif k not in b:
                out.append((f"{caminho}.{k}", a[k], "<ausente no B>"))
            else:
                diff(a[k], b[k], f"{caminho}.{k}", tol, out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append((f"{caminho}[len]", len(a), len(b)))
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{caminho}[{i}]", tol, out)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        if abs(a - b) > tol * max(1.0, abs(a), abs(b)):
            out.append((caminho, a, b))
    elif isinstance(a, str) and isinstance(b, str) and ISO.match(a) and ISO.match(b):
        pass
    elif a != b:
        out.append((caminho, a, b))
    return out


if __name__ == "__main__":
    A = json.load(open(sys.argv[1], encoding="utf-8"))
    B = json.load(open(sys.argv[2], encoding="utf-8"))
    tol = float(sys.argv[sys.argv.index("--tol") + 1]) if "--tol" in sys.argv else 0.02
    total = 0
    for grupo in ("passos", "smoke"):
        for k in sorted(set(A[grupo]) | set(B[grupo])):
            if k not in A[grupo] or k not in B[grupo]:
                print(f"[{grupo}] {k}: só em um dos lados"); total += 1; continue
            a, b = A[grupo][k], B[grupo][k]
            d = diff({"status": a["status"], "corpo": a["corpo"]}, {"status": b["status"], "corpo": b["corpo"]}, tol=tol)
            if d:
                total += 1
                print(f"\n[{grupo}] {k}  ({a.get('url')})  — {len(d)} diferença(s)")
                for c, x, y in d[:6]:
                    print(f"    {c}\n        A: {str(x)[:110]}\n        B: {str(y)[:110]}")
    print(f"\n=== {total} rotas/passos com diferença ===")
