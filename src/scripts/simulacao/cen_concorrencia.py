"""Corridas: várias requisições simultâneas sobre o mesmo documento (duplo clique, integrações, operadores em paralelo)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .base import Cliente, D, escalar
from .contexto import Ctx


def _paralelo(x: Ctx, n: int, fn):
    """Roda `fn(cliente, i)` em n threads, cada uma com o seu cliente autenticado."""
    clientes = [Cliente(x.rel).login() for _ in range(n)]
    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(lambda i: fn(clientes[i], i), range(n)))


def corridas(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("CONCORRÊNCIA — corridas sobre o mesmo documento")
    x.comprar("MP-GRANULADO", 5000)
    x.comprar("MP-CAIXA", 300)

    # 1. apontamentos simultâneos na mesma OP
    o = x.op("AC-TAMPA", 1000)
    x.liberar(o["id"])
    res = _paralelo(x, 20, lambda cl, i: cl.post(f"/api/pcp/ordens/{o['id']}/apontar", {"sequencia": 10, "quantidade_boa": 10, "quantidade_refugo": 1, "unidade": "item"}))
    aceitos = sum(1 for r in res if r.status == 201)
    ok(aceitos == 20, "20 apontamentos simultâneos aceitos", f"{aceitos} aceitos: {[r.status for r in res if r.status != 201]}")
    op = x.get_op(o["id"])
    ok(D(op["operacoes"][0]["quantidade_boa"]) == 10 * aceitos, "quantidade da operação == soma dos apontamentos (sem atualização perdida)",
       f"operação {op['operacoes'][0]['quantidade_boa']} vs {10 * aceitos}")
    ok(D(op["quantidade_produzida"]) == 10 * aceitos, "quantidade produzida da OP == soma", f"{op['quantidade_produzida']} vs {10 * aceitos}")
    ap = D(escalar("SELECT COALESCE(SUM(a.quantidade_boa),0) FROM erp.apontamento a JOIN erp.ordem_operacao p ON p.id=a.operacao_id WHERE p.ordem_id=%s", o["id"]))
    ent = D(escalar("SELECT COALESCE(SUM(quantidade),0) FROM erp.movimento_estoque WHERE doc_tipo='ordem_producao' AND doc_id=%s AND tipo='entrada_producao'", o["id"]))
    ok(ap == ent, "entrada no estoque == soma dos apontamentos", f"apontado {ap} / entrou {ent}")
    ref = D(op["quantidade_refugo"])
    ok(ref == aceitos, "refugo da OP == soma dos apontamentos", f"{ref} vs {aceitos}")

    # 2. expedições simultâneas do mesmo pedido (venda dupla)
    x.definir_saldo("AC-TAMPA", 500)
    ped = x.pedido("BETA", [("AC-TAMPA", 100)])
    res = _paralelo(x, 4, lambda cl, i: cl.post(f"/api/comercial/pedidos/{ped['id']}/expedir", {"linhas": [{"linha": 1, "quantidade": 80}]}))
    sucessos = [r for r in res if r.status == 200]
    p = c.get(f"/api/comercial/pedidos/{ped['id']}").json
    ok(len(sucessos) == 1, "só 1 de 4 expedições de 80 passa (pedido é de 100)", f"{len(sucessos)} passaram; atendido = {p['itens'][0]['quantidade_atendida']}")
    ok(D(p["itens"][0]["quantidade_atendida"]) <= 100, "nunca expede mais que o pedido", str(p["itens"][0]["quantidade_atendida"]))

    # 3. recebimentos simultâneos da mesma linha
    pc = c.obrigar(c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["QUI"], "itens": [{"item_id": x.id("MP-ADITIVO"), "quantidade": 100, "preco_unitario": 20}]})).json
    c.obrigar(c.post(f"/api/suprimentos/pedidos/{pc['id']}/enviar"))
    res = _paralelo(x, 5, lambda cl, i: cl.post(f"/api/suprimentos/pedidos/{pc['id']}/receber", {"linhas": [{"linha": 1, "quantidade": 60}]}))
    ok(sum(1 for r in res if r.status == 201) == 1, "só 1 de 5 recebimentos de 60 passa (pedido é de 100)", f"{sum(1 for r in res if r.status == 201)} passaram")
    rec = D(escalar("SELECT quantidade_recebida FROM erp.pedido_compra_item WHERE pedido_id=%s", pc["id"]))
    led = D(escalar("SELECT COALESCE(SUM(quantidade),0) FROM erp.movimento_estoque WHERE doc_tipo='pedido_compra' AND doc_id=%s", pc["id"]))
    ok(rec == led, "recebido no pedido == entrada no ledger", f"{rec} vs {led}")

    # 4. aprovação dupla
    pv = c.obrigar(c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["GAMA"], "itens": [{"item_id": x.id("AC-TAMPA"), "quantidade": 10}]})).json
    res = _paralelo(x, 5, lambda cl, i: cl.post(f"/api/comercial/pedidos/{pv['id']}/aprovar"))
    ok(sum(1 for r in res if r.status == 200) == 1, "só 1 de 5 aprovações passa", str([r.status for r in res]))
    x.esperar_outbox()
    ev = escalar("SELECT count(*) FROM core.outbox_evento WHERE tipo ILIKE '%%PedidoVendaAprovado%%' AND payload->>'pedido_id' = %s", str(pv["id"]))
    ok(ev == 1, "evento PedidoVendaAprovado publicado uma única vez", f"{ev} eventos")

    # 5. baixa dupla de título
    t = c.obrigar(c.post("/api/financeiro/titulos", {"tipo": "receber", "valor": 1000, "vencimento": "2026-12-01", "descricao": "corrida", "pessoa_id": f.clientes["ALFA"]})).json
    res = _paralelo(x, 5, lambda cl, i: cl.post(f"/api/financeiro/titulos/{t['id']}/baixar", {"valor": 1000}))
    ok(sum(1 for r in res if r.status == 200) == 1, "só 1 de 5 baixas de R$ 1.000 passa", str([r.status for r in res]))
    tt = [y for y in x.titulos() if y["id"] == t["id"]][0]
    ok(D(tt["valor_pago"]) == 1000, "valor pago = 1000 (sem baixa em dobro)", str(tt["valor_pago"]))

    # 6. saídas de estoque simultâneas além do saldo
    x.definir_saldo("MP-ADESIVO", 100)
    res = _paralelo(x, 10, lambda cl, i: cl.post("/api/estoque/movimentos", {"item_id": x.id("MP-ADESIVO"), "tipo": "saida_venda", "quantidade": 30}))
    passaram = sum(1 for r in res if r.status == 201)
    fis = x.fisico("MP-ADESIVO")
    ok(fis >= 0, "saldo nunca fica negativo com saídas simultâneas", f"passaram {passaram}, saldo {fis}")

    # 7. reservas simultâneas
    x.definir_saldo("MP-CAIXA", 100)
    res = _paralelo(x, 5, lambda cl, i: cl.post("/api/estoque/reservas", {"item_id": x.id("MP-CAIXA"), "quantidade": 60, "doc_tipo": "corrida", "doc_id": i + 1}))
    ok(sum(1 for r in res if r.status in (200, 201)) == 1, "só 1 de 5 reservas de 60 passa (disponível 100)", str([r.status for r in res]))
    p = x.pos("MP-CAIXA")
    ok(p["reservado"] <= p["fisico"], "reservado não passa do físico", str(p))

    # 8. duas liberações da mesma OP
    o2 = x.op("AC-TAMPA", 10)
    res = _paralelo(x, 5, lambda cl, i: cl.post(f"/api/pcp/ordens/{o2['id']}/liberar"))
    ok(sum(1 for r in res if r.status == 200) == 1, "só 1 de 5 liberações passa", str([r.status for r in res]))
    sombras = escalar("SELECT count(*) FROM tb_ordem_producao WHERE nu_numero_op = %s", o2["numero"])
    ok(sombras == 1, "uma única sombra no chão de fábrica", f"{sombras} sombras")
