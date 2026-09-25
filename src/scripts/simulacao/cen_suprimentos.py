"""Compras → recebimento → contas a pagar; estoque (reserva, saldo negativo, inventário, transferência, lote)."""
from __future__ import annotations

from datetime import date, timedelta

from .base import D, escalar
from .contexto import Ctx


def compras(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("COMPRAS — validações e ciclo completo")
    ci = x.id("MP-CHAPA")

    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["ACO"], "itens": []})
    ok(r.status in (400, 409, 422), "pedido de compra sem itens é rejeitado", str(r))
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.clientes["ALFA"], "itens": [{"item_id": ci, "quantidade": 10, "preco_unitario": 1}]})
    ok(r.status in (400, 409, 422), "cliente que não é fornecedor não recebe pedido de compra", str(r))
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["ACO"], "itens": [{"item_id": ci, "quantidade": -5, "preco_unitario": 1}]})
    ok(r.status in (400, 409, 422), "quantidade negativa rejeitada", str(r))
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["ACO"], "itens": [{"item_id": 99999, "quantidade": 5, "preco_unitario": 1}]})
    ok(r.status in (400, 404, 409, 422), "item inexistente rejeitado", str(r))
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["ACO"], "itens": [{"item_id": ci, "quantidade": 100}]})
    ok(r.status == 201 and D(r.json["itens"][0]["preco_unitario"]) == D("8.5"), "preço omitido herda o custo padrão do item", str(r))
    pid_zero = r.json["id"]

    # preço zero
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["ACO"], "itens": [{"item_id": x.id("MP-CAIXA"), "quantidade": 10, "preco_unitario": 0}]})
    pz = r.json["id"]
    ok(c.post(f"/api/suprimentos/pedidos/{pz}/enviar").status == 422 or c.post(f"/api/suprimentos/pedidos/{pz}/enviar").status in (400, 409),
       "não envia pedido com preço zero")

    # receber sem enviar
    ok(c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": [{"linha": 1, "quantidade": 10}]}).status == 409, "não recebe pedido em rascunho")
    # editar rascunho
    r = c.put(f"/api/suprimentos/pedidos/{pid_zero}", {"itens": [{"item_id": ci, "quantidade": 1000, "preco_unitario": 8.5}]})
    ok(r.status == 200 and D(r.json["total"]) == D(8500), "edita pedido em rascunho e recalcula total", str(r))
    c.obrigar(c.post(f"/api/suprimentos/pedidos/{pid_zero}/enviar"))
    ok(c.put(f"/api/suprimentos/pedidos/{pid_zero}", {"observacoes": "x"}).status == 409, "pedido enviado não é mais editável")

    # recebimentos parciais
    antes = x.fisico("MP-CHAPA")
    r = c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": [{"linha": 1, "quantidade": 400}], "nota_fiscal": "NF-1"})
    ok(r.status == 201 and r.json["pedido"] == "parcial", "1º recebimento parcial", str(r))
    r = c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": [{"linha": 1, "quantidade": 700}]})
    ok(r.status in (400, 409, 422), "recebimento acima do pendente é rejeitado", str(r))
    ok(c.post(f"/api/suprimentos/pedidos/{pid_zero}/cancelar").status == 409, "pedido com recebimento não cancela")
    r = c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": [{"linha": 9, "quantidade": 1}]})
    ok(r.status in (400, 409, 422), "linha inexistente rejeitada", str(r))
    r = c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": []})
    ok(r.status in (400, 409, 422), "recebimento sem linhas rejeitado", str(r))
    r = c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": [{"linha": 1, "quantidade": 600}]})
    ok(r.status == 201 and r.json["pedido"] == "recebido", "2º recebimento fecha o pedido", str(r))
    ok(c.post(f"/api/suprimentos/pedidos/{pid_zero}/receber", {"linhas": [{"linha": 1, "quantidade": 1}]}).status == 409, "pedido recebido não recebe mais")
    ok(x.fisico("MP-CHAPA") - antes == 1000, "estoque físico subiu exatamente 1000 kg", f"{x.fisico('MP-CHAPA') - antes}")

    # cancelamento
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["ACO"], "itens": [{"item_id": ci, "quantidade": 50, "preco_unitario": 9}]})
    pc = r.json["id"]
    ok(c.post(f"/api/suprimentos/pedidos/{pc}/cancelar").status == 200, "cancela rascunho")
    ok(c.post(f"/api/suprimentos/pedidos/{pc}/cancelar").status == 409, "cancelar duas vezes é rejeitado")
    ok(c.post(f"/api/suprimentos/pedidos/{pc}/enviar").status == 409, "pedido cancelado não pode ser enviado")

    # contas a pagar
    x.esperar_outbox()
    tit = [t for t in x.titulos(tipo="pagar") if t["origem_id"] == pid_zero]
    ok(len(tit) == 2, "um título a pagar por recebimento (2 recebimentos → 2 títulos)", f"{len(tit)} títulos")
    ok(sum(D(t["valor"]) for t in tit) == D(8500), "soma dos títulos = valor recebido (R$ 8.500)", str([t["valor"] for t in tit]))
    if tit:
        venc = date.fromisoformat(tit[0]["vencimento"])
        ok(venc == date.today() + timedelta(days=28), "vencimento = hoje + prazo do fornecedor (28 d)", str(venc))

    # lote
    ri = x.id("MP-RESINA")
    r = c.post("/api/suprimentos/pedidos", {"fornecedor_id": f.fornecedores["QUI"], "itens": [{"item_id": ri, "quantidade": 500, "preco_unitario": 6}]})
    pl = r.json["id"]
    c.obrigar(c.post(f"/api/suprimentos/pedidos/{pl}/enviar"))
    r = c.post(f"/api/suprimentos/pedidos/{pl}/receber", {"linhas": [{"linha": 1, "quantidade": 100}]})
    ok(r.status in (400, 409, 422), "item controlado por lote exige lote no recebimento", f"veio {r.status}", severidade="atencao")
    r = c.post(f"/api/suprimentos/pedidos/{pl}/receber", {"linhas": [{"linha": 1, "quantidade": 500, "lote_codigo": "RES-A1",
                                                                      "validade": (date.today() + timedelta(days=180)).isoformat()}]})
    ok(r.status == 201, "recebe item com lote e validade", str(r))
    lotes = c.get(f"/api/estoque/lotes?item_id={ri}").json
    ok(any(l["codigo"] == "RES-A1" for l in lotes) if isinstance(lotes, list) else False, "lote RES-A1 criado", str(lotes)[:200])


