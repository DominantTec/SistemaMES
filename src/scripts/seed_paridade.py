"""Semente determinística para o teste de paridade SQL Server × PostgreSQL.

Roda sob QUALQUER backend (`DB_BACKEND=mssql|postgres`) usando as mesmas funções de acesso da API, então
os dois bancos ficam com os mesmos dados. Cria 2 linhas, 4 máquinas (tipos diferentes), registradores,
de-paras, peças/roteiro e 6 h de telemetria com paradas e contadores.

    python scripts/seed_paridade.py --ancora 2026-09-24T18:00:00
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from api.services import db  # noqa: E402

LINHAS = ["LINHA ALFA", "LINHA BETA"]
# (nome, tipo, linha_idx, porta)
MAQUINAS = [
    ("M1 Prensa", None, 0, 5021),
    ("M2 Forno", "Forno Mufla", 0, 5022),
    ("M3 Extrusora", "Extrusora", 1, 5023),
    ("M4 Ensaio", "Ensaio", 1, 5024),
]
REGS = ["status_maquina", "motivo_parada", "total_produzido", "reprovado", "meta", "operador", "peca"]


def semear_relacional() -> dict[int, dict[str, int]]:
    for nome in LINHAS:
        db.run_query_update("INSERT INTO dbo.tb_linha_producao (tx_name) VALUES (:n)", {"n": nome})
    linhas = db.run_query("SELECT id_linha_producao AS id FROM dbo.tb_linha_producao ORDER BY id_linha_producao")["id"].tolist()

    regs: dict[int, dict[str, int]] = {}
    for nome, tipo, li, porta in MAQUINAS:
        id_ihm = db.run_query_insert("""
            INSERT INTO dbo.tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name, tx_tipo_maquina)
            OUTPUT INSERTED.id_ihm VALUES (:ip, :p, :l, :n, :t)
        """, {"ip": "127.0.0.1", "p": str(porta), "l": linhas[li], "n": nome, "t": tipo})
        regs[int(id_ihm)] = {}
        for i, r in enumerate(REGS):
            rid = db.run_query_insert("""
                INSERT INTO dbo.tb_registrador (nu_endereco, tx_descricao, id_ihm, nu_qtd_words, nu_divisor)
                OUTPUT INSERTED.id_registrador VALUES (:a, :d, :ihm, 1, 1)
            """, {"a": i, "d": r, "ihm": id_ihm})
            regs[int(id_ihm)][r] = int(rid)
        for cod, nm in [(1, "Carlos Silva"), (2, "Ana Souza")]:
            db.run_query_update("INSERT INTO dbo.tb_depara_operador (nu_cod_operador, tx_operador, id_ihm) VALUES (:c,:n,:i)",
                                {"c": cod, "n": nm, "i": id_ihm})
        for cod, nm in [(1, "Falta de material"), (2, "Quebra de ferramenta"), (3, "Setup")]:
            db.run_query_update("INSERT INTO dbo.tb_depara_motivo_parada (nu_cod_motivo_parada, tx_motivo_parada, id_ihm) VALUES (:c,:n,:i)",
                                {"c": cod, "n": nm, "i": id_ihm})
        for cod, nm in [(1, "Peça A"), (2, "Peça B")]:
            db.run_query_update("INSERT INTO dbo.tb_depara_peca (nu_cod_peca, tx_peca, id_ihm) VALUES (:c,:n,:i)",
                                {"c": cod, "n": nm, "i": id_ihm})
        db.run_query_update("""
            MERGE dbo.tb_config_producao_teorica AS tgt
            USING (SELECT :id AS id_ihm, :v AS nu_producao_teorica) AS src ON tgt.id_ihm = src.id_ihm
            WHEN MATCHED THEN UPDATE SET nu_producao_teorica = src.nu_producao_teorica
            WHEN NOT MATCHED THEN INSERT (id_ihm, nu_producao_teorica) VALUES (src.id_ihm, src.nu_producao_teorica);
        """, {"id": id_ihm, "v": 60 + 20 * int(id_ihm)})

    # peças + roteiro na linha ALFA (M1 → M2)
    ihms = list(regs)
    for nome in ("PECA-ALFA", "PECA-BETA"):
        pid = db.run_query_insert(
            "INSERT INTO dbo.tb_peca (tx_name, tempo_producao, id_linha_producao, nu_meta) OUTPUT INSERTED.id_peca VALUES (:n, 30, :l, 100)",
            {"n": nome, "l": linhas[0]})
        for ordem, ihm in enumerate(ihms[:2], start=1):
            db.run_query_update(
                "INSERT INTO dbo.tb_peca_rota (id_peca, id_ihm, nu_ordem, nu_producao_teorica) VALUES (:p,:i,:o,:t)",
                {"p": pid, "i": ihm, "o": ordem, "t": 80})
    return regs


def semear_telemetria(regs: dict[int, dict[str, int]], ancora: datetime, horas: int = 6) -> int:
    """Ciclo por máquina: 40 min PRODUZINDO (49) → 10 min PARADA (0, com motivo). Contadores só sobem produzindo."""
    linhas = []
    for k, (id_ihm, r) in enumerate(regs.items()):
        t = ancora - timedelta(hours=horas)
        prod = refugo = 0
        deslocamento = timedelta(minutes=7 * k)          # cada máquina fora de fase
        t += deslocamento
        linhas.append((id_ihm, r["meta"], 500, t))
        linhas.append((id_ihm, r["operador"], 1 + k % 2, t))
        linhas.append((id_ihm, r["peca"], 1 + k % 2, t))
        while t < ancora:
            linhas.append((id_ihm, r["status_maquina"], 49, t))
            linhas.append((id_ihm, r["motivo_parada"], 0, t))
            for m in range(40):
                t_m = t + timedelta(minutes=m)
                if t_m >= ancora:
                    break
                prod += 3 + (m + k) % 4
                if (m + k) % 9 == 0:
                    refugo += 1
                linhas.append((id_ihm, r["total_produzido"], prod, t_m))
                linhas.append((id_ihm, r["reprovado"], refugo, t_m))
            t += timedelta(minutes=40)
            if t >= ancora:
                break
            linhas.append((id_ihm, r["status_maquina"], 0, t))
            linhas.append((id_ihm, r["motivo_parada"], 1 + (int(t.timestamp()) // 60) % 3, t))
            t += timedelta(minutes=10)
    eng = db.get_telemetry_engine()
    db.ensure_telemetry_schema()
    with eng.begin() as c:
        c.execute(text("INSERT INTO tb_log_registrador (id_ihm, id_registrador, nu_valor_bruto, dt_created_at) "
                       "VALUES (:i, :r, :v, :t)"),
                  [{"i": i, "r": r, "v": v, "t": t} for i, r, v, t in linhas])
    return len(linhas)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ancora", required=True, help="instante 'agora' fixo da telemetria (ISO, hora local)")
    a = ap.parse_args()
    regs = semear_relacional()
    n = semear_telemetria(regs, datetime.fromisoformat(a.ancora))
    print(f"backend={db.BACKEND}: {len(regs)} máquinas, {n} leituras")
