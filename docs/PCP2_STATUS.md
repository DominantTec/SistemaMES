# PCP 2.0 — Status e como rodar (2026-09-24)

Plano completo: `PCP2_PLANO.md` · mapa do legado: `PCP2_MAPA_CORE.md`.

## O que está pronto (e como foi verificado)

| Fase | Entrega | Verificação |
|---|---|---|
| 0 Fundação | Contratos do Coletor e do Twin congelados em testes; barramento de eventos + **outbox transacional**; auditoria; `alembic_pg/` | `coletor/tests/test_contrato_api.py`, `api/tests/test_contratos_congelados.py`, `test_eventos.py`, `test_outbox.py` |
| 1 Banco unificado | Todo o MES roda em **PostgreSQL + TimescaleDB** (`DB_BACKEND=postgres`): ponte T-SQL→PG (`api/services/dialeto_pg.py`), adaptador do Coletor em PG, migração de dados (`scripts/migrar_mssql_para_pg.py`) | **Teste A/B** SQL Server × PG (`scripts/paridade.sh`): 48 passos + 42 GETs → **0 diferenças**; stack v2 validada ponta a ponta (mock CLP → coletor → adaptador → PG → API/twin) |
| 2 ERP base | Cadastros (itens, pessoas, **BOM multinível com revisões**, centros de trabalho, roteiros), **estoque como ledger imutável** (lotes, FEFO, reservas, transferência, inventário), vendas, compras/recebimento | 100+ testes de domínio e HTTP; triggers bloqueiam UPDATE/DELETE no ledger |
| 3 PCP | **MRP** (motor puro, multinível, lote, segurança, lead time), **capacidade finita** (Gantt, carga, what-if, promessa de entrega), **OP** (estados, backflush, WIP) e **ponte com o chão de fábrica legado** (OP sombra + apontamento automático pelos contadores) | `test_mrp.py` (15), `test_agenda.py` (10), `test_pcp_*` |
| 4 IA | Plataforma de agentes (Claude API, tool-use, cache), 20 ferramentas, **governança por níveis 0–3**, aprovação/auditoria, lições, **análise de ciclo de trabalho** aprendida do histórico | `test_ia_*` (48); requisição ao Claude validada contra o SDK real via transporte HTTP simulado |
| 5 Qualidade · Ativos · Pessoas | Planos de inspeção, inspeção com **bloqueio automático de lote** + NC, **CEP** (I-MR, Cp/Cpk, regras Western Electric); preventivas por calendário/horas de uso + MTTR/MTBF; matriz de competências com certificação e **escala que recusa quem não está qualificado** | `test_qualidade` (11), `test_ativos_pessoas` (7), HTTP |
| 6 Custos · Financeiro | Contas a receber/pagar **geradas por eventos** (expedição/recebimento, idempotentes), baixa parcial, aging, **fluxo de caixa** projetado; custo **padrão × real** por OP (custo médio, refugo) e **margem por pedido** | `test_financeiro_custos` (10) |
| 7 Integrações · Fiscal · BI | **API pública** por chave/escopo (hash SHA-256), **webhooks assinados** (HMAC, backoff, dead-letter), relatórios CSV/XLSX, nota fiscal via `EmissorFiscal` (**emissor simulado**) | `test_fase7` (8) |
| 8 Frontend | Telas de Cadastros, Estoque, Pedidos de venda, Compras, Planejamento (Gantt/carga/MRP/OPs/E se…/Promessa) e IA (chat, ações, agentes) | lint limpo, build ok, capturas em Chrome headless (`scripts/captura_telas.py`) |

Testes: `api` 200 · `coletor` 43 (+5 pulados) · `monitoramento` 20 · paridade A/B legado × PG: 0 diferenças.

## Rodar

```bash
# Postgres de desenvolvimento (localhost:55700, db pcp)
docker compose -p pcp-pg-dev -f src/docker-compose.pg-dev.yml up -d
cd src && PG_DSN=postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp alembic -c alembic_pg.ini upgrade head
python -m pytest api/tests                      # testes de domínio rodam neste banco (transação revertida)

# Stack completa v2 (sem SQL Server): API :8021, front :3010, coletor :8110
cp .env.v2.example .env.v2                      # troque as senhas
docker compose -p pcp-v2 -f docker-compose.v2.yml --env-file .env.v2 up -d --build
python scripts/seed_demo_erp.py --base http://localhost:8021 --user <gestor> --senha '...' --ihm-extrusora 1   # dados de demonstração (ACM)

# Paridade legado × novo (precisa do PG de dev + container SQL Server descartável — ver cabeçalho do script)
bash scripts/paridade.sh
```

## Agentes de IA

- Defina `ANTHROPIC_API_KEY` no ambiente da API. Modelo padrão `claude-opus-5` (`IA_MODELO`), esforço `medium` (`IA_ESFORCO`).
  `IA_PROVEDOR=desligado` desliga. Sem chave, a tela avisa e o **briefing de dados** continua funcionando.
- Níveis por agente (tela IA → Agentes e autonomia): **0** desligado · **1** sugere · **2** aprova-e-executa · **3** autônomo só em faixa segura.
  Ajuste de máquina **nunca** é automático em nenhum nível; limites em `ia.config.limites`.
- O caso-âncora (ciclo de trabalho ótimo) exige histórico com **variação de rotação**; com pouco dado o sistema diz “dados insuficientes”
  em vez de inventar (`POST /api/ia/analises/ciclo`, ferramenta `analisar_ciclo_operacao`).
- **Não verificado ainda:** conversa real com a API da Anthropic (sem chave neste ambiente) e comportamento com CLP físico.

## Pendente (ordem sugerida)

1. **Corte da Dominant** (SQL Server → PG): usar `migrar_mssql_para_pg.py`, `docker-compose.v2.yml` como base; só com backup e janela combinada.
2. Fatiar e apagar `_core.py` por domínio (ponte T-SQL→PG segue como rede de segurança; ver `PCP2_MAPA_CORE.md`).
3. **Fiscal real**: implementar `EmissorFiscal` para o provedor contratado (Focus NFe/PlugNotas/eNotas) — precisa de certificado digital, credenciais e configuração tributária (o PCP hoje só tem o emissor SIMULADO, sem valor fiscal).
4. Relatórios **agendados por e-mail** (precisa de SMTP) e BI dedicado; conciliação bancária; energia no custo (medida pelas máquinas).
5. Tempo real de operação por operação (estados da máquina) para custo de máquina medido em vez de teórico.
6. Remover `virtualizacao/*/twin3d` legado e `monitoramento/simulator.py` após migrar os twins restantes.
