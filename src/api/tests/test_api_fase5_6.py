"""Camada HTTP das Fases 5–6: financeiro, qualidade, ativos e pessoas — RBAC e fluxo básico."""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.domains.nucleo.db import get_db
from api.modules import registry
from api.services import settings
from api.services.auth import usuario_atual

TODOS = frozenset({"base", "cadastros", "estoque", "comercial", "suprimentos", "pcp", "ia", "financeiro", "qualidade", "ativos", "pessoas"})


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


def ok(r, code=200):
    assert r.status_code == code, f"{r.request.method} {r.request.url.path} -> {r.status_code} {r.text}"
    return r.json()


def test_financeiro_http(c):
    cli = ok(c.post("/api/cadastros/pessoas", json={"razao_social": "Cli HTTP Fin", "eh_cliente": True}), 201)
    t = ok(c.post("/api/financeiro/titulos", json={"tipo": "receber", "valor": 1000, "vencimento": (date.today() + timedelta(days=10)).isoformat(),
                                                    "descricao": "Venda avulsa", "pessoa_id": cli["id"]}), 201)
    assert t["saldo"] == 1000.0 and t["status"] == "aberto"
    assert ok(c.post(f"/api/financeiro/titulos/{t['id']}/baixar", json={"valor": 250, "forma": "pix"}))["status"] == "parcial"
    assert c.post(f"/api/financeiro/titulos/{t['id']}/baixar", json={"valor": 9999}).status_code == 422
    assert ok(c.get("/api/financeiro/resumo"))["receber"]["em_aberto"] >= 750.0
    assert len(ok(c.get("/api/financeiro/fluxo-caixa", params={"dias": 30, "passo": 7}))) == 5
    c.usuario["tx_role"] = "supervisor"                                     # supervisor vê, mas não baixa
    assert c.get("/api/financeiro/titulos").status_code == 200
    assert c.post(f"/api/financeiro/titulos/{t['id']}/baixar", json={}).status_code == 403
    c.usuario["tx_role"] = "operador"
    assert c.get("/api/financeiro/resumo").status_code == 403               # dado financeiro não é do operador


def test_qualidade_http_e_liberacao_so_por_gestor(c):
    it = ok(c.post("/api/cadastros/itens", json={"codigo": "QH-1", "descricao": "Q", "tipo": "acabado", "controla_lote": True}), 201)
    ok(c.post("/api/estoque/movimentos", json={"item_id": it["id"], "tipo": "entrada_producao", "quantidade": 10, "lote_codigo": "QH-L1"}), 201)
    lote = ok(c.get("/api/estoque/lotes", params={"item_id": it["id"]}))[0]
    plano = ok(c.post("/api/qualidade/planos", json={"item_id": it["id"], "nome": "Final", "caracteristicas": [{"nome": "Espessura", "lie": 2.9, "lse": 3.1}]}), 201)
    cid = plano["caracteristicas"][0]["id"]
    ins = ok(c.post("/api/qualidade/inspecoes", json={"plano_id": plano["id"], "medicoes": {str(cid): 3.5}, "lote_id": lote["id"]}), 201)
    assert ins["resultado"] == "reprovado"
    assert ok(c.get("/api/estoque/lotes", params={"item_id": it["id"]}))[0]["status"] == "bloqueado"
    assert ok(c.get("/api/qualidade/indicadores"))["ncs_abertas"] >= 1
    assert ok(c.get(f"/api/qualidade/inspecoes/{ins['id']}/laudo"))["resultado"] == "reprovado"
    assert ok(c.get(f"/api/qualidade/cep/{cid}"))["n"] == 1
    c.usuario["tx_role"] = "supervisor"
    assert c.post(f"/api/qualidade/lotes/{lote['id']}/liberar", json={"justificativa": "Reinspecionado e aprovado"}).status_code == 403
    c.usuario["tx_role"] = "gestor"
    assert ok(c.post(f"/api/qualidade/lotes/{lote['id']}/liberar", json={"justificativa": "Reinspecionado e aprovado"}))["status"] == "liberado"


def test_ativos_e_pessoas_http(c):
    ct = ok(c.post("/api/cadastros/centros", json={"codigo": "AH-CT", "nome": "Máquina AH"}), 201)
    ok(c.post("/api/ativos/preventivas", json={"centro_id": ct["id"], "nome": "Lubrificar", "periodicidade_dias": 30, "ultima_execucao": (date.today() - timedelta(days=40)).isoformat()}), 201)
    prev = ok(c.get("/api/ativos/preventivas"))
    assert prev[0]["status"] == "vencida" and prev[0]["centro"] == "Máquina AH"
    ok(c.post(f"/api/ativos/preventivas/{prev[0]['plano_id']}/executar", json={}))
    assert ok(c.get("/api/ativos/preventivas"))[0]["status"] == "ok"

    col = ok(c.post("/api/pessoas/colaboradores", json={"nome": "Dora", "matricula": "AH-1"}), 201)
    hab = ok(c.post("/api/pessoas/habilidades", json={"nome": "Operar AH"}), 201)
    ok(c.post("/api/pessoas/requisitos", json={"centro_id": ct["id"], "habilidade_id": hab["id"], "nivel_minimo": 2}))
    r = c.post("/api/pessoas/escala", json={"colaborador_id": col["id"], "centro_id": ct["id"], "data": date.today().isoformat()})
    assert r.status_code == 422 and "faltas" in r.json()["detalhes"]
    ok(c.post("/api/pessoas/atribuir", json={"colaborador_id": col["id"], "habilidade_id": hab["id"], "nivel": 3}))
    ok(c.post("/api/pessoas/escala", json={"colaborador_id": col["id"], "centro_id": ct["id"], "data": date.today().isoformat()}), 201)
    cob = ok(c.get("/api/pessoas/cobertura", params={"data": date.today().isoformat()}))
    assert cob[0]["status"] == "ok" and cob[0]["qualificados"] == ["Dora"]
    assert "matricula" in ok(c.get("/api/pessoas/colaboradores"))[0]
    c.usuario["tx_role"] = "operador"
    assert c.get("/api/pessoas/matriz").status_code == 403                  # dados de pessoas: supervisor+
