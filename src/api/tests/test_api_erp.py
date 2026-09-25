"""Camada HTTP dos domínios ERP: rotas registradas, permissões por papel e tradução de ErroNegocio → 4xx."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.domains.nucleo.db import get_db
from api.modules import registry
from api.services import settings
from api.services.auth import usuario_atual


@pytest.fixture()
def cliente(db, monkeypatch):
    monkeypatch.setattr(registry, "USA_POSTGRES", True)
    monkeypatch.setattr(settings, "enabled_modules", frozenset({"base", "op", "os", "alertas", "cadastros", "estoque", "comercial", "suprimentos"}))
    app = FastAPI()
    registry.instalar(app)
    papel = {"tx_role": "gestor", "tx_name": "teste"}
    app.dependency_overrides[usuario_atual] = lambda: papel
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    c.papel = papel
    return c


def test_fluxo_http_pedido_de_venda_ate_a_expedicao(cliente):
    c = cliente
    cli = c.post("/api/cadastros/pessoas", json={"razao_social": "Cliente HTTP", "eh_cliente": True}).json()
    it = c.post("/api/cadastros/itens", json={"codigo": "HTTP-1", "descricao": "Item http", "tipo": "acabado", "preco_venda": 12.5}).json()
    assert it["preco_venda"] == 12.5                                            # Decimal sai como número
    assert c.post("/api/estoque/movimentos", json={"item_id": it["id"], "tipo": "entrada_producao", "quantidade": 8}).status_code == 201
    pv = c.post("/api/comercial/pedidos", json={"cliente_id": cli["id"], "itens": [{"item_id": it["id"], "quantidade": 5}]}).json()
    assert pv["total"] == 62.5 and pv["status"] == "rascunho"
    assert c.post(f"/api/comercial/pedidos/{pv['id']}/aprovar").json()["status"] == "aprovado"
    pos = c.get("/api/estoque/posicao", params={"q": "HTTP-1"}).json()[0]
    assert (pos["fisico"], pos["reservado"], pos["disponivel"]) == (8.0, 5.0, 3.0)
    r = c.post(f"/api/comercial/pedidos/{pv['id']}/expedir", json={"linhas": [{"linha": 1, "quantidade": 5}]}).json()
    assert r["status"] == "atendido"
    assert c.get(f"/api/estoque/itens/{it['id']}").json()["fisico"] == 3.0


def test_erros_de_negocio_viram_http_4xx(cliente):
    c = cliente
    assert c.get("/api/cadastros/itens/99999999").status_code == 404
    it = c.post("/api/cadastros/itens", json={"codigo": "HTTP-2", "descricao": "x", "tipo": "acabado"}).json()
    assert c.post("/api/cadastros/itens", json={"codigo": "HTTP-2", "descricao": "y", "tipo": "acabado"}).status_code == 409
    r = c.post("/api/estoque/movimentos", json={"item_id": it["id"], "tipo": "saida_venda", "quantidade": 1})
    assert r.status_code == 422 and "insuficiente" in r.json()["detail"]
    assert c.post("/api/cadastros/itens", json={"codigo": "", "descricao": "y", "tipo": "acabado"}).status_code == 422   # validação pydantic


def test_operador_le_mas_nao_escreve(cliente):
    c = cliente
    c.papel["tx_role"] = "operador"
    assert c.get("/api/cadastros/itens").status_code == 200
    assert c.get("/api/estoque/posicao").status_code == 200
    r = c.post("/api/cadastros/itens", json={"codigo": "HTTP-3", "descricao": "x", "tipo": "acabado"})
    assert r.status_code == 403
    assert c.post("/api/estoque/movimentos", json={"item_id": 1, "tipo": "ajuste", "quantidade": 1}).status_code == 403


def test_auditoria_registra_a_acao_do_usuario(cliente, db):
    from sqlalchemy import text
    cliente.post("/api/cadastros/itens", json={"codigo": "HTTP-4", "descricao": "x", "tipo": "acabado"})
    usuario, acao, entidade = db.execute(text("select usuario, acao, entidade from core.auditoria order by id desc limit 1")).one()
    assert (usuario, acao, entidade) == ("teste", "criar", "item")
