import sys
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))                       # src/monitoramento
sys.path.insert(0, str(AQUI.parent.parent.parent / "coletor"))   # contrato: modelos do coletor

from coletor.models import ConfigDoc, DataType           # noqa: E402
from importador import device_de_ihm, parse_ids, slug     # noqa: E402
from ingestao import Ingestor                             # noqa: E402
from sincronizacao import decidir_meta, decidir_turno     # noqa: E402

IHM = {"id_ihm": 3008, "tx_ip_address": "host.docker.internal", "tx_port_number": "5033",
       "tx_name": "Extrusora Bausano", "tx_tipo_maquina": "Extrusora Bausano", "id_linha_producao": 7}


def reg(i, addr, desc, words=1, div=1):
    return {"id_registrador": i, "nu_endereco": addr, "tx_descricao": desc,
            "nu_qtd_words": words, "nu_divisor": div}


# ── importador ────────────────────────────────────────────────────────────────

def test_slug():
    assert slug("modelo_peça") == "modelo_peca"
    assert slug("Zona 1 PV (°C)") == "zona_1_pv_c"
    assert slug("") == "reg" and slug("___") == "reg"
    assert slug("-x").startswith("x")


def test_parse_ids():
    assert parse_ids("3008, 8") == [3008, 8]
    assert parse_ids("*") is None and parse_ids("all") is None
    assert parse_ids(None) == [] and parse_ids("") == []


def test_device_de_ihm_mapeia_como_o_coletor_antigo_lia():
    regs = [reg(10, 0, "status_maquina"), reg(11, 1, "forca", div=10),
            reg(12, 2, "pressao", words=2), reg(13, 6, "meta"),
            reg(14, 20, "turno_nome", words=6), reg(15, 7, "modelo_peça")]
    dev, mapa = device_de_ihm(IHM, regs, poll_ms=500)
    assert dev["id"] == "ihm-3008" and dev["host"] == "host.docker.internal" and dev["port"] == 5033
    assert dev["labels"]["origem"] == "mes" and dev["labels"]["id_ihm"] == "3008"
    assert dev["labels"]["id_linha"] == "7" and dev["labels"]["config_hash"]
    por_nome = {t["name"]: t for t in dev["tags"]}
    assert mapa == {"status_maquina": 10, "forca": 11, "pressao": 12, "meta": 13,
                    "turno_nome": 14, "modelo_peca": 15}
    assert "datatype" not in por_nome["status_maquina"]                    # u16 sem sinal = padrão
    assert por_nome["forca"]["scale"] == pytest.approx(0.1) and por_nome["forca"]["decimals"] == 4
    assert por_nome["pressao"]["datatype"] == "f32" and por_nome["pressao"]["decimals"] == 4
    assert por_nome["turno_nome"]["datatype"] == "string" and por_nome["turno_nome"]["length"] == 6
    assert por_nome["meta"]["access"] == "rw" and por_nome["turno_nome"]["access"] == "rw"
    assert "access" not in por_nome["forca"]
    assert por_nome["modelo_peca"]["description"] == "modelo_peça"          # nome original preservado


def test_saida_do_importador_e_valida_para_o_coletor():
    """O contrato entre os dois lados: o que o importador gera, o modelo do coletor aceita."""
    regs = [reg(i, i, f"Registrador {i}") for i in range(1, 30)] + [reg(90, 90, "Registrador 1")]
    dev, _ = device_de_ihm(IHM, regs)
    doc = ConfigDoc.model_validate({"version": 1, "devices": [dev]})
    tags = {t.name: t for t in doc.devices[0].tags}
    assert len(tags) == 30                                                  # nomes repetidos não colidem
    assert tags["registrador_1_90"].labels["id_registrador"] == "90"
    assert DataType.u16 == tags["registrador_2"].datatype


def test_hash_muda_so_quando_o_cadastro_muda():
    regs = [reg(1, 0, "a"), reg(2, 1, "b")]
    h1 = device_de_ihm(IHM, regs)[0]["labels"]["config_hash"]
    assert device_de_ihm(IHM, regs)[0]["labels"]["config_hash"] == h1
    assert device_de_ihm(IHM, regs + [reg(3, 2, "c")])[0]["labels"]["config_hash"] != h1
    assert device_de_ihm({**IHM, "tx_ip_address": "10.0.0.9"}, regs)[0]["labels"]["config_hash"] != h1


# ── ingestão ──────────────────────────────────────────────────────────────────

