"""Fase 4 — importador: cadastro do MES (tb_ihm / tb_registrador) -> configuração do Coletor.

O cadastro continua no MES (é o que a tela de Configurações edita); o Coletor recebe uma
*cópia derivada* dele. Cada máquina vira um dispositivo `ihm-{id_ihm}` e cada registrador
uma tag. Os ids do MES viajam nos `labels` (`id_ihm`, `id_registrador`), que é como a
ingestão sabe em qual linha de tb_log_registrador gravar cada valor.

Uso manual (imprime o YAML, sem tocar no Coletor):
    python -m importador --ihms 3008,8 [--poll-ms 500] > coletor.yaml
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata

import yaml

# Registradores em que o MES ESCREVE no CLP (meta, turno, comando); o resto é só leitura.
REGISTRADORES_ESCRITA = {"meta", "turno_ativo", "turno_id", "turno_nome", "comando"}

ORIGEM = "mes"
POLL_MS_PADRAO = 500


def slug(texto: str) -> str:
    """'modelo_peça' -> 'modelo_peca'. Tudo que o coletor aceita em nome de tag."""
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9_.-]+", "_", s).strip("_.-")
    s = re.sub(r"_+", "_", s)
    if not s:
        s = "reg"
    if not s[0].isalnum():
        s = "r" + s
    return s[:63]


def tag_de_registrador(reg: dict, usados: set, escrita: set = REGISTRADORES_ESCRITA) -> dict:
    """Uma linha de tb_registrador -> tag do coletor.

    Mesma decodificação do coletor antigo: 1 word = inteiro SEM sinal, 2 words = REAL de 32 bits
    (word baixa primeiro), mais de 2 = texto ASCII; `nu_divisor` vira `scale = 1/divisor`."""
    descricao = reg.get("tx_descricao") or f"reg_{reg['id_registrador']}"
    nome = slug(descricao)
    if nome in usados:
        nome = f"{nome[:55]}_{reg['id_registrador']}"
    usados.add(nome)

    words = int(reg.get("nu_qtd_words") or 1)
    divisor = float(reg.get("nu_divisor") or 1) or 1.0
    tag = {"name": nome, "address": int(reg["nu_endereco"])}
    if words == 2:
        tag["datatype"] = "f32"
    elif words > 2:
        tag["datatype"] = "string"
        tag["length"] = words
    if divisor != 1.0 and words <= 2:
        tag["scale"] = 1.0 / divisor
    if words <= 2 and (divisor != 1.0 or words == 2):
        tag["decimals"] = 4                       # o coletor antigo arredondava em 4 casas
    if descricao.strip().lower() in escrita:
        tag["access"] = "rw"
    tag["description"] = descricao
    tag["labels"] = {"id_registrador": str(reg["id_registrador"])}
    return tag


def device_de_ihm(ihm: dict, regs: list[dict], poll_ms: int = POLL_MS_PADRAO) -> tuple[dict, dict]:
    """Devolve (dispositivo, mapa) — `mapa` é {nome_da_tag: id_registrador}."""
    usados: set = set()
    tags, mapa = [], {}
    for reg in sorted(regs, key=lambda r: (int(r["id_registrador"]))):
        tag = tag_de_registrador(reg, usados)
        tags.append(tag)
        mapa[tag["name"]] = int(reg["id_registrador"])

    dev = {
        "id": f"ihm-{ihm['id_ihm']}",
        "name": ihm.get("tx_name"),
        "host": str(ihm["tx_ip_address"]).strip(),
        "port": int(ihm["tx_port_number"]),
        "poll_interval_ms": poll_ms,
        "labels": {"origem": ORIGEM, "id_ihm": str(ihm["id_ihm"])},
        "tags": tags,
    }
    if ihm.get("tx_tipo_maquina"):
        dev["labels"]["tipo_maquina"] = str(ihm["tx_tipo_maquina"])
    if ihm.get("id_linha_producao") is not None:
        dev["labels"]["id_linha"] = str(ihm["id_linha_producao"])
    # Impressão digital do conteúdo: é o que permite ao sincronizador só reenviar (e reiniciar
    # a conexão do CLP) quando o cadastro no MES realmente mudou.
    canon = json.dumps(dev, sort_keys=True, ensure_ascii=False)
    dev["labels"]["config_hash"] = hashlib.sha1(canon.encode()).hexdigest()[:16]
    return dev, mapa


def ler_cadastro(conn_db, ids: list[int] | None) -> tuple[list[dict], dict[int, list[dict]]]:
    """Lê tb_ihm e tb_registrador. `ids=None` traz todas as máquinas."""
    cur = conn_db.cursor()
    filtro, params = "", []
    if ids is not None:
        if not ids:
            return [], {}
        filtro = f" WHERE id_ihm IN ({','.join('?' * len(ids))})"
        params = list(ids)
    cur.execute("SELECT id_ihm, tx_ip_address, tx_port_number, tx_name, tx_tipo_maquina, "
                f"id_linha_producao FROM tb_ihm{filtro} ORDER BY id_ihm", params)
    cols = [c[0] for c in cur.description]
    ihms = [dict(zip(cols, r)) for r in cur.fetchall()]
    if not ihms:
        return [], {}
    marcadores = ",".join("?" * len(ihms))
    cur.execute("SELECT id_registrador, id_ihm, nu_endereco, tx_descricao, nu_qtd_words, nu_divisor "
                f"FROM tb_registrador WHERE id_ihm IN ({marcadores}) ORDER BY id_registrador",
                [i["id_ihm"] for i in ihms])
    cols = [c[0] for c in cur.description]
    regs: dict[int, list[dict]] = {}
    for r in cur.fetchall():
        d = dict(zip(cols, r))
        regs.setdefault(int(d["id_ihm"]), []).append(d)
    return ihms, regs


def montar_config(conn_db, ids: list[int] | None, poll_ms: int = POLL_MS_PADRAO
                  ) -> tuple[list[dict], dict[str, dict]]:
    """Devolve (dispositivos, mapa) — `mapa[device_id] = {"id_ihm": int, "tags": {tag: id_registrador}}`."""
    ihms, regs = ler_cadastro(conn_db, ids)
    devices, mapa = [], {}
    for ihm in ihms:
        rs = regs.get(int(ihm["id_ihm"]), [])
        if not rs or not ihm.get("tx_ip_address") or not ihm.get("tx_port_number"):
            continue                                    # sem registradores/endereço não há o que coletar
        dev, tags = device_de_ihm(ihm, rs, poll_ms)
        devices.append(dev)
        mapa[dev["id"]] = {"id_ihm": int(ihm["id_ihm"]), "tags": tags}
    return devices, mapa


def parse_ids(texto: str | None) -> list[int] | None:
    """'3008,8' -> [3008, 8]; '*' ou 'all' -> None (todas); vazio -> []."""
    if texto is None:
        return []
    texto = texto.strip()
    if texto in ("*", "all", "todas"):
        return None
    return [int(x) for x in texto.split(",") if x.strip()]


def main() -> None:
    from database import get_connection_db          # só na linha de comando

    ap = argparse.ArgumentParser(description="Exporta o cadastro do MES como config do Coletor (YAML)")
    ap.add_argument("--ihms", default=os.getenv("IHMS"), help="ids separados por vírgula, ou '*'")
    ap.add_argument("--poll-ms", type=int, default=POLL_MS_PADRAO)
    args = ap.parse_args()

    conn = get_connection_db()
    if conn is None:
        sys.exit("sem conexão com o banco (Postgres)")
    devices, _ = montar_config(conn, parse_ids(args.ihms), args.poll_ms)
    yaml.safe_dump({"version": 1, "devices": devices}, sys.stdout, sort_keys=False, allow_unicode=True)


if __name__ == "__main__":
    main()
