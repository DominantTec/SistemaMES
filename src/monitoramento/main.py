"""Adaptador MES <-> Coletor.

A coleta em si (Modbus, reconexão, leitura em blocos) agora é do serviço `coletor/`. Este
processo é o "cliente MES" dele:

    Coletor --(WebSocket)--> ingestao.Ingestor  --> tb_log_registrador (TimescaleDB)
    MES DB  --(tb_ihm/tb_registrador)--> sincronizar_config --> Coletor (dispositivos e tags)
    MES DB  --(meta, turno)--> SaidaMES --(POST /write)--> Coletor --> CLP

Variáveis: COLETOR_URL, COLETOR_ADMIN_KEY, IHMS (ids separados por vírgula, ou '*'),
COLETOR_POLL_MS, CONFIG_SYNC_S, além das do banco (DB_*, TS_DB_*).
"""
import asyncio
import os

from coletor_client import ColetorClient
from database import Bancos, esperar_tabela_telemetria
from importador import POLL_MS_PADRAO, montar_config, parse_ids
from ingestao import Ingestor
from logger import logger
from sincronizacao import SaidaMES, sincronizar_config

CONFIG_SYNC_S = float(os.getenv("CONFIG_SYNC_S", "60"))


async def esperar_coletor(cliente: ColetorClient) -> None:
    while True:
        try:
            await cliente.health()
            return
        except Exception as exc:
            logger.info("aguardando o Coletor em %s (%s)", cliente.url, exc)
            await asyncio.sleep(3)


async def ciclo_config(cliente, ids, poll_ms, ingestor, saida) -> None:
    bancos = Bancos()
    while True:
        try:
            devices, mapa = await asyncio.to_thread(montar_config, bancos.db(), ids, poll_ms)
            await sincronizar_config(cliente, devices)
            ingestor.definir_mapa(mapa)
            saida.definir_mapa(mapa)
        except Exception as exc:
            bancos.descartar_db()
            logger.warning("sincronização de configuração falhou: %s", exc)
            await asyncio.sleep(5)
            continue
        await asyncio.sleep(CONFIG_SYNC_S)


async def main() -> None:
    ids = parse_ids(os.getenv("IHMS"))
    poll_ms = int(os.getenv("COLETOR_POLL_MS", POLL_MS_PADRAO))
    cliente = ColetorClient(os.getenv("COLETOR_URL", "http://coletor:8100"), os.getenv("COLETOR_ADMIN_KEY"))
    logger.info("adaptador MES<->Coletor iniciando (IHMS=%s)", os.getenv("IHMS"))

    await esperar_coletor(cliente)

    def _aguardar_tabela() -> bool:
        bancos = Bancos()
        try:
            return esperar_tabela_telemetria(bancos.ts())
        finally:
            bancos.fechar()

    if not await asyncio.to_thread(_aguardar_tabela):
        raise SystemExit("tb_log_registrador não existe na telemetria (a API cria ao subir)")

    ingestor, saida = Ingestor(cliente), SaidaMES(cliente)
    await asyncio.gather(
        ciclo_config(cliente, ids, poll_ms, ingestor, saida),
        ingestor.rodar_ws(),
        ingestor.rodar_flush(),
        saida.rodar(),
    )


if __name__ == "__main__":
    asyncio.run(main())