def ingestor():
    ing = Ingestor(cliente=None)
    ing.definir_mapa({"ihm-1": {"id_ihm": 1, "tags": {"status": 100, "prod": 101, "nome": 102}}})
    ing.aplicar_snapshot({
        "type": "snapshot", "devices": {"ihm-1": {"state": "online"}},
        "values": [
            {"device": "ihm-1", "tag": "status", "value": 49, "quality": "good"},
            {"device": "ihm-1", "tag": "prod", "value": 10, "quality": "good"},
            {"device": "ihm-1", "tag": "nome", "value": "Turno A", "quality": "good"}]})
    return ing


def ev(tag, value, quality="good"):
    return {"type": "value", "device": "ihm-1", "tag": tag, "value": value, "quality": quality}


def test_grava_snapshot_completo_so_com_numeros():
    ing = ingestor()
    lote = ing.lote("ihm-1")
    assert lote == {100: 49.0, 101: 10.0}                    # texto (nome do turno) fica de fora
    ing.confirmar("ihm-1", lote)


def test_mudanca_de_um_registrador_regrava_todos():
    ing = ingestor()
    ing.confirmar("ihm-1", ing.lote("ihm-1"))
    ing.aplicar_evento(ev("prod", 11))
    assert ing.lote("ihm-1") == {100: 49.0, 101: 11.0}        # snapshot completo, não só o que mudou


def test_snapshot_igual_nao_grava_de_novo_heartbeat():
    ing = ingestor()
    ing.confirmar("ihm-1", ing.lote("ihm-1"))
    ing.aplicar_evento(ev("prod", 10))                        # heartbeat do coletor: mesmo valor
    assert ing.lote("ihm-1") is None


def test_tag_ruim_nao_derruba_o_lote():
    ing = ingestor()
    ing.confirmar("ihm-1", ing.lote("ihm-1"))
    ing.aplicar_evento(ev("prod", None, "bad"))
    ing.aplicar_evento(ev("status", 0))
    assert ing.lote("ihm-1") == {100: 0.0}                    # grava o que está bom (antes: falha total)


def test_maquina_offline_nao_grava_e_ao_voltar_regrava():
    ing = ingestor()
    ing.confirmar("ihm-1", ing.lote("ihm-1"))
    ing.aplicar_evento({"type": "device", "device": "ihm-1", "state": "offline"})
    assert ing.lote("ihm-1") is None
    ing.aplicar_evento({"type": "device", "device": "ihm-1", "state": "online"})
    ing.aplicar_evento(ev("status", 52))
    assert ing.lote("ihm-1") == {100: 52.0, 101: 10.0}


def test_falha_de_gravacao_nao_perde_o_pendente():
    ing = ingestor()
    assert ing.lote("ihm-1") is not None                      # tentou; não chamou confirmar()
    ing._sujos.add("ihm-1")                                   # o loop devolve ao estado sujo na falha
    assert ing.lote("ihm-1") is not None


def test_mapa_atrasado_mantem_pendente():
    ing = Ingestor(cliente=None)
    ing.aplicar_snapshot({"devices": {"ihm-1": {"state": "online"}},
                          "values": [{"device": "ihm-1", "tag": "status", "value": 1, "quality": "good"}]})
    assert ing.lote("ihm-1") is None                          # ainda sem mapa...
    ing.definir_mapa({"ihm-1": {"id_ihm": 1, "tags": {"status": 100}}})
    assert ing.lote("ihm-1") == {100: 1.0}                    # ...e quando chega, não foi perdido


def test_bool_e_arredondamento():
    ing = ingestor()
    ing.aplicar_evento(ev("prod", 12.345678))
    ing.aplicar_evento(ev("status", True))
    assert ing.lote("ihm-1") == {100: 1.0, 101: 12.3457}


# ── saída MES -> CLP ──────────────────────────────────────────────────────────

def test_decidir_meta():
    assert decidir_meta(500, 800) == 800
    assert decidir_meta(800, 800) is None
    assert decidir_meta(500, None) is None and decidir_meta(None, 800) is None
    assert decidir_meta(500.0, 800.0) == 800


TAGS = {"turno_ativo", "turno_id", "turno_nome"}


def test_turno_inicia_escrevendo_nome_e_id_antes_do_bit():
    assert decidir_turno(0, (42, "Turno A"), TAGS) == [
        ("turno_nome", "Turno A"), ("turno_id", 42), ("turno_ativo", 1)]


def test_turno_finaliza_zera_id_e_bit():
    assert decidir_turno(1, None, TAGS) == [("turno_id", 0), ("turno_ativo", 0)]


def test_turno_sem_mudanca_nao_escreve():
    assert decidir_turno(1, (42, "Turno A"), TAGS) == []
    assert decidir_turno(0, None, TAGS) == []
    assert decidir_turno(None, (42, "A"), TAGS) == []         # CLP sem leitura válida: não arrisca


def test_turno_so_com_o_bit():
    assert decidir_turno(0, (7, "X"), {"turno_ativo"}) == [("turno_ativo", 1)]
