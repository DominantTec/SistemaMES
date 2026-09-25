"""
OBSOLETO desde 2026-09-24: o SQL Server deixou de receber telemetria (o adaptador do coletor
grava só no TimescaleDB), então não há mais paridade a validar. Mantido como referência do
processo de migração.

Valida a paridade entre SQL Server e Postgres/TimescaleDB para tb_log_registrador,
numa janela de tempo. É a ferramenta que decide quando a Fase 1b (portar as leituras
de _core.py, desligar a escrita no SQL Server) fica segura de começar — ver
project_migracao_timescale na memória do projeto.

Duas camadas, para não fazer diff linha-a-linha completo na tabela mais quente do
banco toda vez:
  1. Agregado por (id_ihm, hora): COUNT(*) e SUM(nu_valor_bruto) dos dois lados.
  2. Diff linha-a-linha só nos buckets (id_ihm, hora) que divergirem no passo 1.

Chave de comparação: (id_ihm, id_registrador, dt_created_at, nu_valor_bruto) — NUNCA
id_log_registrador, que não tem significado cross-database (sequences independentes,
e o backfill nem copia esse valor — ver backfill_telemetria_timescale.py).

Uso:
    cd src
    venv\\Scripts\\activate
    python scripts/validar_paridade_telemetria.py --horas 24
    python scripts/validar_paridade_telemetria.py --desde "2026-08-10 00:00:00" --ate "2026-08-11 00:00:00"
"""

import argparse
from collections import Counter
from datetime import datetime, timedelta

from _conexoes import connect_sqlserver, connect_timescale


def _janela(args) -> tuple[datetime, datetime]:
    if args.desde or args.ate:
        if not (args.desde and args.ate):
            raise SystemExit("--desde e --ate precisam ser passados juntos.")
        return (
            datetime.strptime(args.desde, "%Y-%m-%d %H:%M:%S"),
            datetime.strptime(args.ate, "%Y-%m-%d %H:%M:%S"),
        )
    fim = datetime.now().replace(microsecond=0)
    return fim - timedelta(hours=args.horas), fim


def _agregado_sqlserver(conn, inicio, fim) -> dict:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id_ihm,
               DATEADD(HOUR, DATEDIFF(HOUR, 0, dt_created_at), 0) AS hora,
               COUNT(*) AS n,
               SUM(nu_valor_bruto) AS soma
        FROM dbo.tb_log_registrador
        WHERE dt_created_at >= ? AND dt_created_at < ?
        GROUP BY id_ihm, DATEADD(HOUR, DATEDIFF(HOUR, 0, dt_created_at), 0)
        """,
        inicio, fim,
    )
    return {(r.id_ihm, r.hora): (int(r.n), r.soma) for r in cur.fetchall()}


def _agregado_timescale(conn, inicio, fim) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id_ihm,
                   date_trunc('hour', dt_created_at) AS hora,
                   COUNT(*) AS n,
                   SUM(nu_valor_bruto) AS soma
            FROM tb_log_registrador
            WHERE dt_created_at >= %s AND dt_created_at < %s
            GROUP BY id_ihm, date_trunc('hour', dt_created_at)
            """,
            (inicio, fim),
        )
        return {(row[0], row[1]): (int(row[2]), row[3]) for row in cur.fetchall()}


def _linhas_sqlserver(conn, id_ihm, inicio, fim) -> Counter:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id_ihm, id_registrador, dt_created_at, nu_valor_bruto
        FROM dbo.tb_log_registrador
        WHERE id_ihm = ? AND dt_created_at >= ? AND dt_created_at < ?
        """,
        id_ihm, inicio, fim,
    )
    return Counter((r.id_ihm, r.id_registrador, r.dt_created_at, r.nu_valor_bruto) for r in cur.fetchall())


def _linhas_timescale(conn, id_ihm, inicio, fim) -> Counter:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id_ihm, id_registrador, dt_created_at, nu_valor_bruto
            FROM tb_log_registrador
            WHERE id_ihm = %s AND dt_created_at >= %s AND dt_created_at < %s
            """,
            (id_ihm, inicio, fim),
        )
        return Counter(tuple(row) for row in cur.fetchall())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--horas", type=int, default=24, help="janela em horas a partir de agora (default 24)")
    parser.add_argument("--desde", help='início explícito, ex. "2026-08-10 00:00:00" (usar junto com --ate)')
    parser.add_argument("--ate", help='fim explícito, ex. "2026-08-11 00:00:00" (usar junto com --desde)')
    args = parser.parse_args()

    inicio, fim = _janela(args)
    print(f"Janela: {inicio}  →  {fim}")

    conn_sql = connect_sqlserver()
    conn_ts = connect_timescale()

    try:
        print("Agregando por (id_ihm, hora) nos dois bancos...")
        agg_sql = _agregado_sqlserver(conn_sql, inicio, fim)
        agg_ts = _agregado_timescale(conn_ts, inicio, fim)

        buckets = sorted(set(agg_sql) | set(agg_ts))
        divergentes = [b for b in buckets if agg_sql.get(b) != agg_ts.get(b)]

        print(f"{len(buckets)} buckets (id_ihm, hora) na janela — {len(divergentes)} divergentes no agregado.")

        if not divergentes:
            print("PARIDADE OK — nenhuma divergência de contagem/soma na janela.")
            return

        print("\nDetalhando divergências (diff linha-a-linha só nos buckets afetados):\n")
        total_faltando_ts = 0
        total_sobrando_ts = 0
        ihms_divergentes = sorted({id_ihm for id_ihm, _ in divergentes})

        for id_ihm in ihms_divergentes:
            linhas_sql = _linhas_sqlserver(conn_sql, id_ihm, inicio, fim)
            linhas_ts = _linhas_timescale(conn_ts, id_ihm, inicio, fim)

            faltando_no_ts = linhas_sql - linhas_ts   # está no SQL Server, não no Postgres
            sobrando_no_ts = linhas_ts - linhas_sql    # está no Postgres, não no SQL Server

            n_falta = sum(faltando_no_ts.values())
            n_sobra = sum(sobrando_no_ts.values())
            total_faltando_ts += n_falta
            total_sobrando_ts += n_sobra

            if n_falta or n_sobra:
                print(f"IHM {id_ihm}: {n_falta} linha(s) faltando no Postgres, "
                      f"{n_sobra} linha(s) a mais no Postgres")
                for row, qtd in list(faltando_no_ts.items())[:5]:
                    print(f"    faltando: id_registrador={row[1]} dt={row[2]} valor={row[3]} (x{qtd})")
                for row, qtd in list(sobrando_no_ts.items())[:5]:
                    print(f"    a mais:   id_registrador={row[1]} dt={row[2]} valor={row[3]} (x{qtd})")

        print(f"\nResumo: {total_faltando_ts} linha(s) faltando no Postgres, "
              f"{total_sobrando_ts} linha(s) a mais no Postgres, na janela avaliada.")
    finally:
        conn_sql.close()
        conn_ts.close()


if __name__ == "__main__":
    main()
