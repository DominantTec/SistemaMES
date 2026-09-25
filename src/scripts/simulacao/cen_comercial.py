"""Vendas (validações, cancelamento, reserva, lote/FEFO) e financeiro (baixas, aging, fluxo de caixa, margem)."""
from __future__ import annotations

from datetime import date, timedelta

from .base import D, escalar, sql
from .contexto import Ctx


def vendas(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("VENDAS — validações, reserva, cancelamento, FEFO")
    x.definir_saldo("AC-SUPORTE", 100)

    r = c.post("/api/comercial/pedidos", {"cliente_id": f.fornecedores["ACO"], "itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": 1}]})
    ok(r.status in (400, 409, 422), "fornecedor puro não compra (não é cliente)", str(r))
    r = c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": []})
    ok(r.status in (400, 422), "pedido sem itens rejeitado", str(r))
    r = c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": -1}]})
    ok(r.status in (400, 422), "quantidade negativa rejeitada", str(r))
    r = c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": 1, "desconto_pct": 150}]})
    ok(r.status in (400, 422), "desconto acima de 100 % rejeitado", f"veio {r.status}", severidade="atencao")
    r = c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": 1, "preco_unitario": -10}]})
    ok(r.status in (400, 422), "preço negativo rejeitado", f"veio {r.status}", severidade="atencao")
    r = c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": 5, "preco_unitario": 0}]})
    z = r.json["id"]
    ok(c.post(f"/api/comercial/pedidos/{z}/aprovar").status in (400, 409, 422), "não aprova pedido com preço zero")
    r = c.put(f"/api/comercial/pedidos/{z}", {"itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": 5, "preco_unitario": 40}]})
    ok(r.status == 200, "edita rascunho", str(r))
    ok(c.post(f"/api/comercial/pedidos/{z}/aprovar").status == 200, "aprova depois de corrigir")
    ok(c.post(f"/api/comercial/pedidos/{z}/aprovar").status == 409, "aprovar de novo é rejeitado")
    ok(c.put(f"/api/comercial/pedidos/{z}", {"observacoes": "x"}).status == 409, "pedido aprovado não edita")
    ok(x.pos("AC-SUPORTE")["reservado"] == 5, "aprovação reserva 5 do estoque", str(x.pos("AC-SUPORTE")))
    ok(c.post(f"/api/comercial/pedidos/{z}/cancelar").status == 200, "cancela pedido aprovado")
    ok(x.pos("AC-SUPORTE")["reservado"] == 0, "cancelamento libera a reserva", str(x.pos("AC-SUPORTE")))
    ok(x.expedir(z, [(1, 1)]).status == 409, "pedido cancelado não expede")
    ok(c.post(f"/api/comercial/pedidos/{z}/aprovar").status == 409, "pedido cancelado não reaprova")

    # rascunho não expede
    r = c.obrigar(c.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": [{"item_id": x.id("AC-SUPORTE"), "quantidade": 5}]}))
    ok(x.expedir(r.json["id"], [(1, 1)]).status == 409, "rascunho não expede")

    # roubo de reserva: A reserva tudo; B (aprovado depois, sem estoque) tenta expedir
    a = x.pedido("ALFA", [("AC-SUPORTE", 100)])
    ok(x.pos("AC-SUPORTE")["disponivel"] == 0, "pedido A reservou todo o estoque")
    b = x.pedido("BETA", [("AC-SUPORTE", 40)])
    r = x.expedir(b["id"], [(1, 40)])
    ok(r.status in (400, 409, 422), "pedido B não expede estoque reservado para o A", f"veio {r.status}: o estoque reservado do A foi consumido pelo B", severidade="bug")
    # estoque insuficiente de verdade
    x.esperar_outbox()
    r = x.expedir(a["id"], [(1, 100)])
    ok(r.status == 200, "pedido A expede o que reservou", str(r))
    r = x.expedir(b["id"], [(1, 40)])
    ok(r.status in (400, 409, 422), "sem estoque físico não expede", f"veio {r.status}")
    ok(x.fisico("AC-SUPORTE") >= 0, "estoque nunca fica negativo por expedição", str(x.fisico("AC-SUPORTE")))

    # várias linhas + expedição por linha
    x.ajustar("AC-PAINEL", 50, 100)
    x.ajustar("AC-TAMPA", 300, 5)
    m = x.pedido("GAMA", [("AC-PAINEL", 20), ("AC-TAMPA", 200)], desconto=None) if False else x.pedido("GAMA", [("AC-PAINEL", 20), ("AC-TAMPA", 200)])
    r = x.expedir(m["id"], [(1, 20)])
    ok(r.status == 200 and r.json["status"] == "parcial", "expede só a linha 1 → parcial", str(r)[:200])
    r = x.expedir(m["id"], [(2, 200)])
    ok(r.status == 200 and r.json["status"] == "atendido", "expede a linha 2 → atendido", str(r)[:200])
    ok(c.get(f"/api/comercial/pedidos/{m['id']}").json["total"] == 20 * 210 + 200 * 6.5, "total = 20×210 + 200×6,5", str(c.get(f"/api/comercial/pedidos/{m['id']}").json["total"]))

    # FEFO e lote bloqueado
    ok_ = x.id("AC-PERFIL6")
    for lote, dias, q in (("L-LONGO", 300, 50), ("L-CURTO", 30, 50), ("L-MEDIO", 120, 50)):
        r = c.post("/api/estoque/movimentos", {"item_id": ok_, "tipo": "entrada_producao", "quantidade": q, "lote_codigo": lote,
                                              "validade": (date.today() + timedelta(days=dias)).isoformat(), "custo_unitario": 40})
        ok(r.status == 201, f"entra lote {lote}", str(r)[:120])
    p = x.pedido("ALFA", [("AC-PERFIL6", 60)])
    x.expedir(p["id"], [(1, 60)])
    saldo = {l["codigo"]: D(l["saldo"]) if "saldo" in l else None for l in c.get(f"/api/estoque/lotes?item_id={ok_}").json}
    x.rel.nota("saldos por lote após expedir 60 (FEFO esperado: L-CURTO 0, L-MEDIO 40, L-LONGO 50)", str(saldo), "info")
    ok(saldo.get("L-CURTO") == 0 and saldo.get("L-MEDIO") == 40, "FEFO consome o lote que vence primeiro", str(saldo))


def financeiro(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("FINANCEIRO — títulos, baixas, aging, fluxo de caixa")
    x.esperar_outbox()
    hoje = date.today()
    tit = lambda **kw: c.post("/api/financeiro/titulos", {"descricao": "manual", "pessoa_id": f.clientes["ALFA"], **kw})   # noqa: E731
    ok(tit(tipo="receber", valor=0, vencimento=hoje.isoformat()).status in (400, 422), "título de valor zero rejeitado")
    ok(tit(tipo="receber", valor=-50, vencimento=hoje.isoformat()).status in (400, 422), "título de valor negativo rejeitado")
    ok(tit(tipo="xpto", valor=50, vencimento=hoje.isoformat()).status in (400, 422), "tipo inválido rejeitado")
    ok(tit(tipo="receber", valor=50, vencimento="31/12/2026").status in (400, 422), "data em formato inválido rejeitada")

    a = tit(tipo="receber", valor=1000, vencimento=(hoje + timedelta(days=10)).isoformat()).json
    ok(D(a["saldo"]) == 1000 and a["status"] == "aberto", "título nasce aberto com saldo cheio", str(a))
    r = c.post(f"/api/financeiro/titulos/{a['id']}/baixar", {"valor": 300, "forma": "pix"})
    ok(r.status == 200 and D(r.json["saldo"]) == 700 and r.json["status"] in ("parcial", "aberto"), "baixa parcial de 300 → saldo 700", str(r))
    r = c.post(f"/api/financeiro/titulos/{a['id']}/baixar", {"valor": 900})
    ok(r.status in (400, 409, 422), "baixa maior que o saldo rejeitada", str(r))
    r = c.post(f"/api/financeiro/titulos/{a['id']}/baixar", {"valor": -10})
    ok(r.status in (400, 422), "baixa negativa rejeitada", str(r))
    ok(c.post(f"/api/financeiro/titulos/{a['id']}/cancelar").status in (400, 409), "título com baixa parcial não cancela", severidade="atencao")
    r = c.post(f"/api/financeiro/titulos/{a['id']}/baixar", {})
    ok(r.status == 200 and D(r.json["saldo"]) == 0 and r.json["status"] == "pago", "baixa sem valor liquida o saldo", str(r))
    ok(c.post(f"/api/financeiro/titulos/{a['id']}/baixar", {"valor": 1}).status == 409, "título baixado não baixa de novo")
    ok(c.post(f"/api/financeiro/titulos/{a['id']}/cancelar").status == 409, "título baixado não cancela")

    b = tit(tipo="pagar", valor=500, vencimento=(hoje - timedelta(days=45)).isoformat(), pessoa_id=f.fornecedores["ACO"]).json
    cc = tit(tipo="receber", valor=200, vencimento=(hoje - timedelta(days=5)).isoformat()).json
    ok(c.post(f"/api/financeiro/titulos/{cc['id']}/cancelar").status == 200, "cancela título em aberto")
    ok(c.post(f"/api/financeiro/titulos/{cc['id']}/baixar", {"valor": 10}).status == 409, "título cancelado não baixa")

    res = c.get("/api/financeiro/resumo").json
    ok(D(res["pagar"]["aging"]["31_60"]) >= 500, "aging: pagar vencido há 45 dias cai na faixa 31-60", str(res["pagar"]["aging"]))
    v = c.get("/api/financeiro/titulos?vencidos=true&limit=100").json
    ok(any(t["id"] == b["id"] for t in v), "filtro vencidos lista o título atrasado")
    fx = c.get("/api/financeiro/fluxo-caixa?dias=60&passo=7&saldo_inicial=10000")
    ok(fx.status == 200, "fluxo de caixa projeta", str(fx)[:200])
    fx0 = c.get("/api/financeiro/fluxo-caixa?dias=0")
    ok(fx0.status in (200, 400, 422), "fluxo de caixa com 0 dias não quebra", f"veio {fx0.status}")
    # consistência: em aberto = soma dos saldos
    abertos = sum(D(t["saldo"]) for t in x.titulos(tipo="receber") if t["status"] in ("aberto", "parcial"))
    ok(D(res["receber"]["em_aberto"]) == abertos, "resumo em_aberto == soma dos saldos abertos", f"{res['receber']['em_aberto']} vs {abertos}")
