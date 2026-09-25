from decimal import Decimal as D

import pytest

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import CentroIn, ItemIn, OperacaoIn, RoteiroIn
from api.domains.ia import acoes, ferramentas as ft, runtime
from api.domains.ia.llm import Chamada, ProvedorFake, RespostaLLM
from api.domains.ia.models import Licao
from api.domains.nucleo.erros import RegraViolada
from api.domains.pcp import service as ops

TUDO = frozenset({"pcp:ver", "pcp:gerenciar", "estoque:ver", "cadastros:ver", "comercial:ver", "suprimentos:ver", "maquinas:ver", "twin:ver", "twin:gerenciar"})
SO_PCP = frozenset({"pcp:ver"})


def usa(nome, **entrada):
    return RespostaLLM("", [Chamada(f"tu_{nome}", nome, entrada)], "tool_use")


def fim(texto):
    return RespostaLLM(texto, [], "end_turn", {"entrada": 100, "saida": 20})


@pytest.fixture()
def conv(db):
    return runtime.nova_conversa(db, usuario="maria", agente="planejador")


@pytest.fixture()
def op_firme(db):
    fg = cad.criar_item(db, ItemIn(codigo="RT-FG", descricao="FG runtime", tipo="acabado"))
    ct = cad.criar_centro(db, CentroIn(codigo="RT-CT", nome="CT", eficiencia_pct=D(100)))
    r = cad.criar_roteiro(db, fg.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=ct.id, ciclo_seg=D(60))]))
    cad.publicar_roteiro(db, r.id)
    o = ops.criar(db, item_id=fg.id, quantidade=D(10))
    ops.firmar(db, o.id)
    return o


def test_laco_com_ferramenta_registra_rastro_e_persiste_a_conversa(db, conv):
    fake = ProvedorFake([usa("resumo_fabrica"), fim("Há 0 ordens abertas.")])
    r = runtime.responder(db, fake, conv, "Como está a fábrica?", papel="gestor", permissoes=TUDO)
    assert r.resposta == "Há 0 ordens abertas." and r.parada == "end_turn"
    assert [t["ferramenta"] for t in r.ferramentas] == ["resumo_fabrica"] and not r.ferramentas[0]["erro"]
    assert r.uso["turnos"] == 2 and r.uso["entrada"] == 100
    msgs = [(m.papel, m.conteudo) for m in conv.mensagens]
    assert msgs == [("user", "Como está a fábrica?"), ("assistant", "Há 0 ordens abertas.")]
    # o 2º turno do modelo recebeu o tool_result correspondente ao tool_use
    ultimo = fake.recebido[1]["mensagens"][-1]
    assert ultimo["role"] == "user" and ultimo["content"][0]["type"] == "tool_result" and ultimo["content"][0]["tool_use_id"] == "tu_resumo_fabrica"
    assert '"ordens_abertas"' in ultimo["content"][0]["content"]


def test_historico_da_conversa_vai_no_turno_seguinte(db, conv):
    runtime.responder(db, ProvedorFake([fim("Primeira resposta")]), conv, "Pergunta 1", papel="gestor", permissoes=TUDO)
    fake = ProvedorFake([fim("Segunda")])
    runtime.responder(db, fake, conv, "Pergunta 2", papel="gestor", permissoes=TUDO)
    enviado = [(m["role"], m["content"]) for m in fake.recebido[0]["mensagens"]]
    assert enviado == [("user", "Pergunta 1"), ("assistant", "Primeira resposta"), ("user", "Pergunta 2")]


def test_ferramentas_oferecidas_dependem_de_permissao_e_nivel(db):
    conv = runtime.nova_conversa(db, usuario="ana", agente="copiloto")          # copiloto: nível 1
    fake = ProvedorFake([fim("ok")])
    runtime.responder(db, fake, conv, "oi", papel="operador", permissoes=SO_PCP)
    oferecidas = set(fake.recebido[0]["ferramentas"])
    assert "resumo_fabrica" in oferecidas and "estoque" not in " ".join(oferecidas)
    assert "posicao_estoque" not in oferecidas and "executar_mrp" not in oferecidas        # sem permissão
    assert "propor_acao" not in oferecidas and "registrar_licao" in oferecidas             # nível 1 não cria ações
    acoes.configurar(db, "copiloto", nivel=2, usuario="t")
    fake2 = ProvedorFake([fim("ok")])
    runtime.responder(db, fake2, conv, "oi", papel="gestor", permissoes=TUDO)
    assert "propor_acao" in fake2.recebido[0]["ferramentas"] and "executar_mrp" in fake2.recebido[0]["ferramentas"]


def test_ferramenta_nao_autorizada_devolve_erro_ao_modelo_sem_executar(db, conv):
    fake = ProvedorFake([usa("posicao_estoque"), fim("Não tenho acesso.")])
    r = runtime.responder(db, fake, conv, "estoque?", papel="operador", permissoes=SO_PCP)
    assert r.ferramentas[0]["erro"] and "indisponível" in r.ferramentas[0]["resumo"]
    assert fake.recebido[1]["mensagens"][-1]["content"][0]["is_error"] is True


