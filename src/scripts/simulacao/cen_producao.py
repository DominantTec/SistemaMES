"""Ciclo venda → MRP → compra → produção → expedição → recebimento; ciclo de vida das OPs (cancelar, encerrar, refugo, WIP); MES."""
from __future__ import annotations

import time
from datetime import date, timedelta

from .base import D, escalar, sql
from .contexto import Ctx


def ciclo_completo(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("CICLO COMPLETO — venda → MRP → compra/produção → expedição → financeiro")
    ped = x.pedido("ALFA", [("AC-SUPORTE", 200)])
    ok(ped["status"] == "aprovado", "pedido aprovado", str(ped["status"]))
    ok(D(ped["total"]) == D(8400), "total do pedido = 200 × R$ 42", str(ped["total"]))
    x.esperar_outbox()

    r = c.post("/api/pcp/mrp/executar", {"horizonte_dias": 60})
    ok(r.status == 200, "MRP executa", str(r))
    sugs = r.json["sugestoes"]
    prod = [s for s in sugs if s["tipo"] == "producao" and s["item_id"] == x.id("AC-SUPORTE")]
    comp = [s for s in sugs if s["tipo"] == "compra"]
    ok(len(prod) == 1 and D(prod[0]["quantidade"]) == 200, "MRP sugere produzir 200 suportes", str(prod))
    chapa = [s for s in comp if s["item_id"] == x.id("MP-CHAPA")]
    ok(len(chapa) == 1, "MRP sugere comprar chapa", str(comp))
    if chapa:
        # 200 × 0,4 kg × (1 + 5 % de perda) = 84 kg → lote múltiplo de 100
        ok(D(chapa[0]["quantidade"]) == 100, "compra de chapa respeita o lote múltiplo (84 → 100 kg)", str(chapa[0]["quantidade"]))
    caixa = [s for s in comp if s["item_id"] == x.id("MP-CAIXA")]
    ok(len(caixa) == 1 and D(caixa[0]["quantidade"]) == 20, "compra de 20 caixas (0,1 por peça)", str(caixa))

    r = c.post(f"/api/pcp/mrp/sugestoes/{chapa[0]['id']}/converter", {})
    ok(r.status in (400, 422), "converter compra sem fornecedor é rejeitado", str(r))
    pcs = []
    for s in comp:
        r = c.post(f"/api/pcp/mrp/sugestoes/{s['id']}/converter", {"fornecedor_id": f.fornecedores["ACO"]})
        ok(r.status == 200, f"converte sugestão de compra (item {s['item_id']})", str(r))
        if r.status == 200:
            pcs.append(r.json["id"])
    ok(c.post(f"/api/pcp/mrp/sugestoes/{chapa[0]['id']}/converter", {"fornecedor_id": f.fornecedores["ACO"]}).status == 409,
       "sugestão já convertida não converte de novo")
    r = c.post(f"/api/pcp/mrp/sugestoes/{prod[0]['id']}/converter", {})
    ok(r.status == 200 and r.json["tipo"] == "ordem_producao", "converte sugestão em OP", str(r))
    op_id = r.json["id"]

    # sem material: libera e recebe a lista de faltas
    r = c.post(f"/api/pcp/ordens/{op_id}/liberar")
    ok(r.status == 409 or r.status == 200, "liberar OP planejada")
    if r.status == 200:
        faltas = r.json["faltas_de_material"]
        ok(len(faltas) == 2, "libera com faltas de material (chapa e caixa)", str(faltas))
    ok(c.post(f"/api/pcp/ordens/{op_id}/liberar").status == 409, "liberar duas vezes é rejeitado")
    # material chega
    for pid in pcs:
        c.obrigar(c.post(f"/api/suprimentos/pedidos/{pid}/enviar"))
        p = c.get(f"/api/suprimentos/pedidos/{pid}").json
        c.obrigar(c.post(f"/api/suprimentos/pedidos/{pid}/receber", {"linhas": [{"linha": l["linha"], "quantidade": l["quantidade"]} for l in p["itens"]]}))
    ok(x.fisico("MP-CHAPA") == 100, "100 kg de chapa em estoque")

    # produção: op10 prensa (100 + 100), op20 embalagem
    r = x.apontar(op_id, 20, 10)
    ok(r.status in (400, 409, 422), "operação 20 não produz antes de a 10 entregar peças (WIP)", str(r))
    r = x.apontar(op_id, 10, 100, 4)
    ok(r.status == 201, "op10: 100 boas + 4 refugo", str(r))
    o = x.get_op(op_id)
    ok(o["status"] == "em_execucao", "OP passa a em_execucao no 1º apontamento", o["status"])
    ok(D(o["quantidade_produzida"]) == 0, "OP ainda não produziu (só a última operação conta)", str(o["quantidade_produzida"]))
    r = x.apontar(op_id, 20, 150)
    ok(r.status in (400, 409, 422), "op20 não embala mais que a op10 entregou (150 > 100)", str(r))
    r = x.apontar(op_id, 20, 100)
    ok(r.status == 201, "op20 embala 100", str(r))
    o = x.get_op(op_id)
    ok(D(o["quantidade_produzida"]) == 100, "produzido = 100 após a última operação", str(o["quantidade_produzida"]))
    # backflush: (100 boas + 0 refugo na op20) → consumo só na ÚLTIMA operação
    consumo = D(escalar("SELECT COALESCE(SUM(-quantidade),0) FROM erp.movimento_estoque WHERE doc_tipo='ordem_producao' AND doc_id=%s AND item_id=%s",
                        op_id, x.id("MP-CHAPA")))
    ok(abs(consumo - D("104") * D("0.4") / D("0.95")) < D("0.001"),
       "consumo de chapa = (100 boas + 4 refugadas na op10) × 0,4 / 0,95 = 43,79 kg (o refugo da op10 gastou material)", str(consumo))
    ok(x.fisico("AC-SUPORTE") == 100, "100 suportes entraram no estoque", str(x.fisico("AC-SUPORTE")))
    r = x.apontar(op_id, 10, 100, 0)
    r = x.apontar(op_id, 20, 100)
    o = x.get_op(op_id)
    ok(o["status"] == "encerrada", "OP encerra sozinha ao completar a quantidade", o["status"])
    ok(D(o["quantidade_produzida"]) == 200 and D(o["quantidade_refugo"]) == 4, "200 produzidas, 4 refugos", f"{o['quantidade_produzida']}/{o['quantidade_refugo']}")
    ok(x.apontar(op_id, 20, 1).status == 409, "OP encerrada não aceita apontamento")
    ok(c.post(f"/api/pcp/ordens/{op_id}/cancelar").status == 409, "OP encerrada não cancela")
    ok(c.post(f"/api/pcp/ordens/{op_id}/encerrar").status == 409, "OP encerrada não encerra de novo")

    # expedição parcial e total
    p = c.get(f"/api/comercial/pedidos/{ped['id']}").json
    r = x.expedir(ped["id"], [(1, 250)])
    ok(r.status in (400, 409, 422), "expedir mais que o pedido é rejeitado", str(r))
    r = x.expedir(ped["id"], [(1, 120)])
    ok(r.status == 200 and r.json["status"] == "parcial", "expedição parcial (120)", str(r))
    r = x.expedir(ped["id"], [(1, 80)])
    ok(r.status == 200 and r.json["status"] == "atendido", "expedição final (80) → atendido", str(r))
    ok(x.expedir(ped["id"], [(1, 1)]).status == 409, "pedido atendido não expede mais")
    ok(x.fisico("AC-SUPORTE") == 0, "estoque de suportes zerado", str(x.fisico("AC-SUPORTE")))
    ok(c.post(f"/api/comercial/pedidos/{ped['id']}/cancelar").status == 409, "pedido atendido não cancela")
    x.esperar_outbox()
    tit = [t for t in x.titulos(tipo="receber") if t["origem_id"] == ped["id"]]
    ok(len(tit) == 2 and sum(D(t["valor"]) for t in tit) == D(8400), "2 títulos a receber somando R$ 8.400", str([(t["valor"], t["vencimento"]) for t in tit]))
    if tit:
        ok(all(date.fromisoformat(t["vencimento"]) == date.today() + timedelta(days=30) for t in tit), "vencimento = hoje + 30 d (prazo do cliente)")

    # margem e custo
    m = c.get(f"/api/financeiro/margem/pedidos/{ped['id']}")
    ok(m.status == 200, "margem do pedido calcula", str(m))
    cu = c.get(f"/api/financeiro/custos/ordens/{op_id}")
    ok(cu.status == 200, "custo da OP calcula", str(cu))
    if cu.status == 200:
        x.rel.nota("custo da OP (conferir)", str(cu.json)[:400], "info")


def ciclo_de_vida_op(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("OP — ciclo de vida, cancelamento, encerramento, refugo, validações")
    for cod, q in (("MP-CHAPA", 2000), ("MP-CAIXA", 500), ("MP-RESINA", 3000), ("MP-ADITIVO", 400), ("MP-BOBINA", 1000), ("MP-ADESIVO", 1000), ("MP-GRANULADO", 500)):
        x.comprar(cod, q)

    # validações de criação
    r = c.post("/api/pcp/ordens", {"item_id": x.id("MP-CHAPA"), "quantidade": 10})
    ok(r.status in (400, 409, 422), "não abre OP de matéria-prima", str(r))
    r = c.post("/api/pcp/ordens", {"item_id": x.id("AC-SUPORTE"), "quantidade": 0})
    ok(r.status in (400, 422), "OP com quantidade zero rejeitada", str(r))
    r = c.post("/api/pcp/ordens", {"item_id": x.id("AC-SUPORTE"), "quantidade": -5})
    ok(r.status in (400, 422), "OP com quantidade negativa rejeitada", str(r))
    r = c.post("/api/pcp/ordens", {"item_id": 987654, "quantidade": 5})
    ok(r.status in (400, 404, 422), "OP de item inexistente rejeitada", str(r))
    novo = c.obrigar(c.post("/api/cadastros/itens", {"codigo": "AC-SEMROT", "descricao": "Sem roteiro", "tipo": "acabado", "unidade": "UN"})).json
    r = c.post("/api/pcp/ordens", {"item_id": novo["id"], "quantidade": 5})
    ok(r.status in (400, 409, 422), "OP de item sem roteiro publicado rejeitada", str(r))

    # transições inválidas
    a = x.op("AC-SUPORTE", 50)
    ok(a["status"] == "planejada", "OP nasce planejada")
    ok(x.apontar(a["id"], 10, 1).status == 409, "planejada não aceita apontamento")
    ok(c.post(f"/api/pcp/ordens/{a['id']}/encerrar").status == 409, "planejada não encerra")
    ok(c.post(f"/api/pcp/ordens/{a['id']}/firmar").status == 200, "firma")
    ok(c.post(f"/api/pcp/ordens/{a['id']}/firmar").status == 409, "firmar duas vezes é rejeitado")
    ok(c.post(f"/api/pcp/ordens/{a['id']}/cancelar").status == 200, "cancela OP firme")
    ok(c.post(f"/api/pcp/ordens/{a['id']}/liberar").status == 409, "OP cancelada não libera")
    ok(c.post(f"/api/pcp/ordens/{a['id']}/cancelar").status == 409, "cancelar duas vezes é rejeitado")
    ok(c.get("/api/pcp/ordens/9999999").status == 404, "OP inexistente = 404")

    # cancelar após liberar libera reservas
    b = x.op("AC-SUPORTE", 100)
    r = x.liberar(b["id"])
    ok(r.status == 200 and not r.json["faltas_de_material"], "libera com material suficiente", str(r)[:200])
    p = x.pos("MP-CHAPA")
    ok(abs(p["reservado"] - D("42.1053")) < D("0.001"), "reserva 100×0,4/(1−5 %) = 42,105 kg de chapa", str(p))
    ok(c.post(f"/api/pcp/ordens/{b['id']}/cancelar").status == 200, "cancela OP liberada (sem produção)")
    ok(x.pos("MP-CHAPA")["reservado"] == 0, "reserva devolvida ao cancelar", str(x.pos("MP-CHAPA")))

    # cancelar no meio (com produção) é barrado; encerrar antecipado (short close) é o caminho
    d = x.op("AC-SUPORTE", 100)
    x.liberar(d["id"])
    x.apontar(d["id"], 10, 60, 0)
    ok(c.post(f"/api/pcp/ordens/{d['id']}/cancelar").status == 409, "OP com peças já feitas na op10 (WIP) não pode ser cancelada",
       "cancelou e as 60 peças em processo sumiram sem baixa de material")
    if x.get_op(d["id"])["status"] == "cancelada":
        d = x.op("AC-SUPORTE", 100); x.liberar(d["id"]); x.apontar(d["id"], 10, 60, 0)
    x.apontar(d["id"], 20, 60)
    r = c.post(f"/api/pcp/ordens/{d['id']}/encerrar")
    ok(r.status == 200 and r.json["status"] == "encerrada", "encerramento antecipado (short close) com 60 de 100", str(r)[:200])
    o = x.get_op(d["id"])
    ok(D(o["quantidade_produzida"]) == 60, "produzido = 60", str(o["quantidade_produzida"]))
    ok(all(op["status"] == "concluida" for op in o["operacoes"]), "todas as operações concluídas no encerramento", str([op["status"] for op in o["operacoes"]]))
    ok(x.pos("MP-CHAPA")["reservado"] == 0, "sem reserva pendente após encerrar", str(x.pos("MP-CHAPA")))

    # encerrar com peças paradas no meio do roteiro (WIP): o material delas é baixado como refugo
    w = x.op("AC-SUPORTE", 100)
    x.liberar(w["id"])
    x.apontar(w["id"], 10, 80, 0)
    x.apontar(w["id"], 20, 50, 0)
    chapa0 = x.fisico("MP-CHAPA")
    r = c.post(f"/api/pcp/ordens/{w['id']}/encerrar")
    ok(r.status == 200, "encerra com 80 na op10 e 50 na op20 (30 peças em processo)", str(r)[:160])
    o = x.get_op(w["id"])
    ok(D(o["quantidade_produzida"]) == 50 and D(o["quantidade_refugo"]) == 30, "50 produzidas e as 30 em processo viram refugo", f"{o['quantidade_produzida']}/{o['quantidade_refugo']}")
    baixa = chapa0 - x.fisico("MP-CHAPA")
    ok(abs(baixa - D(30) * D("0.4") / D("0.95")) < D("0.001"), "material das 30 peças em processo foi baixado (12,63 kg)", str(baixa))
    # OP só com peças na op10 (nada acabado): não cancela, mas encerra e baixa tudo como refugo
    w2 = x.op("AC-SUPORTE", 100)
    x.liberar(w2["id"])
    x.apontar(w2["id"], 10, 40, 0)
    ok(c.post(f"/api/pcp/ordens/{w2['id']}/cancelar").status == 409, "OP só com WIP na op10 não cancela")
    ok(c.post(f"/api/pcp/ordens/{w2['id']}/encerrar").status == 200, "OP só com WIP encerra (tudo vira refugo)")
    ok(D(x.get_op(w2["id"])["quantidade_refugo"]) == 40, "40 peças em processo viraram refugo", str(x.get_op(w2["id"])["quantidade_refugo"]))

    # validações de apontamento
    e = x.op("AC-SUPORTE", 100)
    x.liberar(e["id"])
    ok(x.apontar(e["id"], 10, 0, 0).status in (400, 422), "apontamento zerado rejeitado")
    ok(c.post(f"/api/pcp/ordens/{e['id']}/apontar", {"sequencia": 10, "quantidade_boa": -3}).status in (400, 422), "apontamento negativo rejeitado")
    ok(x.apontar(e["id"], 99, 5).status in (400, 422), "operação inexistente rejeitada")
    r = x.apontar(e["id"], 10, 130)
    ok(r.status in (400, 409, 422), "superprodução (130 de 100) na 1ª operação é barrada (tolerância de 10 %)", f"veio {r.status}")
    ok(x.apontar(e["id"], 10, 100).status == 201, "op10 apontou as 100")
    r = x.apontar(e["id"], 10, 20)
    ok(r.status in (400, 409, 422), "op10 não passa de 110 (100 + 10 % de tolerância)", f"veio {r.status}")
    ok(x.apontar(e["id"], 10, 10).status == 201, "mas aceita até o limite da tolerância (110)")

    # refugo consome material
    g = x.op("AC-TAMPA", 100)
    antes = x.fisico("MP-GRANULADO")
    x.liberar(g["id"])
    x.apontar(g["id"], 10, 90, 10)
    depois = x.fisico("MP-GRANULADO")
    ok(abs((antes - depois) - D("25.5102")) < D("0.001"), "consumo = (90 boas + 10 refugo) × 0,25 / 0,98 = 25,51 kg", str(antes - depois))
    o = x.get_op(g["id"])
    ok(o["status"] == "em_execucao" and D(o["quantidade_produzida"]) == 90, "OP com 90/100 continua aberta")
    x.apontar(g["id"], 10, 10)
    ok(x.get_op(g["id"])["status"] == "encerrada", "fecha ao completar 100 boas (refugo não conta)")

    # BOM revisada depois da criação da OP: a OP mantém a BOM congelada?
    h = x.op("AC-TAMPA", 100)
    bom_id = h["id"] and escalar("SELECT bom_id FROM erp.ordem_producao WHERE id=%s", h["id"])
    r = c.obrigar(c.post(f"/api/cadastros/itens/{x.id('AC-TAMPA')}/bom", {"quantidade_base": 1, "linhas": [{"componente_id": x.id("MP-GRANULADO"), "quantidade": 1.0, "perda_pct": 0}]}))
    c.obrigar(c.post(f"/api/cadastros/bom/{r.json['id']}/publicar"))
    x.liberar(h["id"])
    antes = x.fisico("MP-GRANULADO")
    x.apontar(h["id"], 10, 100)
    gasto = antes - x.fisico("MP-GRANULADO")
    ok(abs(gasto - D("25.5102")) < D("0.001"), "OP aberta antes da revisão da BOM consome pela BOM CONGELADA (25,51 kg, não 100 kg)", f"consumiu {gasto} kg")
    r = c.obrigar(c.post(f"/api/cadastros/itens/{x.id('AC-TAMPA')}/bom", {"quantidade_base": 1, "linhas": [{"componente_id": x.id("MP-GRANULADO"), "quantidade": 0.25, "perda_pct": 2}]}))
    c.obrigar(c.post(f"/api/cadastros/bom/{r.json['id']}/publicar"))


def mes_pecas(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("MES — contador da máquina (peças) vira apontamento, estoque e custo")
    for cod, q in (("MP-CHAPA", 500), ("MP-CAIXA", 200)):
        x.comprar(cod, q)
    o = x.op("AC-SUPORTE", 100)
    r = x.liberar(o["id"])
    ok(r.status == 200, "libera OP com máquina física no roteiro", str(r)[:150])
    o = x.get_op(o["id"])
    ok(o["id_ordem_legado"] is not None, "sombra criada no chão de fábrica", str(o["id_ordem_legado"]))
    leg = sql("SELECT nu_quantidade, tx_status FROM tb_ordem_producao WHERE id_ordem=%s", o["id_ordem_legado"])[0]
    ok(leg[0] == 100, "sombra com meta = 100", str(leg))

    x.contador(o["id"], 30, 1)
    x.sync_mes()
    op10 = [q for q in x.get_op(o["id"])["operacoes"] if q["sequencia"] == 10][0]
    ok(D(op10["quantidade_boa"]) == 30 and D(op10["quantidade_refugo"]) == 1, "contador 30/1 → op10 30 boas 1 refugo", str(op10))
    x.sync_mes()
    op10 = [q for q in x.get_op(o["id"])["operacoes"] if q["sequencia"] == 10][0]
    ok(D(op10["quantidade_boa"]) == 30, "sincronizar de novo não duplica (idempotente)", str(op10["quantidade_boa"]))

    # contador zerado no CLP (queda de energia / troca de turno) e volta a contar
    x.contador(o["id"], 0, 0)
    x.sync_mes()
    x.contador(o["id"], 12, 0)
    x.sync_mes()
    op10 = [q for q in x.get_op(o["id"])["operacoes"] if q["sequencia"] == 10][0]
    ok(D(op10["quantidade_boa"]) == 42, "contador reiniciado no CLP: as 12 peças novas entram (30 + 12 = 42)", f"op10 tem {op10['quantidade_boa']} boas (peças perdidas até o contador passar do valor antigo)")

    # concorrência: várias sincronizações simultâneas não podem duplicar o delta
    from concurrent.futures import ThreadPoolExecutor
    ant = D(op10["quantidade_boa"])                       # 42: o contador foi a 30, reiniciou e está em 12
    x.contador(o["id"], 100)                               # 100 − 12 = 88 peças novas desde a última leitura
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda _: x.sync_mes(), range(8)))
    time.sleep(6)                                          # + o laço de fundo de 5 s
    op10 = [q for q in x.get_op(o["id"])["operacoes"] if q["sequencia"] == 10][0]
    n_ap = escalar("SELECT COALESCE(SUM(a.quantidade_boa),0) FROM erp.apontamento a JOIN erp.ordem_operacao p ON p.id=a.operacao_id WHERE p.ordem_id=%s AND p.sequencia=10 AND a.origem='mes'", o["id"])
    ok(D(op10["quantidade_boa"]) == D(n_ap), "op10 == soma dos apontamentos MES (sem perda em corrida)", f"{op10['quantidade_boa']} vs {n_ap}")
    ok(D(op10["quantidade_boa"]) == ant + 88, "8 sincronizações simultâneas contam o delta uma única vez (42 + 88 = 130)", f"op10 = {op10['quantidade_boa']}")
