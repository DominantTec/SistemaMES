"""Fase 7: chaves de API, API pública, webhooks assinados, fiscal (emissor simulado) e relatórios."""
import hashlib
import hmac
import io
import json
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import ItemIn, PessoaIn
from api.domains.comercial import service as pv
from api.domains.comercial.eventos import PedidoVendaAprovado
from api.domains.estoque import service as est
from api.domains.fiscal import service as fis
from api.domains.integracoes import service as integ
from api.domains.nucleo.db import get_db
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.modules import registry
from api.services import settings
from api.services.auth import usuario_atual

TODOS = frozenset({"base", "cadastros", "estoque", "comercial", "suprimentos", "pcp", "ia", "financeiro", "qualidade", "ativos", "pessoas", "integracoes", "fiscal", "relatorios"})


# ── chaves ────────────────────────────────────────────────────────────────────
def test_chave_so_mostra_o_segredo_uma_vez_e_valida_em_tempo_constante(db):
    k = integ.criar_chave(db, "ERP externo", ["itens:ler"], "gestora")
    assert k["chave"].startswith("pcp_") and "aviso" in k
    guardado = db.execute(text("select hash from core.api_key where id=:i"), {"i": k["id"]}).scalar()
    assert k["chave"].split("_", 2)[2] not in guardado                      # o segredo não está no banco, só o hash
    assert integ.autenticar_chave(db, k["chave"])["escopos"] == ["itens:ler"]
    assert integ.autenticar_chave(db, k["chave"][:-1] + "x") is None
    assert integ.autenticar_chave(db, "lixo") is None and integ.autenticar_chave(db, "") is None
    integ.revogar_chave(db, k["id"], "gestora")
    assert integ.autenticar_chave(db, k["chave"]) is None
    with pytest.raises(RegraViolada, match="Escopos"):
        integ.criar_chave(db, "x", ["tudo:tudo"], "g")


# ── webhooks ──────────────────────────────────────────────────────────────────
def test_webhook_enfileira_assina_entrega_e_reenvia_com_backoff(db):
    db.execute(text("DELETE FROM core.webhook_entrega")); db.execute(text("DELETE FROM core.webhook"))
    w_todos = integ.criar_webhook(db, "Tudo", "https://erp.exemplo/hook", [])
    w_outro = integ.criar_webhook(db, "Só compras", "https://erp.exemplo/compras", ["suprimentos.CompraRecebida"])
    ev = PedidoVendaAprovado(pedido_id=1, numero="PV-1", cliente_id=2, itens=[{"item_id": 3, "quantidade": 5.0}])
    assert integ.enfileirar(db, ev) == 1                                     # só o '*' assina este evento
    enviados = []

    def ok(url, corpo, headers):
        enviados.append((url, corpo, headers))
        return 200
    assert integ.entregar_pendentes(db, ok) == {"enviados": 1, "falhas": 0}
    url, corpo, h = enviados[0]
    assert url == "https://erp.exemplo/hook" and json.loads(corpo)["dados"]["numero"] == "PV-1"
    assert h["X-PCP-Signature"] == "sha256=" + hmac.new(w_todos["segredo"].encode(), corpo, hashlib.sha256).hexdigest()
    assert integ.entregar_pendentes(db, ok) == {"enviados": 0, "falhas": 0}   # já entregue

    integ.enfileirar(db, ev)
    falha = lambda u, c, hh: 503
    assert integ.entregar_pendentes(db, falha) == {"enviados": 0, "falhas": 1}
    e = integ.listar_entregas(db)[0]
    assert e["status"] == "pendente" and e["tentativas"] == 1 and e["erro"] == "HTTP 503"
    assert integ.entregar_pendentes(db, ok) == {"enviados": 0, "falhas": 0}   # aguardando o backoff (30 s)
    db.execute(text("UPDATE core.webhook_entrega SET proxima_tentativa = now() - interval '1 second' WHERE status='pendente'"))
    assert integ.entregar_pendentes(db, ok)["enviados"] == 1
    assert w_outro["id"] != w_todos["id"]


