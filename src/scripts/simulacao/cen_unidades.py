"""Resultado da máquina parametrizável: peça, metro, kg, m² — do contador bruto do CLP até o estoque do item."""
from __future__ import annotations

from .base import D, escalar, sql
from .contexto import Ctx


def _op(x: Ctx, op_id: int, seq: int) -> dict:
    return next(o for o in x.get_op(op_id)["operacoes"] if o["sequencia"] == seq)


def _ap(op_id: int) -> list[tuple]:
    return sql("SELECT a.origem, a.quantidade_boa, a.quantidade_refugo, a.medida_boa, a.medida_refugo, a.unidade_medida, a.contador_boa "
               "FROM erp.apontamento a JOIN erp.ordem_operacao p ON p.id=a.operacao_id WHERE p.ordem_id=%s ORDER BY a.id", op_id)


def unidades(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("RESULTADO DA MÁQUINA — peça, metro, kg e m² parametrizáveis")

    # ── validação do cadastro ─────────────────────────────────────────────────
    base = {"codigo": "TMP-X", "nome": "tmp", "tipo": "maquina", "capacidade_horas_dia": 8, "eficiencia_pct": 80}
    ok(c.post("/api/cadastros/centros", {**base, "unidade_saida": "XX"}).status in (400, 422), "unidade de saída inexistente rejeitada")
    ok(c.post("/api/cadastros/centros", {**base, "fator_contador": 0}).status in (400, 422), "fator do contador zero rejeitado")
    ok(c.post("/api/cadastros/centros", {**base, "fator_contador": -1}).status in (400, 422), "fator do contador negativo rejeitado")
    r = c.post("/api/cadastros/centros", {**base, "unidade_saida": "KG", "fator_contador": 0.25})
    ok(r.status == 201 and r.json["unidade_saida"] == "KG" and D(r.json["fator_contador"]) == D("0.25"), "centro nasce com a unidade e o fator configurados", str(r))
    tmp = r.json["id"]
    r = c.put(f"/api/cadastros/centros/{tmp}", {**base, "unidade_saida": "M2", "fator_contador": 2})
    ok(r.status == 200 and r.json["unidade_saida"] == "M2", "muda a unidade do centro", str(r))
    r = c.post(f"/api/cadastros/itens/{x.id('AC-TAMPA')}/roteiro", {"operacoes": [{"sequencia": 10, "centro_trabalho_id": tmp, "fator_item": 0}]})
    ok(r.status in (400, 422), "fator_item zero rejeitado no roteiro", str(r))

    cen = {k["codigo"]: k for k in c.get("/api/cadastros/centros").json}
    ok(cen["EXT-01"]["unidade_saida"] == "M" and D(cen["EXT-01"]["fator_contador"]) == D("0.001"), "EXT-01 mede em metros (encoder de 1 mm/pulso)", str(cen["EXT-01"]))
    ok(cen["MIS-01"]["unidade_saida"] == "KG" and cen["PRE-01"]["unidade_saida"] == "UN", "MIS-01 em kg, PRE-01 em peças (padrão)")

    # ── estoque para produzir ─────────────────────────────────────────────────
    for cod, q in (("MP-RESINA", 3000), ("MP-ADITIVO", 400), ("MP-BOBINA", 1000), ("MP-ADESIVO", 1000), ("MP-GRANULADO", 1000)):
        x.comprar(cod, q)

    # ── KG: misturador, balança em pulsos de 0,1 kg; item em kg ────────────────
    mist = x.op("SA-COMPOSTO", 300)
    x.liberar(mist["id"])
    leg = escalar("SELECT nu_quantidade FROM tb_ordem_producao WHERE id_ordem=%s", x.get_op(mist["id"])["id_ordem_legado"])
    ok(leg == 3000, "sombra do misturador com meta em PULSOS (300 kg ÷ 0,1 = 3000)", str(leg))
    x.contador(mist["id"], 1250)
    x.sync_mes()
    o = _op(x, mist["id"], 10)
    ok(D(o["quantidade_boa"]) == D("125") and D(o["medida_boa"]) == D("125"), "1250 pulsos × 0,1 = 125 kg no item", str(o))
    ap = _ap(mist["id"])
    ok(ap and ap[0][5] == "KG" and ap[0][6] == D(1250), "apontamento guarda unidade KG e o contador bruto (1250)", str(ap))
    x.contador(mist["id"], 3000)
    x.sync_mes()
    ok(x.get_op(mist["id"])["status"] == "encerrada" and x.fisico("SA-COMPOSTO") == 300, "3000 pulsos = 300 kg: OP encerra e o composto entra no estoque", f"{x.get_op(mist['id'])['status']} / {x.fisico('SA-COMPOSTO')}")

    # ── METRO: extrusora, encoder em mm; item vendido por metro ────────────────
    per = x.op("AC-PERFILM", 500)
    x.liberar(per["id"])
    leg = escalar("SELECT nu_quantidade FROM tb_ordem_producao WHERE id_ordem=%s", x.get_op(per["id"])["id_ordem_legado"])
    ok(leg == 500000, "sombra da extrusora com meta em PULSOS (500 m ÷ 0,001 = 500 000)", str(leg))
    x.contador(per["id"], 120000, 2500)
    x.sync_mes()
    o = _op(x, per["id"], 10)
    ok(D(o["quantidade_boa"]) == 120 and D(o["quantidade_refugo"]) == D("2.5"), "120 000 pulsos = 120 m boas e 2 500 = 2,5 m de refugo", str(o))
    x.contador(per["id"], 0, 0)
    x.sync_mes()
    x.contador(per["id"], 30000, 2500)
    x.sync_mes()
    o = _op(x, per["id"], 10)
    ok(D(o["quantidade_boa"]) == 150, "contador reiniciado no CLP: os 30 m novos entram (120 + 30 = 150 m)", f"{o['quantidade_boa']} m")
    x.sync_mes()
    ok(D(_op(x, per["id"], 10)["quantidade_boa"]) == 150, "sincronizar de novo não duplica")
    r = x.apontar(per["id"], 10, 50, unidade="item")
    ok(r.status == 201, "apontamento manual em unidade do item (50 m)", str(r))
    r = x.apontar(per["id"], 10, 25, unidade="maquina")
    ok(r.status == 201 and D(r.json["apontado"]["item_boa"]) == 25, "apontamento manual na unidade da máquina (25 m; item também em m)", str(r)[:200])
    ok(D(_op(x, per["id"], 10)["quantidade_boa"]) == 225, "total 150 + 50 + 25 = 225 m", str(_op(x, per["id"], 10)["quantidade_boa"]))
    ok(x.fisico("AC-PERFILM") == 225, "225 m no estoque do item", str(x.fisico("AC-PERFILM")))
    # material: 0,3 kg de composto por metro, com 3 % de perda → (225 + 2,5 + 2,5) m
    gasto = D(escalar("SELECT COALESCE(SUM(-quantidade),0) FROM erp.movimento_estoque WHERE doc_tipo='ordem_producao' AND doc_id=%s AND item_id=%s", per["id"], x.id("SA-COMPOSTO")))
    esperado = D("0.3") / D("0.97") * (D(225) + D("2.5") + D("2.5"))
    ok(abs(gasto - esperado) < D("0.01"), f"consumo de composto = {esperado:.3f} kg (boas + refugo, em metros)", str(gasto))
    r = c.post(f"/api/pcp/ordens/{per['id']}/encerrar")
    ok(r.status == 200, "encerra por quantidade produzida (225 de 500 m)", str(r)[:200])

    # ── PEÇA a partir de METRO: extrusora produz barra de 6 m (fator_item 1/6) ──
    x.ajustar("SA-COMPOSTO", 500, 8.4)
    bar = x.op("AC-PERFIL6", 100)
    x.liberar(bar["id"])
    x.contador(bar["id"], 60000)
    x.sync_mes()
    o = _op(x, bar["id"], 10)
    ok(abs(D(o["quantidade_boa"]) - 10) < D("0.0002") and D(o["medida_boa"]) == 60, "60 m de perfil = 10 barras (peças) no item; a máquina leu 60 m", str(o))
    barras0 = x.fisico("AC-PERFIL6")
    r = x.apontar(bar["id"], 10, 30, unidade="maquina")
    ok(r.status == 201 and abs(D(r.json["apontado"]["item_boa"]) - 5) < D("0.0002"), "30 m lançados à mão = 5 barras", str(r)[:220])
    o = _op(x, bar["id"], 10)
    disponivel = D(o["quantidade_boa"])
    r = x.apontar(bar["id"], 20, disponivel + 1, unidade="item")
    ok(r.status in (400, 409, 422), "inspeção não passa mais barras do que a extrusora entregou (WIP em peças)", str(r))
    r = x.apontar(bar["id"], 20, 15, unidade="item")
    ok(r.status == 201, "inspeciona 15 barras", str(r)[:160])
    ok(abs(x.fisico("AC-PERFIL6") - barras0 - 15) < D("0.0002"), "+15 barras no estoque", str(x.fisico("AC-PERFIL6") - barras0))
    lotes = c.get(f"/api/estoque/lotes?item_id={x.id('AC-PERFIL6')}").json
    ok(any(l["codigo"] == x.get_op(bar["id"])["numero"] for l in lotes), "lote da barra = número da OP")

    # ── PEÇA a partir de KG: injetora pesa a saída em gramas; 1 kg = 4 tampas ───
    tam = x.op("AC-TAMPA", 400)
    x.liberar(tam["id"])
    leg = escalar("SELECT nu_quantidade FROM tb_ordem_producao WHERE id_ordem=%s", x.get_op(tam["id"])["id_ordem_legado"])
    ok(leg == 100000, "sombra da injetora com meta em gramas (400 tampas ÷ 4 ÷ 0,001 = 100 000)", str(leg))
    x.contador(tam["id"], 25000, 500)
    x.sync_mes()
    o = _op(x, tam["id"], 10)
    ok(D(o["quantidade_boa"]) == 100 and D(o["quantidade_refugo"]) == 2, "25 000 g = 100 tampas boas; 500 g = 2 tampas de refugo", str(o))
    x.contador(tam["id"], 100000, 500)
    x.sync_mes()
    o = x.get_op(tam["id"])
    ok(o["status"] == "encerrada" and D(o["quantidade_produzida"]) == 400, "100 000 g = 400 tampas: OP encerra", f"{o['status']} {o['quantidade_produzida']}")
    ok(x.fisico("AC-TAMPA") >= 400, "tampas no estoque")

    # ── M² a partir de M: laminadora conta metros lineares de bobina de 1,25 m ─
    pai = x.op("AC-PAINEL", 100)
    x.liberar(pai["id"])
    leg = escalar("SELECT nu_quantidade FROM tb_ordem_producao WHERE id_ordem=%s", x.get_op(pai["id"])["id_ordem_legado"])
    ok(leg == 80, "sombra da laminadora com meta em metros lineares (100 m² ÷ 1,25 = 80)", str(leg))
    painel0 = x.fisico("AC-PAINEL")
    x.contador(pai["id"], 40)
    x.sync_mes()
    o = _op(x, pai["id"], 10)
    ok(D(o["quantidade_boa"]) == 50 and D(o["medida_boa"]) == 40, "40 m lineares = 50 m² de painel", str(o))
    r = x.apontar(pai["id"], 20, 50, unidade="item")
    ok(r.status == 201, "embalagem lança 50 m²", str(r)[:160])
    ok(x.fisico("AC-PAINEL") - painel0 == 50, "+50 m² no estoque", str(x.fisico("AC-PAINEL") - painel0))

    # ── consulta: a API devolve a medida da máquina junto com a do item ─────────
    o = _op(x, pai["id"], 10)
    ok("medida_boa" in o and "fator_item" in o, "operação expõe medida_boa e fator_item", str(o))
    # OP nova congela o fator: mudar o roteiro depois não altera a OP já criada
    r = c.obrigar(c.post(f"/api/cadastros/itens/{x.id('AC-PAINEL')}/roteiro", {"operacoes": [
        {"sequencia": 10, "centro_trabalho_id": f.centros["LAM-01"], "ciclo_seg": 20, "fator_item": 2},
        {"sequencia": 20, "centro_trabalho_id": f.centros["EMB-01"], "ciclo_seg": 30}]}))
    c.obrigar(c.post(f"/api/cadastros/roteiro/{r.json['id']}/publicar"))
    ok(D(_op(x, pai["id"], 10)["fator_item"]) == D("1.25"), "OP já criada mantém o fator congelado (1,25)", str(_op(x, pai["id"], 10)["fator_item"]))
    nova = x.op("AC-PAINEL", 10)
    ok(D(_op(x, nova["id"], 10)["fator_item"]) == 2, "OP nova nasce com o fator vigente (2)", str(_op(x, nova["id"], 10)["fator_item"]))
    # volta o roteiro ao original para não contaminar outros cenários
    r = c.obrigar(c.post(f"/api/cadastros/itens/{x.id('AC-PAINEL')}/roteiro", {"operacoes": [
        {"sequencia": 10, "centro_trabalho_id": f.centros["LAM-01"], "ciclo_seg": 20, "fator_item": 1.25},
        {"sequencia": 20, "centro_trabalho_id": f.centros["EMB-01"], "ciclo_seg": 30}]}))
    c.obrigar(c.post(f"/api/cadastros/roteiro/{r.json['id']}/publicar"))
