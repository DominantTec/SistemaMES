# Simulação de fábrica (estresse funcional do PCP 2)

Dirige a API como uma fábrica de verdade: compras, vendas, MRP, OPs (até o fim, cancelada, encerrada no meio), máquinas que medem
em peça/metro/kg/m² (contador bruto do CLP → unidade do item), expedição, financeiro, qualidade, agenda, segurança e corridas
concorrentes. Termina auditando invariantes (estoque = ledger, produzido = apontamentos, AR/AP = expedido/recebido, outbox limpo).

## Sandbox isolado (não toca o banco `pcp` do PCP 2)
```bash
# uma vez: banco pcp_sim + API de teste na porta 8031 com o código do repositório montado
docker exec -e PGPASSWORD=... pcp-v2-pg psql -U pcp -d postgres -c "CREATE DATABASE pcp_sim"
docker run -d --name pcp-sim-api --network pcp-v2_default --env-file <env com PG_NAME=pcp_sim> -p 8031:8000 \
  -v <repo>/src:/app pcp-v2-api sh -c "alembic -c alembic_pg.ini upgrade head && uvicorn api.main:app --host 0.0.0.0 --port 8000"
```
## Rodar (de dentro de `src/`)
```bash
python -m scripts.simulacao --reset            # recria pcp_sim, reinicia a API e roda tudo
python -m scripts.simulacao unidades volume    # só alguns cenários (ciclo compras estoque op mes vendas financeiro corridas
                                               #   unidades qualidade ativos agenda seguranca publica volume)
```
Variáveis: `SIM_API`, `SIM_PG_PORT`, `SIM_PG_NAME`, `SIM_USER`, `SIM_PASS`. Como o código é montado sem reload, `docker restart pcp-sim-api` após editar.