def test_erro_dentro_da_ferramenta_vira_resultado_e_o_laco_continua(db, conv):
    fake = ProvedorFake([usa("explodir_bom", item_id=99999999), fim("Item não existe.")])
    r = runtime.responder(db, fake, conv, "explode o item 99999999", papel="gestor", permissoes=TUDO)
    assert r.ferramentas[0]["erro"] and "não encontrado" in r.ferramentas[0]["resumo"]
    assert r.resposta == "Item não existe."


def test_proposta_de_acao_pelo_agente_fica_registrada(db, conv, op_firme):
    acoes.configurar(db, "planejador", nivel=2, usuario="t")
    fake = ProvedorFake([
        usa("propor_acao", tipo="priorizar_ordem", parametros={"ordem_id": op_firme.id, "prioridade": 8},
            justificativa="OP atrasada em relação ao prazo do cliente; priorizar reduz atrasos"),
        fim("Propus priorizar a OP; aguarda aprovação.")])
    r = runtime.responder(db, fake, conv, "Priorize a OP", papel="gestor", permissoes=TUDO)
    assert len(r.acoes) == 1
    a = acoes.listar(db, status="proposta")[0]
    assert a.id == r.acoes[0] and a.conversa_id == conv.id and a.agente == "planejador" and op_firme.prioridade == 0


def test_kill_switch_bloqueia_o_agente(db, conv):
    acoes.configurar(db, "planejador", nivel=0, usuario="t")
    with pytest.raises(RegraViolada, match="desligado"):
        runtime.responder(db, ProvedorFake([fim("x")]), conv, "oi", papel="gestor", permissoes=TUDO)


def test_limite_de_iteracoes_evita_laco_infinito(db, conv):
    fake = ProvedorFake([usa("resumo_fabrica")] * 30)
    r = runtime.responder(db, fake, conv, "loop", papel="gestor", permissoes=TUDO)
    assert r.parada == "max_iteracoes" and len(r.ferramentas) == runtime.MAX_ITERACOES and "muitas etapas" in r.resposta


def test_recusa_e_corte_por_tamanho_sao_tratados(db, conv):
    r = runtime.responder(db, ProvedorFake([RespostaLLM("", [], "refusal")]), conv, "x", papel="gestor", permissoes=TUDO)
    assert "Não posso" in r.resposta
    r2 = runtime.responder(db, ProvedorFake([RespostaLLM("parcial", [], "max_tokens")]), conv, "y", papel="gestor", permissoes=TUDO)
    assert "cortada" in r2.resposta


def test_licoes_aprovadas_entram_no_prompt_e_as_pendentes_nao(db, conv):
    db.add_all([Licao(agente="planejador", texto="Prensa 2 perde 10% de rendimento em setup de molde X", status="aprovada"),
                Licao(agente="planejador", texto="LICAO NAO REVISADA", status="proposta")])
    db.flush()
    fake = ProvedorFake([fim("ok")])
    runtime.responder(db, fake, conv, "oi", papel="gestor", permissoes=TUDO)
    assert "Prensa 2 perde 10%" in fake.recebido[0]["sistema"] and "NAO REVISADA" not in fake.recebido[0]["sistema"]
    assert "Nunca recomende operar acima dos limites" in fake.recebido[0]["sistema"] and "hoje é" in fake.recebido[0]["sistema"]


def test_resultado_grande_e_truncado(db, conv, monkeypatch):
    monkeypatch.setitem(ft.FERRAMENTAS, "resumo_fabrica", ft.Ferramenta("resumo_fabrica", "x", {"properties": {}, "required": []},
                                                                        lambda s, a, c: {"lixo": "x" * 50000}, "pcp:ver"))
    fake = ProvedorFake([usa("resumo_fabrica"), fim("ok")])
    runtime.responder(db, fake, conv, "grande", papel="gestor", permissoes=TUDO)
    corpo = fake.recebido[1]["mensagens"][-1]["content"][0]["content"]
    assert len(corpo) < runtime.MAX_CHARS_RESULTADO + 200 and "truncado" in corpo


def test_ferramentas_de_leitura_rodam_de_verdade(db, conv, op_firme):
    ctx = ft.Contexto(usuario="maria", papel="gestor", agente="planejador", permissoes=TUDO, nivel=2)
    resumo = ft.resumo_fabrica(db, {}, ctx)
    assert resumo["ordens_abertas"] >= 1 and resumo["ordens_por_status"]["firme"] >= 1
    assert ft.buscar_itens(db, {"q": "RT-FG"}, ctx)[0]["codigo"] == "RT-FG"
    assert ft.ordens_producao(db, {}, ctx)[0]["operacoes"][0]["seq"] == 10
    sim = ft.simular_agenda(db, {"prioridade_override": {str(op_firme.id): 9}}, ctx)
    assert set(sim) >= {"atrasos_base", "atrasos_cenario", "fim_por_ordem_cenario"}
    assert ft.promessa_entrega(db, {"item_id": op_firme.item_id, "quantidade": 3}, ctx)["origem"] == "producao"
    assert ft.registrar_licao(db, {"texto": "Teste de lição"}, ctx)["licao_id"]
    # todas as definições são JSON Schema válido para a API (name/description/input_schema) e sem duplicatas
    defs = [f.definicao() for f in ft.FERRAMENTAS.values()]
    assert len({d["name"] for d in defs}) == len(defs) and all(d["input_schema"]["type"] == "object" and d["description"] for d in defs)
