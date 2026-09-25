import random
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from api.domains.cadastros import service as cad
from api.domains.cadastros.schemas import ItemIn
from api.domains.estoque import service as est
from api.domains.nucleo.erros import Conflito, RegraViolada
from api.domains.qualidade import cep, service as q


# ── CEP (puro) ────────────────────────────────────────────────────────────────
def serie_estavel(n=40, media=10.0, desvio=0.1, seed=7):
    r = random.Random(seed)
    return [r.gauss(media, desvio) for _ in range(n)]


def test_cep_processo_capaz_e_em_controle():
    r = cep.cep_individuais(serie_estavel(), lie=9.0, lse=11.0)          # ±10σ de folga → muito capaz
    assert r["suficiente"] and r["em_controle"] and abs(r["media"] - 10) < 0.1
    assert r["cpk"] > 1.33 and r["capacidade"] == "capaz" and r["fora_de_especificacao"] == 0
    assert r["lcl"] < r["media"] < r["ucl"]


def test_cep_detecta_ponto_fora_de_controle_e_processo_descentrado():
    v = serie_estavel() + [12.0]                                          # ponto muito acima de 3σ
    r = cep.cep_individuais(v, lie=9.0, lse=11.0)
    assert not r["em_controle"] and any(a["regra"] == 1 and a["indice"] == len(v) - 1 for a in r["alertas"])
    assert r["fora_de_especificacao"] == 1
    descentrado = cep.cep_individuais([x + 0.85 for x in serie_estavel()], lie=9.0, lse=11.0)
    assert descentrado["cp"] > descentrado["cpk"]                          # capacidade potencial ≠ real quando descentrado


def test_cep_regras_de_tendencia_e_deslocamento():
    tendencia = cep.cep_individuais([10 + 0.02 * i for i in range(20)])
    assert any(a["regra"] == 3 for a in tendencia["alertas"])
    desloc = cep.cep_individuais([10.0 + (0.05 if i % 2 else -0.05) for i in range(10)] + [10.3] * 8)
    assert any(a["regra"] == 2 for a in desloc["alertas"])


def test_cep_com_poucos_dados_avisa_e_nao_quebra():
    assert cep.cep_individuais([1.0])["suficiente"] is False
    r = cep.cep_individuais([10.0, 10.1, 9.9], lse=10.5)
    assert r["suficiente"] is False and "preliminares" in r["mensagem"]


def test_cep_capacidade_incapaz():
    r = cep.cep_individuais(serie_estavel(desvio=0.5), lie=9.5, lse=10.5)
    assert r["capacidade"] == "incapaz" and r["fora_de_especificacao"] > 0


# ── serviço ───────────────────────────────────────────────────────────────────
@pytest.fixture()
def cena(db):
    it = cad.criar_item(db, ItemIn(codigo="QL-FG", descricao="Painel", tipo="acabado", controla_lote=True))
    plano = q.criar_plano(db, it.id, "Final", [
        {"nome": "Espessura", "unidade": "mm", "lie": 2.9, "lse": 3.1, "alvo": 3.0},
        {"nome": "Aderência", "unidade": "N/mm", "lie": 5.0},
        {"nome": "Aspecto visual", "tipo": "atributo"}])
    est.registrar_movimento(db, item_id=it.id, quantidade=D(100), tipo="entrada_producao", lote_codigo="L-QL-1")
    lote = est.movimentos(db, item_id=it.id)[0].lote_id
    return dict(it=it, plano=plano, c={c.nome: c.id for c in plano.caracteristicas}, lote=lote)


def test_plano_valida_limites_e_caracteristicas(db, cena):
    with pytest.raises(RegraViolada, match="LIE maior"):
        q.criar_plano(db, cena["it"].id, "x", [{"nome": "a", "lie": 5, "lse": 1}])
    with pytest.raises(RegraViolada, match="precisa de LIE"):
        q.criar_plano(db, cena["it"].id, "y", [{"nome": "a"}])
    with pytest.raises(RegraViolada, match="repetida"):
        q.criar_plano(db, cena["it"].id, "z", [{"nome": "a", "lse": 1}, {"nome": "a", "lse": 2}])


