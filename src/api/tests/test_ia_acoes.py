from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import CentroIn, ItemIn, OperacaoIn, RoteiroIn
from api.domains.ia import acoes
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.pcp import service as ops

GERENTE = frozenset({"pcp:gerenciar", "twin:gerenciar", "manutencao:gerenciar"})
OPERADOR = frozenset({"pcp:ver"})


@pytest.fixture()
def op_aberta(db):
    fg = cad.criar_item(db, ItemIn(codigo="IA-FG", descricao="FG", tipo="acabado"))
    ct = cad.criar_centro(db, CentroIn(codigo="IA-CT", nome="CT", eficiencia_pct=D(100)))
    r = cad.criar_roteiro(db, fg.id, RoteiroIn(operacoes=[OperacaoIn(sequencia=10, centro_trabalho_id=ct.id, ciclo_seg=D(60))]))
    cad.publicar_roteiro(db, r.id)
    o = ops.criar(db, item_id=fg.id, quantidade=D(10))
    ops.firmar(db, o.id)
    return o


def nivel(db, agente, n, limites=None):
    acoes.configurar(db, agente, nivel=n, limites=limites, usuario="teste")


def test_nivel_1_apenas_recomenda_e_nao_cria_acoes(db, op_aberta):
    nivel(db, "copiloto", 1)
    with pytest.raises(RegraViolada, match="apenas recomenda"):
        acoes.propor(db, agente="copiloto", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 5},
                     justificativa="Cliente estratégico com prazo apertado")


def test_nivel_2_cria_proposta_com_previa_e_so_executa_ao_aprovar(db, op_aberta):
    nivel(db, "planejador", 2)
    a = acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 7},
                     justificativa="Pedido do cliente X vence amanhã e a OP está atrás na fila")
    assert a.status == "proposta" and a.risco == "baixo" and "atrasos_antes" in a.previa
    assert op_aberta.prioridade == 0                                     # nada mudou ainda
    a = acoes.decidir(db, a.id, aprovar=True, usuario="maria", permissoes=GERENTE)
    assert a.status == "executada" and a.decidida_por == "maria" and not a.automatica
    assert op_aberta.prioridade == 7 and a.resultado == {"ordem_id": op_aberta.id, "prioridade": 7}
    with pytest.raises(Conflito):
        acoes.decidir(db, a.id, aprovar=True, usuario="maria", permissoes=GERENTE)


def test_aprovador_sem_permissao_e_recusado(db, op_aberta):
    nivel(db, "planejador", 2)
    a = acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 3},
                     justificativa="Reordenar a fila conforme a urgência")
    with pytest.raises(acoes.SemPermissao):
        acoes.decidir(db, a.id, aprovar=True, usuario="joao", permissoes=OPERADOR)
    assert a.status == "proposta"


def test_rejeitar_nao_executa(db, op_aberta):
    nivel(db, "planejador", 2)
    a = acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 9},
                     justificativa="Teste de rejeição pelo gestor")
    acoes.decidir(db, a.id, aprovar=False, usuario="maria", permissoes=GERENTE)
    assert a.status == "rejeitada" and op_aberta.prioridade == 0


def test_nivel_3_executa_sozinho_apenas_baixo_risco_e_auto_permitido(db, op_aberta):
    nivel(db, "planejador", 3)
    auto = acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 4},
                        justificativa="Ajuste de prioridade dentro da faixa segura")
    assert auto.status == "executada" and auto.automatica and auto.decidida_por == "agente:planejador"
    assert op_aberta.prioridade == 4
    # criar OP envolve compromisso → mesmo no nível 3 fica esperando aprovação
    it = cad.obter_item(db, op_aberta.item_id)
    manual = acoes.propor(db, agente="planejador", tipo="criar_ordem_producao", parametros={"item_id": it.id, "quantidade": 5},
                          justificativa="Cobrir demanda prevista do próximo mês")
    assert manual.status == "proposta" and manual.risco == "medio"


