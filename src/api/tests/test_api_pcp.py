"""Fluxo ponta a ponta pela API HTTP: cadastro → pedido de venda → MRP → OP → programação → produção → estoque."""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.domains.nucleo.db import get_db
from api.modules import registry
from api.services import settings
from api.services.auth import usuario_atual

TODOS = frozenset({"base", "op", "os", "alertas", "cadastros", "estoque", "comercial", "suprimentos", "pcp"})


@pytest.fixture()
def c(db, monkeypatch):
    monkeypatch.setattr(registry, "USA_POSTGRES", True)
    monkeypatch.setattr(settings, "enabled_modules", TODOS)
    app = FastAPI()
    registry.instalar(app)
    app.dependency_overrides[usuario_atual] = lambda: {"tx_role": "gestor", "tx_name": "planejador"}
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def test_do_pedido_ao_estoque_pela_api(c):
    def ok(r, code=200):
        if r.status_code != code:
            pytest.fail(f"{r.request.method} {r.request.url.path} -> {r.status_code} {r.text}")
        return r

    cli = ok(c.post("/api/cadastros/pessoas", json={"razao_social": "Cliente E2E", "eh_cliente": True}), 201).json()
    forn = ok(c.post("/api/cadastros/pessoas", json={"razao_social": "Fornecedor E2E", "eh_fornecedor": True}), 201).json()
    mp = ok(c.post("/api/cadastros/itens", json={"codigo": "E2E-MP", "descricao": "MP", "tipo": "materia_prima", "custo_padrao": 3, "lead_time_dias": 4}), 201).json()
    fg = ok(c.post("/api/cadastros/itens", json={"codigo": "E2E-FG", "descricao": "FG", "tipo": "acabado", "preco_venda": 40, "lead_time_dias": 1}), 201).json()
    bom = ok(c.post(f"/api/cadastros/itens/{fg['id']}/bom", json={"linhas": [{"componente_id": mp["id"], "quantidade": 2}]}), 201).json()
    ok(c.post(f"/api/cadastros/bom/{bom['id']}/publicar"))
    ct = ok(c.post("/api/cadastros/centros", json={"codigo": "E2E-CT", "nome": "Linha 1", "eficiencia_pct": 100}), 201).json()
    rot = ok(c.post(f"/api/cadastros/itens/{fg['id']}/roteiro", json={"operacoes": [{"sequencia": 10, "centro_trabalho_id": ct["id"], "ciclo_seg": 60}]}), 201).json()
    ok(c.post(f"/api/cadastros/roteiro/{rot['id']}/publicar"))
    assert ok(c.get(f"/api/cadastros/itens/{fg['id']}/custo")).json()["custo_material_unitario"] == 6.0

    entrega = (date.today() + timedelta(days=20)).isoformat()
    pv = ok(c.post("/api/comercial/pedidos", json={"cliente_id": cli["id"], "entrega_prometida": entrega,
                                                   "itens": [{"item_id": fg["id"], "quantidade": 30}]}), 201).json()
    ok(c.post(f"/api/comercial/pedidos/{pv['id']}/aprovar"))

    # MRP: produzir 30 FG e comprar 60 MP
    mrp = ok(c.post("/api/pcp/mrp/executar", json={"horizonte_dias": 60})).json()
    sug = {s["item_id"]: s for s in mrp["sugestoes"]}
    assert sug[fg["id"]]["tipo"] == "producao" and sug[fg["id"]]["quantidade"] == 30.0
    assert sug[mp["id"]]["tipo"] == "compra" and sug[mp["id"]]["quantidade"] == 60.0
    ok(c.post(f"/api/pcp/mrp/sugestoes/{sug[mp['id']]['id']}/converter", json={}), 422)                      # falta fornecedor
    compra = ok(c.post(f"/api/pcp/mrp/sugestoes/{sug[mp['id']]['id']}/converter", json={"fornecedor_id": forn["id"]})).json()
    op = ok(c.post(f"/api/pcp/mrp/sugestoes/{sug[fg['id']]['id']}/converter", json={})).json()

    ok(c.post(f"/api/suprimentos/pedidos/{compra['id']}/enviar"))
    ok(c.post(f"/api/suprimentos/pedidos/{compra['id']}/receber", json={"linhas": [{"linha": 1, "quantidade": 60}], "nota_fiscal": "NF-E2E"}), 201)
    ok(c.post(f"/api/pcp/ordens/{op['id']}/firmar"))
    ag = ok(c.post("/api/pcp/agenda/reprogramar", json={})).json()
    assert ag["ordens"] == 1 and ag["atrasos"] == []
    assert len(ok(c.get("/api/pcp/agenda/gantt")).json()) == 1

    lib = ok(c.post(f"/api/pcp/ordens/{op['id']}/liberar")).json()
    assert lib["faltas_de_material"] == [] and lib["ordem"]["status"] == "liberada"
    r = ok(c.post(f"/api/pcp/ordens/{op['id']}/apontar", json={"sequencia": 10, "quantidade_boa": 30}), 201).json()
    assert r["ordem"]["status"] == "encerrada" and r["ordem"]["quantidade_produzida"] == 30.0

    pos = {p["item"]["codigo"]: p for p in ok(c.get("/api/estoque/posicao", params={"q": "E2E-"})).json()}
    assert pos["E2E-FG"]["fisico"] == 30.0 and pos["E2E-MP"]["fisico"] == 0.0                                # consumiu as 60 MP
    ok(c.post(f"/api/comercial/pedidos/{pv['id']}/expedir", json={"linhas": [{"linha": 1, "quantidade": 30}]}))
    assert ok(c.get(f"/api/comercial/pedidos/{pv['id']}")).json()["status"] == "atendido"
    prom = ok(c.get("/api/pcp/promessa", params={"item_id": fg["id"], "quantidade": 5})).json()
    assert prom["origem"] == "producao"                                                                      # estoque zerou: promete produzindo


def test_operador_nao_libera_op(c):
    c.app.dependency_overrides[usuario_atual] = lambda: {"tx_role": "operador", "tx_name": "op"}
    assert c.get("/api/pcp/ordens").status_code == 200
    assert c.post("/api/pcp/ordens/1/liberar").status_code == 403
    assert c.post("/api/pcp/mrp/executar", json={}).status_code == 403