def test_inspecao_aprovada_nao_bloqueia_nada(db, cena):
    c = cena["c"]
    i = q.registrar_inspecao(db, cena["plano"].id, {c["Espessura"]: 3.02, c["Aderência"]: 6.1, c["Aspecto visual"]: 1}, inspetor="ana", lote_id=cena["lote"])
    assert i.resultado == "aprovado" and all(m.conforme for m in i.medicoes)
    assert est.registrar_movimento(db, item_id=cena["it"].id, quantidade=D(1), tipo="saida_venda")           # lote liberado: sai
    assert q.indicadores(db)["ncs_abertas"] == 0


def test_inspecao_reprovada_bloqueia_lote_abre_nc_e_publica_evento(db, cena):
    c = cena["c"]
    db.execute(text("DELETE FROM core.outbox_evento"))
    i = q.registrar_inspecao(db, cena["plano"].id, {c["Espessura"]: 3.25, c["Aderência"]: 4.0, c["Aspecto visual"]: 1}, inspetor="ana", lote_id=cena["lote"])
    assert i.resultado == "reprovado" and [m.conforme for m in sorted(i.medicoes, key=lambda m: m.carac_id)].count(False) == 2
    with pytest.raises(est.SaldoInsuficiente):                                                        # lote bloqueado não é consumido (FEFO)
        est.registrar_movimento(db, item_id=cena["it"].id, quantidade=D(1), tipo="saida_venda")
    (nc,) = q.listar_ncs(db, status="aberta")
    assert nc.inspecao_id == i.id and "Espessura" in nc.descricao and "Aderência" in nc.descricao
    tipo, payload = db.execute(text("select tipo, payload from core.outbox_evento where tipo like '%InspecaoReprovada'")).one()
    assert payload["lote_id"] == cena["lote"] and sorted(payload["caracteristicas"]) == ["Aderência", "Espessura"]
    with pytest.raises(RegraViolada, match="justificativa"):
        q.liberar_lote(db, cena["lote"], usuario="chefe", justificativa="ok")
    q.liberar_lote(db, cena["lote"], usuario="chefe", justificativa="Reinspeção completa aprovada pelo laboratório")
    assert est.registrar_movimento(db, item_id=cena["it"].id, quantidade=D(1), tipo="saida_venda")


def test_medicoes_incompletas_ou_de_outro_plano_sao_recusadas(db, cena):
    c = cena["c"]
    with pytest.raises(RegraViolada, match="Faltam"):
        q.registrar_inspecao(db, cena["plano"].id, {c["Espessura"]: 3.0})
    with pytest.raises(RegraViolada, match="não pertence"):
        q.registrar_inspecao(db, cena["plano"].id, {**{v: 1 for v in c.values()}, 999999: 1})


def test_ciclo_de_vida_da_nao_conformidade(db, cena):
    nc = q.abrir_nc(db, descricao="Painéis com bolhas no lote 12", item_id=cena["it"].id, quantidade=D(15), usuario="ana")
    with pytest.raises(RegraViolada, match="disposição, causa"):
        q.tratar_nc(db, nc.id, status="fechada")
    q.tratar_nc(db, nc.id, status="em_analise", causa="Umidade no núcleo")
    with pytest.raises(RegraViolada, match="Disposição"):
        q.tratar_nc(db, nc.id, status="em_analise", disposicao="jogar_fora")
    q.tratar_nc(db, nc.id, status="fechada", disposicao="sucata", acao_corretiva="Secagem do PE antes da extrusão")
    assert nc.status == "fechada" and nc.fechado_em is not None
    with pytest.raises(Conflito):
        q.tratar_nc(db, nc.id, status="em_analise")


def test_cep_do_banco_e_laudo(db, cena):
    c = cena["c"]
    for k, v in enumerate(serie_estavel(n=12, media=3.0, desvio=0.02)):
        q.registrar_inspecao(db, cena["plano"].id, {c["Espessura"]: round(v, 3), c["Aderência"]: 6.0, c["Aspecto visual"]: 1}, lote_id=cena["lote"])
    r = q.cep(db, c["Espessura"])
    assert r["n"] == 12 and r["suficiente"] and r["capacidade"] == "capaz" and len(r["pontos"]) == 12
    with pytest.raises(RegraViolada):
        q.cep(db, c["Aspecto visual"])
    l = q.laudo(db, q.listar_inspecoes(db, limit=1)[0].id)
    assert l["item"]["codigo"] == "QL-FG" and l["lote"]["codigo"] == "L-QL-1" and {x["nome"] for x in l["caracteristicas"]} == set(c)
