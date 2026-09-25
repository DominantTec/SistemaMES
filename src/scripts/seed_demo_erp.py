"""Dados de demonstração do ERP/PCP (fábrica de painéis compostos de alumínio — ACM) pela API HTTP.

Usa só a API pública (mesmos caminhos da tela), então também valida o servidor de ponta a ponta. Idempotente por código de item.

    python scripts/seed_demo_erp.py --base http://localhost:8021 --user Bruno --senha '...' [--ihm-extrusora 1]
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta

import httpx


def main(base: str, user: str, senha: str, ihm: int | None) -> None:
    c = httpx.Client(base_url=base, timeout=60)
    tok = c.post("/api/auth/login", json={"tx_name": user, "senha": senha}).json()["token"]
    c.headers["Authorization"] = f"Bearer {tok}"

    def post(url, corpo, ok=(200, 201)):
        r = c.post(url, json=corpo)
        if r.status_code not in ok:
            raise SystemExit(f"POST {url} -> {r.status_code}: {r.text[:300]}")
        return r.json()

    existentes = {i["codigo"]: i for i in c.get("/api/cadastros/itens", params={"limit": 500}).json()}
    if "AC-ACM3" in existentes:
        print("Demo já carregada (item AC-ACM3 existe). Nada a fazer.")
        return

    def item(cod, desc, tipo, un, **kw):
        return post("/api/cadastros/itens", {"codigo": cod, "descricao": desc, "tipo": tipo, "unidade": un, **kw})

    al = item("MP-AL05", "Bobina de alumínio 0,5 mm", "materia_prima", "KG", custo_padrao=32, lead_time_dias=15, estoque_minimo=2000, estoque_seguranca=1000, lote_minimo=5000, lote_multiplo=500)
    pe = item("MP-PEBD", "Resina de polietileno (núcleo)", "materia_prima", "KG", custo_padrao=8.5, lead_time_dias=10, estoque_minimo=3000, estoque_seguranca=1500, lote_minimo=6000, lote_multiplo=1000)
    ad = item("MP-ADES", "Filme adesivo de laminação", "materia_prima", "M2", custo_padrao=4.2, lead_time_dias=7, estoque_minimo=1500, lote_minimo=2000)
    pl = item("MP-PELIC", "Película protetora", "materia_prima", "M2", custo_padrao=1.1, lead_time_dias=5, estoque_minimo=1500, lote_minimo=3000)
    nu = item("SA-NUCLEO", "Núcleo de polietileno extrudado", "semiacabado", "M2", lead_time_dias=2)
    a3 = item("AC-ACM3", "Painel ACM 3 mm (1,22 x 2,44)", "acabado", "M2", preco_venda=145, lead_time_dias=2)
    a4 = item("AC-ACM4", "Painel ACM 4 mm (1,22 x 2,44)", "acabado", "M2", preco_venda=178, lead_time_dias=2)

    def bom(it, linhas):
        b = post(f"/api/cadastros/itens/{it['id']}/bom", {"quantidade_base": 1, "linhas": [{"componente_id": i["id"], "quantidade": q, "perda_pct": p} for i, q, p in linhas]})
        post(f"/api/cadastros/bom/{b['id']}/publicar", None)
    bom(nu, [(pe, 3.0, 2)])                                                     # 3 kg de resina por m² (2% de perda)
    bom(a3, [(al, 2.7, 3), (nu, 1.0, 0), (ad, 2.0, 1), (pl, 1.0, 0)])          # 2 faces de 0,5 mm ≈ 2,7 kg/m²
    bom(a4, [(al, 2.7, 3), (nu, 1.33, 0), (ad, 2.0, 1), (pl, 1.0, 0)])

    ext = post("/api/cadastros/centros", {"codigo": "EXT-01", "nome": "Extrusora Bausano", "tipo": "maquina", "id_ihm": ihm, "capacidade_horas_dia": 20, "eficiencia_pct": 85, "custo_hora": 420})
    lam = post("/api/cadastros/centros", {"codigo": "LAM-01", "nome": "Laminadora contínua", "capacidade_horas_dia": 16, "eficiencia_pct": 88, "custo_hora": 310})
    cor = post("/api/cadastros/centros", {"codigo": "COR-01", "nome": "Corte e embalagem", "capacidade_horas_dia": 16, "eficiencia_pct": 90, "custo_hora": 120})

    def rot(it, ops):
        r = post(f"/api/cadastros/itens/{it['id']}/roteiro", {"operacoes": [{"sequencia": s, "centro_trabalho_id": ct["id"], "descricao": d, "setup_min": su, "ciclo_seg": cy} for s, ct, d, su, cy in ops]})
        post(f"/api/cadastros/roteiro/{r['id']}/publicar", None)
    rot(nu, [(10, ext, "Extrusão do núcleo", 45, 12)])
    rot(a3, [(10, lam, "Laminação das faces", 30, 20), (20, cor, "Corte, inspeção e embalagem", 10, 8)])
    rot(a4, [(10, lam, "Laminação das faces", 30, 24), (20, cor, "Corte, inspeção e embalagem", 10, 8)])

    clientes = [post("/api/cadastros/pessoas", {"razao_social": n, "eh_cliente": True, "cidade": cid, "uf": uf, "condicao_pagamento_dias": d})
                for n, cid, uf, d in (("Fachadas Norte Ltda", "Manaus", "AM", 30), ("Construtora Alfa S.A.", "São Paulo", "SP", 45), ("Vidraçaria Sul Comércio", "Curitiba", "PR", 28))]
    forn = [post("/api/cadastros/pessoas", {"razao_social": n, "eh_fornecedor": True, "cidade": cid, "uf": uf, "prazo_entrega_dias": d})
            for n, cid, uf, d in (("Alumínio Brasil Indústria", "Pindamonhangaba", "SP", 15), ("Polímeros do Sudeste", "Cubatão", "SP", 10), ("Adesivos e Películas Ltda", "Joinville", "SC", 7))]

    for it, q in ((al, 3000), (pe, 5200), (ad, 4000), (pl, 4500)):             # estoque inicial
        post("/api/estoque/movimentos", {"item_id": it["id"], "tipo": "entrada_compra", "quantidade": q, "observacao": "Saldo inicial (demo)"})

    hoje = date.today()
    for cli, it, q, dias in ((clientes[0], a3, 1200, 12), (clientes[1], a3, 800, 22), (clientes[1], a4, 2000, 30), (clientes[2], a4, 600, 40)):
        pv = post("/api/comercial/pedidos", {"cliente_id": cli["id"], "entrega_prometida": (hoje + timedelta(days=dias)).isoformat(), "itens": [{"item_id": it["id"], "quantidade": q}]})
        post(f"/api/comercial/pedidos/{pv['id']}/aprovar", None)
    mrp = post("/api/pcp/mrp/executar", {"horizonte_dias": 90})
    print(f"Demo carregada: {len(mrp['sugestoes'])} sugestões do MRP ({mrp['resumo']['producao']} produzir, {mrp['resumo']['compra']} comprar, {mrp['resumo']['atrasadas']} atrasadas).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--senha", required=True)
    ap.add_argument("--ihm-extrusora", type=int, default=None, help="id_ihm da Extrusora Bausano no MES (liga o centro à máquina física/virtual)")
    a = ap.parse_args()
    main(a.base, a.user, a.senha, a.ihm_extrusora)