def estoque(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("ESTOQUE — saldo, reserva, inventário, transferência, custo médio")
    cod = "MP-GRANULADO"
    i = x.id(cod)

    r = x.ajustar(cod, 200, 7)
    ok(r.status == 201, "ajuste positivo cria saldo", str(r))
    r = c.post("/api/estoque/movimentos", {"item_id": i, "tipo": "saida_producao", "quantidade": 500})
    ok(r.status in (400, 409, 422), "saída maior que o saldo é bloqueada", f"veio {r.status}: {r.text[:120]}")
    ok(x.fisico(cod) == 200, "saldo intacto após saída recusada", str(x.fisico(cod)))
    r = c.post("/api/estoque/movimentos", {"item_id": i, "tipo": "saida_producao", "quantidade": -5})
    ok(r.status in (400, 409, 422), "saída com quantidade negativa rejeitada", f"veio {r.status}")
    r = c.post("/api/estoque/movimentos", {"item_id": i, "tipo": "entrada_compra", "quantidade": 0})
    ok(r.status in (400, 409, 422), "movimento de quantidade zero rejeitado", f"veio {r.status}")

    # reserva
    r = c.post("/api/estoque/reservas", {"item_id": i, "quantidade": 120, "doc_tipo": "teste", "doc_id": 1})
    ok(r.status in (200, 201), "reserva de 120 kg", str(r))
    rid = r.json.get("id") if isinstance(r.json, dict) else None
    p = x.pos(cod)
    ok(p["reservado"] == 120 and p["disponivel"] == 80, "reservado=120 e disponível=80", str(p))
    r = c.post("/api/estoque/reservas", {"item_id": i, "quantidade": 100, "doc_tipo": "teste", "doc_id": 2})
    ok(r.status in (400, 409, 422), "reserva acima do disponível é rejeitada", f"veio {r.status}: {r.text[:120]}")
    r = c.post("/api/estoque/movimentos", {"item_id": i, "tipo": "saida_venda", "quantidade": 150})
    ok(r.status in (400, 409, 422), "saída que invadiria a reserva é bloqueada", f"veio {r.status}", severidade="atencao")
    if rid:
        ok(c.delete(f"/api/estoque/reservas/{rid}").status in (200, 204), "cancela reserva")
        ok(x.pos(cod)["reservado"] == 0, "reservado volta a zero")

    # inventário
    dep = c.post("/api/estoque/depositos", {"codigo": "EXPED", "nome": "Expedição"})
    ok(dep.status in (200, 201), "cria depósito", str(dep))
    dep_id = dep.json["id"]
    r = c.post("/api/estoque/inventario", {"item_id": i, "deposito_id": 1, "contado": 190})
    ok(r.status in (200, 201), "inventário registra a contagem", str(r))
    ok(x.fisico(cod) == 190, "saldo ajustado para o contado (190)", str(x.fisico(cod)))
    r = c.post("/api/estoque/inventario", {"item_id": i, "deposito_id": 1, "contado": -3})
    ok(r.status in (400, 409, 422), "inventário com contagem negativa rejeitado", f"veio {r.status}")

    # transferência
    r = c.post("/api/estoque/transferencias", {"item_id": i, "quantidade": 60, "origem_id": 1, "destino_id": dep_id})
    ok(r.status in (200, 201), "transfere 60 kg PRINCIPAL → EXPED", str(r))
    ok(x.fisico(cod) == 190, "transferência não altera o total")
    r = c.post("/api/estoque/transferencias", {"item_id": i, "quantidade": 500, "origem_id": 1, "destino_id": dep_id})
    ok(r.status in (400, 409, 422), "transferência maior que o saldo do depósito rejeitada", f"veio {r.status}")
    r = c.post("/api/estoque/transferencias", {"item_id": i, "quantidade": 10, "origem_id": 1, "destino_id": 1})
    ok(r.status in (400, 409, 422), "transferência para o mesmo depósito rejeitada", f"veio {r.status}", severidade="atencao")
    locais = c.get(f"/api/estoque/itens/{i}").json["locais"]
    ok({(l["deposito_id"]): D(l["saldo"]) for l in locais} == {1: D(130), dep_id: D(60)}, "saldo por depósito 130/60", str(locais))

    # custo médio ponderado
    x.ajustar("MP-ADESIVO", 100, 10)
    x.ajustar("MP-ADESIVO", 100, 20)
    mov = c.get(f"/api/estoque/movimentos?item_id={x.id('MP-ADESIVO')}").json
    ok(len(mov) == 2, "dois movimentos no ledger", str(len(mov)))

    # invariante: saldo = soma do ledger, para todos os itens
    bad = c.get("/api/estoque/posicao?limit=1000").json
    soma_ledger = {r[0]: D(r[1]) for r in (escalar_all("SELECT item_id, SUM(quantidade) FROM erp.movimento_estoque GROUP BY 1"))}
    divergentes = [(p["item"]["codigo"], p["fisico"], soma_ledger.get(p["item"]["id"], 0)) for p in bad if D(p["fisico"]) != soma_ledger.get(p["item"]["id"], D(0))]
    ok(not divergentes, "posição física == soma do ledger para todos os itens", str(divergentes))


def escalar_all(q, *a):
    from .base import sql
    return sql(q, *a)
