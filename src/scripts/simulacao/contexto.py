"""Contexto compartilhado pelos cenários: cliente, relatório, fábrica e atalhos de negócio."""
from __future__ import annotations

import time
from datetime import date, timedelta
from decimal import Decimal

from .base import Cliente, D, Relatorio, escalar, sql
from .fabrica import Fabrica


class Ctx:
    def __init__(self, c: Cliente, rel: Relatorio, f: Fabrica):
        self.c, self.rel, self.f = c, rel, f
        self.ok = rel.ok

    # ── infraestrutura ─────────────────────────────────────────────────────────
    def esperar_outbox(self, timeout: float = 20) -> bool:
        """Os eventos de domínio são despachados por um loop de 1 s: espera a fila esvaziar."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if escalar("SELECT count(*) FROM core.outbox_evento WHERE processado_em IS NULL AND tentativas < 10") == 0:
                return True
            time.sleep(0.4)
        return False

    def sync_mes(self):
        return self.c.post("/api/pcp/mes/sincronizar")

    def id(self, cod: str) -> int:
        return self.f.itens[cod]

    # ── estoque ────────────────────────────────────────────────────────────────
    def pos(self, cod: str) -> dict:
        r = self.c.get(f"/api/estoque/itens/{self.id(cod)}")
        return {k: D(r.json[k]) for k in ("fisico", "reservado", "disponivel")}

    def fisico(self, cod: str) -> Decimal:
        return self.pos(cod)["fisico"]

    def definir_saldo(self, cod: str, qtd) -> None:
        """Deixa o estoque FÍSICO do item exatamente em `qtd` (inventário no depósito 1, descontando o que há nos outros)."""
        locais = self.c.get(f"/api/estoque/itens/{self.id(cod)}").json["locais"]
        outros = sum(D(l["saldo"]) for l in locais if l["deposito_id"] != 1)
        self.c.obrigar(self.c.post("/api/estoque/inventario", {"item_id": self.id(cod), "deposito_id": 1, "contado": float(D(qtd) - outros)}))

    def ajustar(self, cod: str, qtd, custo=None, **kw):
        corpo = {"item_id": self.id(cod), "tipo": "ajuste", "quantidade": float(qtd), **kw}
        if custo is not None:
            corpo["custo_unitario"] = float(custo)
        return self.c.post("/api/estoque/movimentos", corpo)

    # ── compras ────────────────────────────────────────────────────────────────
    def comprar(self, cod: str, qtd, preco=None, forn: str = "ACO", receber: bool = True, **kw) -> dict:
        itens = [{"item_id": self.id(cod), "quantidade": float(qtd)}]
        if preco is not None:
            itens[0]["preco_unitario"] = float(preco)
        r = self.c.obrigar(self.c.post("/api/suprimentos/pedidos", {"fornecedor_id": self.f.fornecedores[forn], "itens": itens, **kw}))
        pid = r.json["id"]
        self.c.obrigar(self.c.post(f"/api/suprimentos/pedidos/{pid}/enviar"))
        if receber:
            corpo = {"linhas": [{"linha": 1, "quantidade": float(qtd)}]}
            if self.itens_lote(cod):
                corpo["linhas"][0].update({"lote_codigo": f"L-{cod}-{pid}", "validade": (date.today() + timedelta(days=365)).isoformat()})
            self.c.obrigar(self.c.post(f"/api/suprimentos/pedidos/{pid}/receber", corpo))
        return r.json

    def itens_lote(self, cod: str) -> bool:
        return bool(escalar("SELECT controla_lote FROM erp.item WHERE id = %s", self.id(cod)))

    # ── produção ───────────────────────────────────────────────────────────────
    def op(self, cod: str, qtd, **kw) -> dict:
        return self.c.obrigar(self.c.post("/api/pcp/ordens", {"item_id": self.id(cod), "quantidade": float(qtd), **kw})).json

    def liberar(self, op_id: int):
        return self.c.post(f"/api/pcp/ordens/{op_id}/liberar")

    def apontar(self, op_id: int, seq: int, boa=0, ref=0, unidade: str = "item", **kw):
        """`unidade='item'` (padrão do simulador) lança na unidade do item; 'maquina' lança na unidade de saída do centro."""
        return self.c.post(f"/api/pcp/ordens/{op_id}/apontar", {"sequencia": seq, "quantidade_boa": float(boa), "quantidade_refugo": float(ref),
                                                               "unidade": unidade, **kw})

    def get_op(self, op_id: int) -> dict:
        return self.c.get(f"/api/pcp/ordens/{op_id}").json

    def produzir_tudo(self, op_id: int, refugo_por_op=0):
        """Aponta todas as operações, na ordem, até a OP encerrar sozinha."""
        o = self.get_op(op_id)
        for op in o["operacoes"]:
            r = self.apontar(op_id, op["sequencia"], D(o["quantidade"]) - D(op["quantidade_boa"]), refugo_por_op)
            if r.status >= 300:
                return r
        return self.c.get(f"/api/pcp/ordens/{op_id}")

    # ── comercial ──────────────────────────────────────────────────────────────
    def pedido(self, cliente: str, itens: list[tuple[str, float]], aprovar: bool = True, **kw) -> dict:
        corpo_itens = [{"item_id": self.id(cod), "quantidade": q} for cod, q in itens]
        r = self.c.obrigar(self.c.post("/api/comercial/pedidos", {"cliente_id": self.f.clientes[cliente], "itens": corpo_itens,
                                                                   "entrega_prometida": (date.today() + timedelta(days=10)).isoformat(), **kw}))
        if aprovar:
            r = self.c.obrigar(self.c.post(f"/api/comercial/pedidos/{r.json['id']}/aprovar"))
        return r.json

    def expedir(self, pedido_id: int, linhas: list[tuple[int, float]]):
        return self.c.post(f"/api/comercial/pedidos/{pedido_id}/expedir", {"linhas": [{"linha": l, "quantidade": q} for l, q in linhas]})

    # ── financeiro ─────────────────────────────────────────────────────────────
    def titulos(self, **params) -> list[dict]:
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        return self.c.get(f"/api/financeiro/titulos?limit=1000&{qs}").json

    # ── MES (simula o coletor) ─────────────────────────────────────────────────
    def contador(self, op_id: int, produzido: int | None = None, refugo: int | None = None) -> None:
        """Escreve os contadores brutos da sombra da OP — exatamente o que o coletor faz ao ler o CLP."""
        legado = self.get_op(op_id)["id_ordem_legado"]
        assert legado, "OP sem sombra no chão de fábrica (nenhum centro com IHM no roteiro?)"
        if produzido is not None:
            sql("UPDATE tb_ordem_producao SET nu_produzido = %s WHERE id_ordem = %s", produzido, legado)
        if refugo is not None:
            sql("UPDATE tb_ordem_producao SET nu_refugo = %s WHERE id_ordem = %s", refugo, legado)