def test_webhook_desiste_apos_o_maximo_de_tentativas_e_valida_url(db):
    db.execute(text("DELETE FROM core.webhook_entrega")); db.execute(text("DELETE FROM core.webhook"))
    integ.criar_webhook(db, "Ruim", "https://caiu.exemplo", [])
    integ.enfileirar(db, PedidoVendaAprovado(pedido_id=1, numero="PV-9", cliente_id=1))
    for _ in range(integ.MAX_TENTATIVAS):
        db.execute(text("UPDATE core.webhook_entrega SET proxima_tentativa = now() - interval '1 second' WHERE status='pendente'"))
        integ.entregar_pendentes(db, lambda *a: (_ for _ in ()).throw(ConnectionError("recusou")))
    e = integ.listar_entregas(db)[0]
    assert e["status"] == "falhou" and e["tentativas"] == integ.MAX_TENTATIVAS and "ConnectionError" in e["erro"]
    with pytest.raises(RegraViolada):
        integ.criar_webhook(db, "x", "ftp://errado", [])


# ── HTTP: API pública + administração + relatórios ───────────────────────────
@pytest.fixture()
def c(db, monkeypatch):
    monkeypatch.setattr(registry, "USA_POSTGRES", True)
    monkeypatch.setattr(settings, "enabled_modules", TODOS)
    app = FastAPI()
    registry.instalar(app)
    usuario = {"tx_role": "gestor", "tx_name": "gestora"}
    app.dependency_overrides[usuario_atual] = lambda: usuario
    app.dependency_overrides[get_db] = lambda: db
    cli = TestClient(app)
    cli.usuario = usuario
    return cli


def test_api_publica_exige_chave_e_escopo(c, db):
    cli = cad.criar_pessoa(db, PessoaIn(razao_social="Cliente API", documento="12.345.678/0001-90", eh_cliente=True))
    item = cad.criar_item(db, ItemIn(codigo="API-1", descricao="Item API", tipo="acabado", preco_venda=D(10)))
    est.registrar_movimento(db, item_id=item.id, quantidade=D(5), tipo="entrada_producao")
    k = c.post("/api/integracoes/chaves", json={"nome": "Loja", "escopos": ["itens:ler", "estoque:ler", "vendas:escrever"]}).json()["chave"]
    h = {"X-API-Key": k}
    assert c.get("/api/publica/v1/itens").status_code == 401
    assert c.get("/api/publica/v1/itens", headers={"X-API-Key": "pcp_zzzz_lixo"}).status_code == 401
    assert [i["codigo"] for i in c.get("/api/publica/v1/itens", headers=h, params={"q": "API-1"}).json()] == ["API-1"]
    assert c.get("/api/publica/v1/estoque", headers=h, params={"q": "API-1"}).json()[0]["disponivel"] == 5.0
    assert c.get("/api/publica/v1/titulos", headers=h).status_code == 403                  # sem o escopo financeiro:ler
    r = c.post("/api/publica/v1/pedidos-venda", headers=h, json={"cliente_documento": "12.345.678/0001-90", "referencia_externa": "SHOP-77",
                                                                   "itens": [{"item_codigo": "API-1", "quantidade": 3}]})
    assert r.status_code == 201 and r.json()["status"] == "rascunho" and r.json()["total"] == 30.0
    bad = c.post("/api/publica/v1/pedidos-venda", headers=h, json={"cliente_documento": "00", "itens": [{"item_codigo": "API-1", "quantidade": 1}]})
    assert bad.status_code == 422
    assert "SHOP-77" in pv.listar(db, cliente_id=cli.id)[0].observacoes
    keys = c.get("/api/integracoes/chaves").json()
    assert keys[0]["ultimo_uso"] is not None and "hash" not in keys[0]
    c.usuario["tx_role"] = "supervisor"
    assert c.post("/api/integracoes/chaves", json={"nome": "x", "escopos": ["itens:ler"]}).status_code == 403     # só gestor