def test_parametros_invalidos_e_justificativa_curta(db, op_aberta):
    nivel(db, "planejador", 2)
    with pytest.raises(RegraViolada, match="inválidos") as e:
        acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 99},
                     justificativa="Prioridade fora da faixa permitida")
    assert any("prioridade" in x for x in e.value.detalhes["erros"])
    with pytest.raises(RegraViolada, match="justificativa"):
        acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 1}, justificativa="ok")
    with pytest.raises(RegraViolada, match="desconhecido"):
        acoes.propor(db, agente="planejador", tipo="apagar_tudo", parametros={}, justificativa="Não deveria existir esse tipo")


def test_ajuste_de_processo_nunca_e_automatico_e_respeita_limites(db, monkeypatch):
    from api.services.twin import comandos, telemetria as tw
    monkeypatch.setattr(tw, "simular_cenario", lambda mid, **kw: {"resumo": {"risco": {"nivel": "baixo"}}, "eventos": []})
    aplicado = []
    monkeypatch.setattr(comandos, "aplicar", lambda mid, rpm, off: aplicado.append((mid, rpm, off)) or {"ok": True, "aplicado": {"rpm_pct": rpm, "offset_c": off}})
    nivel(db, "processo", 3, limites={"rpm_min": 80, "rpm_max": 110})
    a = acoes.propor(db, agente="processo", tipo="ajustar_processo_maquina", parametros={"machine_id": 1, "rpm_pct": 105, "offset_c": 2},
                     justificativa="Simulação indica +5% de vazão com pressão segura")
    assert a.status == "proposta" and a.risco == "alto" and aplicado == []          # nível 3 não basta para mexer em máquina
    with pytest.raises(RegraViolada, match="faixa autorizada"):
        acoes.propor(db, agente="processo", tipo="ajustar_processo_maquina", parametros={"machine_id": 1, "rpm_pct": 120},
                     justificativa="Tentativa de passar do limite de rotação")
    acoes.decidir(db, a.id, aprovar=True, usuario="eng", permissoes=GERENTE)
    assert aplicado == [(1, 105, 2)] and a.status == "executada"


def test_falha_na_execucao_vira_status_falhou_com_o_erro(db, monkeypatch):
    from api.services.twin import comandos, telemetria as tw
    monkeypatch.setattr(tw, "simular_cenario", lambda mid, **kw: {"resumo": {"risco": {"nivel": "baixo"}}, "eventos": []})

    def cai(*a, **k):
        raise comandos.ComandoInvalido("coletor inalcançável")
    monkeypatch.setattr(comandos, "aplicar", cai)
    nivel(db, "processo", 2)
    a = acoes.propor(db, agente="processo", tipo="ajustar_processo_maquina", parametros={"machine_id": 1, "rpm_pct": 100},
                     justificativa="Voltar à rotação nominal após teste")
    acoes.decidir(db, a.id, aprovar=True, usuario="eng", permissoes=GERENTE)
    assert a.status == "falhou" and "coletor inalcançável" in a.resultado["erro"]


def test_rebaixar_o_agente_impede_execucao_de_propostas_pendentes(db, op_aberta):
    nivel(db, "planejador", 2)
    a = acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 2},
                     justificativa="Proposta criada antes do kill switch")
    nivel(db, "planejador", 0)                                                # kill switch
    with pytest.raises(Conflito, match="rebaixado"):
        acoes.decidir(db, a.id, aprovar=True, usuario="maria", permissoes=GERENTE)


def test_tudo_fica_na_auditoria(db, op_aberta):
    nivel(db, "planejador", 3)
    db.execute(text("DELETE FROM core.auditoria"))
    acoes.propor(db, agente="planejador", tipo="priorizar_ordem", parametros={"ordem_id": op_aberta.id, "prioridade": 6},
                 justificativa="Registro de auditoria da ação automática")
    linhas = db.execute(text("select usuario, acao, origem from core.auditoria order by id")).all()
    assert ("agente:planejador", "ia:propor", "ia") in linhas and ("agente:planejador", "ia:executada", "ia") in linhas
