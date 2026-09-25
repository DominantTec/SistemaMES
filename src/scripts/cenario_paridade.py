"""Cenário de escrita + leitura idêntico para dois backends, gravando cada resposta em JSON.

    python scripts/cenario_paridade.py --base http://localhost:8310 --user gestor --senha '...' --out legado.json
    python scripts/cenario_paridade.py --base http://localhost:8311 ... --out pg.json
    python scripts/comparar_respostas.py legado.json pg.json

Exercita turnos, peças/rota, OPs (fila → em produção → finalizada), distribuição, alertas, manutenção e as
telas de leitura (overview, linha, máquina, histórico). O objetivo é PROVAR que o comportamento é o mesmo.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_api import rodar as smoke  # noqa: E402

DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def cenario(base: str, user: str, senha: str) -> dict:
    c = httpx.Client(base_url=base, timeout=120)
    tok = c.post("/api/auth/login", json={"tx_name": user, "senha": senha}).json()["token"]
    c.headers["Authorization"] = f"Bearer {tok}"
    reg: dict[str, dict] = {}

    def passo(nome: str, metodo: str, url: str, **kw):
        t0 = time.perf_counter()
        r = c.request(metodo, url, **kw)
        try:
            corpo = r.json()
        except Exception:  # noqa: BLE001
            corpo = r.text[:300]
        reg[nome] = {"metodo": metodo, "url": url, "status": r.status_code, "ms": round((time.perf_counter() - t0) * 1000), "corpo": corpo}
        return corpo

    hoje = datetime.now()
    dow = hoje.weekday()

    # 1. calendário de turnos: hoje 00:00–23:59 (sempre "em andamento") na linha 1; amanhã manhã/tarde na linha 2
    turno_hoje = {"dia": DIAS[dow], "nome": "TURNO DIA", "inicio": "00:00", "fim": "23:59", "ativo": True, "linha_ids": [1]}
    passo("turnos_l1", "PUT", "/api/config/lines/1/turnos", json=[turno_hoje])
    passo("turnos_l2", "PUT", "/api/config/lines/2/turnos", json=[
        {"dia": DIAS[dow], "nome": "MANHA", "inicio": "06:00", "fim": "14:00", "ativo": True, "linha_ids": [2]},
        {"dia": DIAS[(dow + 1) % 7], "nome": "TARDE", "inicio": "14:00", "fim": "22:00", "ativo": True, "linha_ids": [2]},
    ])
    passo("turnos_l1_get", "GET", "/api/config/lines/1/turnos")
    passo("turnos_l1_proximos", "GET", "/api/config/lines/1/turnos/proximos")
    passo("turno_atual", "GET", "/api/config/turno/atual")
    proximos = reg["turnos_l1_proximos"]["corpo"]
    if isinstance(proximos, list) and proximos:
        oc = proximos[0].get("id_ocorrencia") or proximos[0].get("id")
        if oc:
            passo("turno_iniciar", "POST", f"/api/config/turnos/{oc}/iniciar")
    passo("turnos_l1_hist", "GET", "/api/config/lines/1/turnos/historico")

    # 2. peças e roteiro
    passo("peca_criar", "POST", "/api/config/lines/1/pecas", json={"nome": "PECA-GAMA"})
    pecas = passo("pecas_l1", "GET", "/api/config/lines/1/pecas")
    passo("peca_meta", "PUT", "/api/config/pecas/1/meta", json={"meta": 120}) if False else None
    passo("rota_get", "GET", "/api/config/pecas/1/rota")
    passo("rota_put", "PUT", "/api/config/pecas/1/rota", json={"steps": [{"id_ihm": 1, "producao_teorica": 90}, {"id_ihm": 2, "producao_teorica": 70}]})
    passo("rota_get2", "GET", "/api/config/pecas/1/rota")

    # 3. máquina
    passo("maq_cfg_put", "PUT", "/api/config/machines/1", json={"meta": 400, "peca": "PECA-ALFA", "producao_teorica": 95})
    passo("maq_meta_manual", "PUT", "/api/config/machines/2/meta-manual", json={"meta": 250}) if False else None
    passo("maq_get", "GET", "/api/config/machines/1")
    passo("tipo_criar", "POST", "/api/config/tipos-maquina", json={"nome": "Serra CNC", "descricao": "teste"})
    passo("tipos", "GET", "/api/config/tipos-maquina")
    passo("maq_tipo", "PUT", "/api/config/machines/1/tipo", json={"tipo": "Serra CNC"})
    passo("preview", "GET", "/api/ordens/preview-metas", params={"linha_id": 1, "quantidade": 500, "peca_id": 1})

    # 4. OPs
    passo("op_num", "GET", "/api/ordens/proximo-numero")
    passo("op1", "POST", "/api/ordens", json={"numero_op": "OP-0001", "linha_id": 1, "peca": "PECA-ALFA", "peca_id": 1, "quantidade": 300, "prioridade": 1, "observacoes": "primeira"})
    passo("op2", "POST", "/api/ordens", json={"numero_op": "OP-0002", "linha_id": 1, "peca": "PECA-BETA", "peca_id": 2, "quantidade": 150, "prioridade": 0, "observacoes": ""})
    passo("op3", "POST", "/api/ordens", json={"numero_op": "OP-0003", "linha_id": 2, "peca": "X", "quantidade": 80, "prioridade": 2, "observacoes": "linha beta"})
    passo("ops", "GET", "/api/ordens")
    passo("op1_iniciar", "PATCH", "/api/ordens/1/status", json={"status": "em_producao"})
    time.sleep(3)  # dá tempo do recálculo de fundo (a cada 2 s) atuar
    passo("ops2", "GET", "/api/ordens")
    passo("op1_fluxo", "GET", "/api/ordens/1/fluxo")
    passo("op3_iniciar", "PATCH", "/api/ordens/3/status", json={"status": "em_producao"})
    passo("op2_cancelar", "PATCH", "/api/ordens/2/status", json={"status": "cancelado"})
    passo("op_invalida", "PATCH", "/api/ordens/2/status", json={"status": "xpto"})
    passo("op1_dist", "PUT", "/api/ordens/1/distribuicao", json=[])
    passo("op2_del", "DELETE", "/api/ordens/2")
    passo("ops3", "GET", "/api/ordens")
    passo("op1_finalizar", "PATCH", "/api/ordens/1/status", json={"status": "finalizado"})
    passo("ops4", "GET", "/api/ordens")

    # 5. alertas
    passo("alerta_cfg", "POST", "/api/alertas/config", json={"tipo": "op_atrasada", "nome": "OP atrasada teste", "limiar": 5, "severidade": "critico", "ativo": True})
    passo("alerta_cfg_l", "GET", "/api/alertas/config")
    passo("alertas", "GET", "/api/alertas")
    passo("alertas_stats", "GET", "/api/alertas/stats")

    # 6. manutenção
    os_id = passo("os_criar", "POST", "/api/manutencao", json={"id_ihm": 2, "nome_ihm": "M2 Forno", "id_linha": 1, "nome_linha": "LINHA ALFA", "motivo_abertura": "vibração", "manutentor": "Zé"})
    passo("os_lista", "GET", "/api/manutencao")
    passo("os_iniciar", "PATCH", "/api/manutencao/1/iniciar", json={"manutentor": "Zé"})
    passo("os_concluir", "PATCH", "/api/manutencao/1/concluir", json={"problema": "rolamento", "solucao": "troca", "manutentor": "Zé"})
    passo("os_lista2", "GET", "/api/manutencao")
    passo("os_stats", "GET", "/api/manutencao/stats")

    # 7. histórico (datas fixas relativas ao mesmo dia)
    ini, fim = (hoje - timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%S"), hoje.strftime("%Y-%m-%dT%H:%M:%S")
    passo("hist", "GET", "/api/historico", params={"data_inicio": ini, "data_fim": fim})
    passo("hist_l1", "GET", "/api/historico/linha/1", params={"data_inicio": ini, "data_fim": fim})
    passo("hist_m1", "GET", "/api/historico/maquina/1", params={"data_inicio": ini, "data_fim": fim})
    passo("hist_ops", "GET", "/api/historico/ordens", params={"data_inicio": ini, "data_fim": fim})

    return {"passos": reg, "smoke": smoke(base, user, senha, {})}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--senha", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = cenario(a.base, a.user, a.senha)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    ruins = {k: v["status"] for k, v in res["passos"].items() if isinstance(v["status"], int) and v["status"] >= 500}
    print(f"{len(res['passos'])} passos, {len(res['smoke'])} GETs; 5xx: {ruins or 'nenhum'}")