def test_relatorios_csv_xlsx_e_permissao(c, db):
    cad.criar_item(db, ItemIn(codigo="REL-1", descricao="Item, com; separadores", tipo="acabado", estoque_minimo=D(3)))
    r = c.get("/api/relatorios/estoque", params={"formato": "csv"})
    assert r.status_code == 200 and r.content.startswith("﻿".encode()) and "attachment" in r.headers["content-disposition"]
    linhas = r.content.decode("utf-8-sig").splitlines()
    assert linhas[0].startswith("Código;Descrição") and any(l.startswith("REL-1;") for l in linhas)
    x = c.get("/api/relatorios/estoque", params={"formato": "xlsx"})
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws["A1"].value == "Código" and any(row[0].value == "REL-1" for row in ws.iter_rows(min_row=2))
    assert c.get("/api/relatorios/inexistente").status_code == 404
    assert c.get("/api/relatorios/financeiro", params={"formato": "json"}).json()["colunas"][0] == "Tipo"
    c.usuario["tx_role"] = "supervisor"
    catalogo = {x["nome"]: x["disponivel"] for x in c.get("/api/relatorios").json()}
    assert catalogo["estoque"] is True
    c.usuario["tx_role"] = "operador"
    assert c.get("/api/relatorios").status_code == 403


# ── fiscal ────────────────────────────────────────────────────────────────────
@pytest.fixture()
def venda_expedida(db):
    cli = cad.criar_pessoa(db, PessoaIn(razao_social="Cliente NF", documento="98.765.432/0001-10", eh_cliente=True, uf="SP"))
    sem_doc = cad.criar_pessoa(db, PessoaIn(razao_social="Cliente sem doc", eh_cliente=True))
    it = cad.criar_item(db, ItemIn(codigo="NF-1", descricao="Produto NF", tipo="acabado", ncm="76061200", preco_venda=D(100)))
    est.registrar_movimento(db, item_id=it.id, quantidade=D(50), tipo="entrada_producao")
    def pedido(cliente, qtd):
        p = pv.criar(db, cliente_id=cliente.id, itens=[{"item_id": it.id, "quantidade": qtd}])
        pv.aprovar(db, p.id)
        return p
    return dict(pedido=pedido, cli=cli, sem_doc=sem_doc)


def test_nota_fiscal_so_do_que_foi_expedido_e_sem_duplicar(db, venda_expedida):
    p = venda_expedida["pedido"](venda_expedida["cli"], 10)
    with pytest.raises(RegraViolada, match="expedição"):
        fis.preparar_do_pedido(db, p.id)
    pv.expedir(db, p.id, [{"linha": 1, "quantidade": 4}])
    n = fis.preparar_do_pedido(db, p.id)
    assert n.valor_total == D(400) and n.itens[0]["ncm"] == "76061200" and n.status == "rascunho"
    with pytest.raises(Conflito, match="já está em nota"):
        fis.preparar_do_pedido(db, p.id)
    pv.expedir(db, p.id, [{"linha": 1, "quantidade": 6}])
    assert fis.preparar_do_pedido(db, p.id).valor_total == D(600)            # só o que ainda não foi faturado


def test_emissao_simulada_rejeicao_e_cancelamento(db, venda_expedida):
    ok = venda_expedida["pedido"](venda_expedida["cli"], 5)
    pv.expedir(db, ok.id, [{"linha": 1, "quantidade": 5}])
    n = fis.emitir(db, fis.preparar_do_pedido(db, ok.id).id, "fiscal")
    assert n.status == "autorizada" and len(n.chave_acesso) == 44 and n.ambiente == "homologacao" and "SIMULADO" in n.mensagem
    with pytest.raises(Conflito):
        fis.emitir(db, n.id, "fiscal")
    with pytest.raises(RegraViolada, match="15"):
        fis.cancelar(db, n.id, "fiscal", "curto")
    assert fis.cancelar(db, n.id, "fiscal", "Erro de digitação no valor do pedido").status == "cancelada"

    ruim = venda_expedida["pedido"](venda_expedida["sem_doc"], 2)
    pv.expedir(db, ruim.id, [{"linha": 1, "quantidade": 2}])
    rej = fis.emitir(db, fis.preparar_do_pedido(db, ruim.id).id, "fiscal")
    assert rej.status == "rejeitada" and "208" in rej.mensagem and rej.chave_acesso is None


def test_provedor_real_nao_implementado_falha_com_instrucao(db, venda_expedida, monkeypatch):
    monkeypatch.setenv("FISCAL_PROVEDOR", "focus")
    with pytest.raises(RegraViolada, match="não implementado"):
        fis.get_emissor()
