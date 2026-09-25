"""Provedor Claude (formato REAL da requisição, via transporte HTTP simulado) e camada HTTP dos agentes."""
import json
from decimal import Decimal as D

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.domains.ia import llm
from api.domains.ia.llm import Chamada, ProvedorFake, RespostaLLM
from api.domains.nucleo.db import get_db
from api.modules import registry
from api.services import settings
from api.services.auth import usuario_atual


def _resposta_messages(content, stop="end_turn"):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5", "content": content, "stop_reason": stop,
            "stop_sequence": None, "usage": {"input_tokens": 120, "output_tokens": 30, "cache_read_input_tokens": 80, "cache_creation_input_tokens": 0}}


def _provedor(respostas):
    anthropic = pytest.importorskip("anthropic")
    corpos = []

    def handler(req: httpx.Request):
        corpos.append(json.loads(req.content))
        return httpx.Response(200, json=respostas.pop(0))

    client = anthropic.Anthropic(api_key="chave-de-teste", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return llm.ProvedorClaude(client=client), corpos


def test_requisicao_ao_claude_tem_o_formato_esperado():
    p, corpos = _provedor([_resposta_messages([{"type": "text", "text": "Olá!"}])])
    tools = [{"name": "resumo_fabrica", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
    r = p.turno(sistema="SISTEMA ESTAVEL", mensagens=[{"role": "user", "content": "oi"}], ferramentas=tools)
    corpo = corpos[0]
    assert corpo["model"] == "claude-opus-5" and corpo["thinking"] == {"type": "adaptive"} and corpo["output_config"] == {"effort": "medium"}
    assert corpo["system"] == [{"type": "text", "text": "SISTEMA ESTAVEL", "cache_control": {"type": "ephemeral"}}]     # prefixo cacheável
    assert corpo["tools"] == tools and corpo["messages"] == [{"role": "user", "content": "oi"}]
    assert "temperature" not in corpo and "budget_tokens" not in json.dumps(corpo)
    assert r.texto == "Olá!" and r.parada == "end_turn" and r.uso["cache_leitura"] == 80


def test_tool_use_do_claude_vira_chamada_e_o_conteudo_bruto_volta_no_proximo_turno():
    p, corpos = _provedor([
        _resposta_messages([{"type": "text", "text": "Vou consultar."}, {"type": "tool_use", "id": "toolu_1", "name": "resumo_fabrica", "input": {}}], "tool_use"),
        _resposta_messages([{"type": "text", "text": "Tudo certo."}])])
    r1 = p.turno(sistema="S", mensagens=[{"role": "user", "content": "como está?"}], ferramentas=[])
    assert r1.parada == "tool_use" and r1.chamadas == [Chamada("toolu_1", "resumo_fabrica", {})]
    msgs = [{"role": "user", "content": "como está?"}, {"role": "assistant", "content": r1.conteudo_bruto},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "{}"}]}]
    p.turno(sistema="S", mensagens=msgs, ferramentas=[])
    enviado = corpos[1]["messages"]
    assert enviado[1]["content"][1]["type"] == "tool_use" and enviado[1]["content"][1]["id"] == "toolu_1"
    assert enviado[2]["content"][0]["tool_use_id"] == "toolu_1"


def test_erros_da_api_viram_mensagem_clara():
    anthropic = pytest.importorskip("anthropic")
    client = anthropic.Anthropic(api_key="x", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}))))
    with pytest.raises(llm.LLMIndisponivel, match="ANTHROPIC_API_KEY"):
        llm.ProvedorClaude(client=client).turno(sistema="S", mensagens=[{"role": "user", "content": "oi"}], ferramentas=[])


def test_sem_chave_nao_ha_provedor(monkeypatch):
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(v, raising=False)
    assert llm.provedor_padrao() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("IA_PROVEDOR", "desligado")
    assert llm.provedor_padrao() is None


# ── HTTP ─────────────────────────────────────────────────────────────────────
TODOS = frozenset({"base", "op", "os", "alertas", "cadastros", "estoque", "comercial", "suprimentos", "pcp", "ia"})


