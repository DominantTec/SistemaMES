"""Cliente HTTP/WebSocket do Coletor (REST + stream). O adaptador só fala com o Coletor por aqui —
exatamente a mesma API que qualquer outro consumidor usaria."""
import httpx

from logger import logger


class ColetorClient:
    def __init__(self, url: str, api_key: str | None = None):
        self.url = url.rstrip("/")
        self.api_key = api_key or None
        self._http = httpx.AsyncClient(
            base_url=self.url, timeout=10,
            headers={"X-API-Key": self.api_key} if self.api_key else {})

    def ws_url(self) -> str:
        base = self.url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        return f"{base}/v1/ws" + (f"?api_key={self.api_key}" if self.api_key else "")

    async def health(self) -> dict:
        r = await self._http.get("/health")
        r.raise_for_status()
        return r.json()

    async def config(self) -> dict:
        r = await self._http.get("/v1/config")
        r.raise_for_status()
        return r.json()

    async def put_config(self, devices: list[dict]) -> None:
        r = await self._http.put("/v1/config", json={"version": 1, "devices": devices})
        if r.status_code >= 400:
            raise RuntimeError(f"coletor recusou a configuração ({r.status_code}): {r.text[:500]}")

    async def delete_device(self, device_id: str) -> None:
        r = await self._http.delete(f"/v1/devices/{device_id}")
        if r.status_code not in (204, 404):
            r.raise_for_status()

    async def values(self, tags: list[str]) -> list[dict]:
        r = await self._http.get("/v1/values", params={"tag": tags})
        r.raise_for_status()
        return r.json()

    async def write(self, device: str, tag: str, value) -> bool:
        """True se o CLP aceitou. Falha é esperada (dispositivo offline) — não levanta."""
        try:
            r = await self._http.post(f"/v1/devices/{device}/tags/{tag}/write", json={"value": value})
        except httpx.HTTPError as exc:
            logger.warning("escrita %s/%s: coletor inalcançável (%s)", device, tag, exc)
            return False
        if r.status_code != 200:
            logger.warning("escrita %s/%s=%r recusada (%s): %s", device, tag, value,
                           r.status_code, r.text[:200])
            return False
        return True

    async def close(self) -> None:
        await self._http.aclose()
