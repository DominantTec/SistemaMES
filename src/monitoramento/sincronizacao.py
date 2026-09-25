"""MES -> Coletor.

Duas coisas, ambas fora do Coletor (ele não conhece MES):

1. `sincronizar_config`: mantém a configuração do Coletor igual ao cadastro do MES
   (tb_ihm/tb_registrador). Editou uma máquina na tela de Configurações? Em até
   CONFIG_SYNC_S ela aparece (ou muda) no Coletor, sem reiniciar nada.

2. `SaidaMES`: o sentido inverso da coleta — o MES manda ordens ao CLP pela API de escrita do
   Coletor (antes o coletor consultava as tabelas do MES por conta própria):
     * meta   — última meta definida no MES (>0) vai para o registrador `meta`;
     * turno  — turno em andamento da linha (turno_ativo/turno_id/turno_nome), só quando muda.
"""
import asyncio

from coletor_client import ColetorClient
from database import Bancos
from importador import ORIGEM
from logger import logger

SAIDA_S = 2.0


async def sincronizar_config(cliente: ColetorClient, devices: list[dict]) -> dict:
    """Envia ao Coletor só o que mudou (compara pelo `config_hash`) e remove o que saiu do MES.
    Só mexe em dispositivos com label origem=mes — o que foi cadastrado direto no Coletor fica."""
    atual = await cliente.config()
    existentes = {d["id"]: d for d in atual.get("devices", [])
                  if d.get("labels", {}).get("origem") == ORIGEM}
    novos = {d["id"]: d for d in devices}
    mudaram = [d for i, d in novos.items()
               if existentes.get(i, {}).get("labels", {}).get("config_hash") != d["labels"]["config_hash"]]
    sairam = [i for i in existentes if i not in novos]
    if mudaram:
        await cliente.put_config(mudaram)
    for i in sairam:
        await cliente.delete_device(i)
    if mudaram or sairam:
        logger.info("config sincronizada com o Coletor: %d enviados (%s), %d removidos",
                    len(mudaram), ", ".join(d["id"] for d in mudaram), len(sairam))
    return {"enviados": len(mudaram), "removidos": len(sairam)}


# ── decisões (puras, testáveis sem banco) ─────────────────────────────────────

def decidir_meta(valor_no_clp, meta_mes) -> int | None:
    """Meta a escrever no CLP, ou None se já está igual/não há meta definida."""
    if meta_mes is None or valor_no_clp is None:
        return None
    return int(meta_mes) if int(meta_mes) != int(valor_no_clp) else None


def decidir_turno(turno_ativo_no_clp, turno: tuple | None, tags: set[str]) -> list[tuple[str, object]]:
    """Escritas do turno, NA ORDEM. `turno` = (id_ocorrencia, nome) do turno em andamento, ou None.

    Nome e id vão ANTES do bit: quando o CLP vê a borda de subida de `turno_ativo`, o resto da
    ordem já está lá. Só escreve quando o bit muda — gravar todo ciclo faria o CLP ver bordas
    onde não houve mudança."""
    ativo = 1 if turno else 0
    if turno_ativo_no_clp is None or int(turno_ativo_no_clp) == ativo:
        return []
    turno_id, nome = (int(turno[0]), str(turno[1] or "")) if turno else (0, "")
    escritas: list[tuple[str, object]] = []
    if ativo and "turno_nome" in tags:
        escritas.append(("turno_nome", nome))
    if "turno_id" in tags:
        escritas.append(("turno_id", turno_id))
    escritas.append(("turno_ativo", ativo))
    return escritas


class SaidaMES:
    def __init__(self, cliente: ColetorClient):
        self.cliente = cliente
        self.mapa: dict[str, dict] = {}

    def definir_mapa(self, mapa: dict[str, dict]) -> None:
        self.mapa = mapa

    def _planejar(self, bancos: Bancos, atual: dict) -> list[tuple[str, str, object]]:
        escritas: list[tuple[str, str, object]] = []
        for dev, m in self.mapa.items():
            tags = m["tags"]
            if "meta" in tags and (dev, "meta") in atual:
                meta_mes = self._ultima_meta(bancos, m["id_ihm"], tags["meta"])
                nova = decidir_meta(atual[(dev, "meta")], meta_mes)
                if nova is not None:
                    escritas.append((dev, "meta", nova))
                    logger.info("%s: meta do MES enviada ao CLP (%s -> %s)", dev, atual[(dev, "meta")], nova)
            if "turno_ativo" in tags and (dev, "turno_ativo") in atual:
                turno = self._turno_em_andamento(bancos, m["id_ihm"])
                for tag, valor in decidir_turno(atual[(dev, "turno_ativo")], turno, set(tags)):
                    escritas.append((dev, tag, valor))
        return escritas

    @staticmethod
    def _ultima_meta(bancos: Bancos, id_ihm: int, id_reg: int):
        with bancos.ts().cursor() as cur:
            cur.execute("SELECT nu_valor_bruto FROM tb_log_registrador "
                        "WHERE id_ihm = %s AND id_registrador = %s AND nu_valor_bruto > 0 "
                        "ORDER BY dt_created_at DESC LIMIT 1", (id_ihm, id_reg))
            row = cur.fetchone()
        return row[0] if row else None

    @staticmethod
    def _turno_em_andamento(bancos: Bancos, id_ihm: int):
        cur = bancos.db().cursor()
        # FETCH FIRST é SQL padrão: vale no SQL Server (com OFFSET) e no Postgres.
        cur.execute("SELECT o.id_ocorrencia, o.tx_nome FROM tb_turno_ocorrencia o "
                    "JOIN tb_ihm i ON i.id_linha_producao = o.id_linha_producao "
                    "WHERE i.id_ihm = ? AND o.tx_status = 'em_andamento' "
                    "ORDER BY o.dt_real_inicio DESC OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY", id_ihm)
        row = cur.fetchone()
        return (row[0], row[1]) if row else None

    async def rodar(self) -> None:
        bancos = Bancos()
        while True:
            await asyncio.sleep(SAIDA_S)
            if not self.mapa:
                continue
            try:
                valores = await self.cliente.values(["meta", "turno_ativo"])
                atual = {(v["device"], v["tag"]): v["value"] for v in valores if v["quality"] == "good"}
                escritas = await asyncio.to_thread(self._planejar, bancos, atual)
            except Exception as exc:
                bancos.fechar()
                logger.warning("saída MES->CLP: falha ao planejar (%s)", exc)
                continue
            for dev, tag, valor in escritas:
                if not await self.cliente.write(dev, tag, valor):
                    break                          # dispositivo offline etc.: retoma no próximo ciclo