@pytest.fixture()
def c(db, monkeypatch):
    monkeypatch.setattr(registry, "USA_POSTGRES", True)
    monkeypatch.setattr(settings, "enabled_modules", TODOS)
    app = FastAPI()
    registry.instalar(app)
    app.dependency_overrides[usuario_atual] = lambda: {"tx_role": "gestor", "tx_name": "gestora"}
    app.dependency_overrides[get_db] = lambda: db
    cli = TestClient(app)
    cli.app_ = app
    cli.db = db
    return cli


def test_sem_chave_a_api_responde_503_com_instrucao(c, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert c.get("/api/ia/status").json()["llm_disponivel"] is False
    conv = c.post("/api/ia/conversas", json={"agente": "copiloto"}).json()
    r = c.post(f"/api/ia/conversas/{conv['id']}/mensagens", json={"texto": "oi"})
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]
    assert c.get("/api/ia/briefing").json()["dados"]["resumo_fabrica"]["ordens_abertas"] >= 0      # o briefing de DADOS não depende de LLM


def test_conversa_completa_e_aprovacao_de_acao_pela_api(c, monkeypatch):
    from api.domains.cadastros import service as cad
    from api.domains.cadastros.schemas import CentroIn, ItemIn, OperacaoIn, RoteiroIn
    from api.domains.pcp import service as ops
    db = c.db
    fg = cad.criar_item(db, ItemIn(codigo="IAH-FG", descricao="FG", tipo="acabado"))
    ct = cad.criar_centro(db, CentroIn(codigo="IAH-CT", nome="CT", eficiencia_pct=D(100)))
    cad.publicar_roteiro(db, cad.criar_roteiro(db, fg.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=ct.id, ciclo_seg=D(60))])).id)
    o = ops.criar(db, item_id=fg.id, quantidade=D(5))
    ops.firmar(db, o.id)

    fake = ProvedorFake([
        RespostaLLM("", [Chamada("t1", "propor_acao", {"tipo": "priorizar_ordem", "parametros": {"ordem_id": o.id, "prioridade": 9},
                                                        "justificativa": "Pedido urgente do cliente estratégico vence amanhã"})], "tool_use"),
        RespostaLLM("Propus priorizar a OP.", [], "end_turn")])
    monkeypatch.setattr(llm, "provedor_padrao", lambda: fake)
    assert c.put("/api/ia/agentes/planejador", json={"nivel": 2}).status_code == 200
    conv = c.post("/api/ia/conversas", json={"agente": "planejador"}).json()
    r = c.post(f"/api/ia/conversas/{conv['id']}/mensagens", json={"texto": "priorize a OP urgente"}).json()
    assert r["resposta"] == "Propus priorizar a OP." and len(r["acoes_propostas"]) == 1 and r["ferramentas"][0]["ferramenta"] == "propor_acao"
    acao = c.get("/api/ia/acoes", params={"status": "proposta"}).json()[0]
    assert acao["risco"] == "baixo" and acao["permissao_para_aprovar"] == "pcp:gerenciar" and o.prioridade == 0
    ok = c.post(f"/api/ia/acoes/{acao['id']}/aprovar").json()
    assert ok["status"] == "executada" and ok["decidida_por"] == "gestora" and o.prioridade == 9
    hist = c.get(f"/api/ia/conversas/{conv['id']}/mensagens").json()
    assert [m["papel"] for m in hist] == ["user", "assistant"] and hist[1]["ferramentas"][0]["ferramenta"] == "propor_acao"


def test_operador_nao_muda_nivel_de_autonomia(c):
    c.app_.dependency_overrides[usuario_atual] = lambda: {"tx_role": "operador", "tx_name": "op"}
    assert c.put("/api/ia/agentes/copiloto", json={"nivel": 3}).status_code == 403                 # só gestor
    assert c.get("/api/ia/agentes").status_code == 200
    assert c.post("/api/ia/acoes/999999/aprovar").status_code == 404
