"""Captura telas do frontend em Chrome headless via DevTools Protocol (sem a extensão): autentica com o token do usuário
informado, abre cada rota, espera renderizar, salva PNG e lista erros de console/JS.

    python scripts/captura_telas.py --front http://localhost:3010 --api http://localhost:8021 --user demo --senha '...' --saida telas/
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx
import websockets

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
ROTAS = ["/", "/cadastros", "/estoque", "/vendas", "/compras", "/planejamento", "/ia"]


async def main(front, api, user, senha, saida, rotas, largura, altura, debug_js=None):
    token = httpx.post(f"{api}/api/auth/login", json={"tx_name": user, "senha": senha}).json()["token"]
    Path(saida).mkdir(parents=True, exist_ok=True)
    perfil = tempfile.mkdtemp()
    proc = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={perfil}", "--no-first-run",
                             "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
                             "--disable-features=CalculateNativeWinOcclusion",
                             f"--window-size={largura},{altura}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                alvos = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
                break
            except Exception:
                time.sleep(0.5)
        ws_url = next(t["webSocketDebuggerUrl"] for t in alvos if t["type"] == "page")
        async with websockets.connect(ws_url, max_size=50_000_000) as ws:
            n = 0
            erros: list[str] = []

            async def cmd(metodo, **params):
                nonlocal n
                n += 1
                await ws.send(json.dumps({"id": n, "method": metodo, "params": params}))
                while True:
                    m = json.loads(await ws.recv())
                    if m.get("method") == "Network.responseReceived":
                        r_ = m["params"]["response"]
                        if "/api/" in r_["url"] and (r_["status"] >= 400 or "gantt" in r_["url"]):
                            erros.append(f"HTTP {r_['status']} {r_['url'][-70:]}")
                    if m.get("method") == "Runtime.exceptionThrown":
                        erros.append(m["params"]["exceptionDetails"].get("exception", {}).get("description", "exceção")[:300])
                    elif m.get("method") == "Runtime.consoleAPICalled" and m["params"]["type"] == "error":
                        erros.append(" ".join(str(a.get("value", a.get("description", ""))) for a in m["params"]["args"])[:300])
                    if m.get("id") == n:
                        return m.get("result", {})

            await cmd("Page.enable")
            await cmd("Runtime.enable")
            await cmd("Network.enable")
            await cmd("Emulation.setDeviceMetricsOverride", width=largura, height=altura, deviceScaleFactor=1, mobile=False)
            await cmd("Page.navigate", url=f"{front}/login")
            await asyncio.sleep(2)
            await cmd("Runtime.evaluate", expression=f"localStorage.setItem('pcp_token', {json.dumps(token)})")
            for item in rotas:
                rota, _, clicar = item.partition("::")            # "/planejamento::MRP" = abre a rota e clica no botão/aba com esse texto
                erros.clear()
                await cmd("Page.navigate", url=f"{front}{rota}")
                await asyncio.sleep(7)
                if clicar:
                    js = ("(() => { const t = %s; const el = [...document.querySelectorAll('button,a')].find(e => e.innerText.trim() === t); "
                          "if (el) { el.click(); return true } return false })()") % json.dumps(clicar)
                    await cmd("Runtime.evaluate", expression=js)
                    await asyncio.sleep(2.5)
                kpi = (await cmd("Runtime.evaluate", expression="document.querySelectorAll('.kpi-v').length + ':' + [...document.querySelectorAll('.kpi-v')].map(e => e.innerText).join(',')", returnByValue=True))["result"].get("value")
                print("   KPIs no DOM antes do print:", kpi)
                await cmd("Page.bringToFront")
                for tp in ("mousePressed", "mouseReleased"):     # um clique em área vazia força o Chrome headless a produzir um quadro novo
                    await cmd("Input.dispatchMouseEvent", type=tp, x=1420, y=880, button="left", clickCount=1)      # força um novo quadro (headless às vezes serve o quadro antigo)
                await asyncio.sleep(0.8)
                await cmd("Runtime.evaluate", expression="new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))", awaitPromise=True)
                shot = await cmd("Page.captureScreenshot", format="png", fromSurface=True)
                nome = ("inicio" if rota == "/" else rota.strip("/").replace("/", "_")) + (("_" + clicar.lower().replace(" ", "_").replace("?", "").replace(".", "")) if clicar else "") + ".png"
                (Path(saida) / nome).write_bytes(base64.b64decode(shot["data"]))
                txt = (await cmd("Runtime.evaluate", expression="document.body.innerText.slice(0,160).replace(/\\n/g,' | ')"))["result"].get("value")
                if debug_js:
                    r_ = await cmd("Runtime.evaluate", expression=debug_js, awaitPromise=True, returnByValue=True)
                    print("   JS:", r_.get("result", {}).get("value"))
                print(f"{rota:14s} {nome:18s} erros={len(erros)}  {txt!r}")
                for e in erros[:3]:
                    print("    !", e)
    finally:
        proc.terminate()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--front", default="http://localhost:3010")
    ap.add_argument("--api", default="http://localhost:8021")
    ap.add_argument("--user", required=True)
    ap.add_argument("--senha", required=True)
    ap.add_argument("--saida", default="telas")
    ap.add_argument("--rotas", nargs="*", default=ROTAS)
    ap.add_argument("--largura", type=int, default=1440)
    ap.add_argument("--altura", type=int, default=900)
    ap.add_argument("--js", help="expressão JS avaliada em cada rota (debug)")
    a = ap.parse_args()
    asyncio.run(main(a.front, a.api, a.user, a.senha, a.saida, a.rotas, a.largura, a.altura, a.js))
