# PCP 2.0 — Plano mestre da refatoração (PCP/MES/ERP + Agentes de IA)

## Context

O PCP cresceu por camadas: cada ideia nova foi colocada por cima da anterior. Resultado, medido no código:

- **`src/api/services/queries/_core.py` tem 5.908 linhas** com ~150 funções misturando SQL cru T-SQL + pandas, regras de negócio
  (`update_ordem_status`, `recalcular_turno_ordens_ativas`), detecção de alertas e snapshots específicos por tipo de máquina
  (`get_forno_snapshot`, `get_extrusora_snapshot`, `get_bausano_snapshot`, `get_ensaio_snapshot`).
- **Modelo de domínio pobre:** "máquina = IHM"; OP amarrada a linha+peça. Não existe produto/BOM/roteiro, cliente, fornecedor,
  estoque, compra, venda, custo, qualidade, pessoas/habilidades.
- **Telas gigantes** (Historico.jsx 2.449 l, OrdensProducao 1.057, Configuracoes 952, MaquinaDetalhe 944) e `/detail` de 8–11 s.
- **Dois bancos** (SQL Server p/ cadastro/OPs + Timescale p/ telemetria); sem testes na camada MES (só coletor e física do twin).

Objetivo: **PCP completo, nível de mercado, com agentes de IA como diferencial** — do pedido de venda ao caixa, com o chão de
fábrica (fábrica → linha → máquina → twin) e um agente que conhece a produção, simula no twin, prevê e prescreve.

### Decisões já tomadas com o Bruno
| Tema | Decisão |
|---|---|
| Estratégia | **Refatorar o que existe, por dentro** — sem repo novo. **Não quebrar Twin nem Coletor** (contratos congelados). |
| Banco | **Tudo em PostgreSQL + TimescaleDB** (sai o SQL Server). |
| Escopo ERP | **ERP completo, incluindo fiscal e financeiro.** |
| IA | **Claude via API, com níveis de autonomia** e auditoria. |

> **Ressalva honesta sobre "fiscal":** NF-e/NFS-e, SPED e tributação BR são um produto por si só e têm risco legal. Recomendo
> **não construir o motor SEFAZ**: integrar um emissor (Focus NFe / PlugNotas / eNotas) atrás de uma interface `EmissorFiscal`,
> e deixar Fiscal/Financeiro pesado para as **últimas fases** — as fases 0–5 já entregam o valor de PCP e IA.

---

## Princípios (o que impede de amarrar de novo)

1. **Monólito modular por domínio.** Cada domínio é uma pasta isolada (`models / schemas / service / router / events`); um domínio
   só fala com outro pelo `service` público ou por **evento**. Sem SQL dentro de router; sem regra dentro de query.
2. **Um motor de dados:** Postgres (+Timescale). SQLAlchemy 2.0 (modelos) + Alembic (já existe). pandas só para análise, não para CRUD.
3. **Ledger imutável** para estoque, apontamento e financeiro (nada de UPDATE em saldo — saldo = soma de movimentos).
4. **Eventos internos com outbox** (`OPConcluida → baixa de estoque → custo → contas a receber → notificação → agente`). É o que
   evita "uma ideia passar por cima da outra".
5. **Tipos de máquina por manifesto**, não por `if tipo == "forno"`: os snapshots específicos viram plugins (a base já existe em
   `frontend/src/twin/machines/<m>/manifest.jsx` e `machineViews/registry.js`).
6. **Agente nunca no loop crítico nem na segurança** (NR-12): só supervisório, sempre via Coletor, em faixas seguras, com auditoria.
7. **Characterization tests antes de mexer** em qualquer coisa que o Twin/Coletor consome.

## Zona protegida (contratos congelados)

| Componente | Contrato que NÃO muda | Ponto de acoplamento a preservar |
|---|---|---|
| Coletor `coletor/` | API `/v1/...`, WS, MQTT, tags | Adaptador `src/monitoramento` grava em `tb_log_registrador` (hoje via `pyodbc`+`psycopg`): passa a gravar no Postgres unificado, mesmo schema/colunas |
| Twin `src/frontend/src/twin/` + `api/routers/twin.py` | Rotas `/api/twin/*` e WS `/api/twin/ws/{id}` | `api/services/twin/telemetria.py` importa **`db.run_query`, `db.run_query_telemetria` e `queries._core.get_bausano_snapshot`** → manter esses 3 símbolos como *shims* até o twin ganhar sua própria camada de dados (Fase 1) |
| Dominant/Demo (removidos em 2026-09-26; tag `legado-pre-limpeza`) | `demo/`, `docker-compose.dominant.yml` | Migração de banco só depois de a instância de dev provar; Dominant por último e com backup |

---

## Arquitetura alvo

```
Máquinas/CLP ──Modbus──► COLETOR (intocado) ──► Adaptador ─► Postgres/Timescale (telemetria)
                                                                  │
┌──────────────────────────── API (FastAPI, monólito modular) ────┴─────────────────────────┐
│ core: empresa, auth/RBAC, auditoria, eventos(outbox), jobs                                │
│ cadastros: pessoas(cliente/fornecedor), itens, BOM, roteiros, centros de trabalho, calendário│
│ comercial │ suprimentos │ estoque │ pcp (MRP, MPS, capacidade, sequenciamento, OP)          │
│ chão de fábrica (MES): apontamento, paradas, turnos, OEE, andon, terminal do operador      │
│ qualidade │ manutenção │ pessoas/equipes │ custos │ financeiro │ fiscal(adapter)           │
│ relatórios/BI │ integrações (API pública, webhooks)                                         │
│ twin (existente) ◄──── ferramentas ────► PLATAFORMA DE AGENTES (Claude tool-use)          │
└────────────────────────────────────────────────────────────────────────────────────────────┘
Frontend React 19: shell + módulos por permissão (registry já existe) + design system único
```

Estrutura de pastas nova (backend): `src/api/domains/<dominio>/…`; o `api/modules/registry` atual continua sendo o catálogo de
permissões (`ver/gerenciar`) e passa a listar os novos domínios. `_core.py` é **esvaziado por fatias** (cada função migra para o
domínio dono e é apagada); ao final, o arquivo some.

---

## Catálogo de módulos (o que um PCP/ERP "parrudo" precisa)

**Já existe (a reorganizar):** visão geral da fábrica, linhas, máquinas, turnos, OPs, alertas, manutenção (OS), histórico, painéis TV, twin, usuários.

**Novos:**
1. **Cadastros mestres:** clientes, fornecedores, itens/SKU (unidades e conversões), **BOM multinível com revisões**, **roteiros**
   (operação × centro de trabalho × tempo de setup/ciclo), centros de trabalho (= máquina/estação), calendário de fábrica.
2. **Comercial:** cotação → **pedido de venda**, tabela de preços, **promessa de entrega (ATP/CTP)** consultando capacidade+estoque, expedição.
3. **Suprimentos:** requisição, cotação, **ordem de compra**, recebimento/conferência, avaliação de fornecedor (OTD, qualidade, preço).
4. **Estoque:** depósitos/endereços, **movimentos (ledger)**, **lotes e rastreabilidade (genealogia)**, reservas, inventário cíclico, custo médio, ponto de pedido.
5. **PCP:** **MPS**, **MRP** (explosão, lead time, lote mínimo, estoque de segurança → OPs e OCs sugeridas), **capacidade finita (CRP)**,
   **sequenciamento/Gantt** (arrastar e soltar, regras, setup), ciclo de vida da OP (planejada→firme→liberada→em execução→encerrada), replanejamento.
6. **Chão de fábrica (MES):** apontamento automático (coletor) + manual, refugo/retrabalho, paradas com motivo, **OEE (disp×perf×qual)**,
   andon, **terminal do operador** (tablet), painéis de TV.
7. **Qualidade:** planos de inspeção, não-conformidades, **CEP/SPC**, laudos/certificados (o ensaio de Tração e Flexão gera laudo), bloqueio de lote.
8. **Manutenção:** ativos, **preventiva** (calendário/horímetro), corretiva/OS, peças sobressalentes ligadas ao estoque, MTBF/MTTR, **preditiva** (twin).
9. **Pessoas e equipes:** operadores, manutentores, habilidades/certificações, alocação por turno/linha, horas apontadas.
10. **Custos:** custo padrão × real por OP (material + MOD + CIF + energia medida pelas máquinas), margem por pedido.
11. **Financeiro:** contas a pagar/receber, fluxo de caixa, centros de custo, conciliação bancária.
12. **Fiscal (adapter):** NF-e saída/entrada, NFS-e, cadastro tributário (NCM/CFOP/CST) via provedor.
13. **Relatórios/BI:** biblioteca pronta (produção, OEE, atrasos, refugo, consumo, custo), **história da produção** (linha do tempo por OP/lote), exportação, agendamento por e-mail.
14. **Integrações:** API pública versionada, webhooks, importação CSV/planilha, conectores de ERP externo (opcional).

---

## Plataforma de Agentes de IA (o diferencial)

**Caso-âncora (o exemplo do Bruno):** *"com a rotação em X a produção subiu, mas após 45 min a pressão passou do limite e parou para
descanso; que tal 40 min em X + 5 min de descanso?"* = descobrir o **ciclo de trabalho ótimo** sob restrições físicas. O Twin já tem
a física (`fisica_bausano.simular/otimizar`) e a previsão (Theil-Sen). O que falta é o **histórico estruturado** e o **agente**.

**Camadas**
1. **Fundação de dados:** `episodio_operacao` (segmenta a telemetria em regimes: rotação, setpoints, duração, produção, o que encerrou
   — limite de pressão, parada, ordem), `evento_processo`, junto de OPs/paradas/qualidade. Continuous aggregates do Timescale p/ OEE e produção/hora
   (mata o `/detail` de 10 s).
2. **Motor analítico:** correlação/importância (regressão + GBM), curvas de limite, previsão de tempo-até-limite/falha, "episódios parecidos".
   Recomendações vêm de **simulação no twin + otimização**, não só de correlação (correlação ≠ causa → propor experimento em faixa segura).
3. **Ferramentas tipadas (tool-use)** expostas ao agente: `consultar_telemetria`, `consultar_ops`, `episodios_similares`, `simular_twin`,
   `otimizar_twin`, `prever_limite`, `ver_estoque/necessidades`, `simular_replanejamento`, `criar_recomendacao`, `propor_ordem_compra`, `abrir_os` …
   Todas passam pelo RBAC do usuário e são registradas.
4. **Agentes especializados** (mesma plataforma): **Copiloto** (perguntas em linguagem natural: "por que a OP 123 atrasou?"),
   **Processo** (parâmetros/ciclos), **Planejador** (MRP/sequenciamento/replan), **Manutenção** (preditiva), **Qualidade**, **Compras**,
   **Briefing de turno** (resumo automático no início/fim do turno).
5. **Governança:** níveis de autonomia por agente/ação — **1 sugere · 2 aprova-e-executa · 3 autônomo só em faixa segura**; tabela
   `agente_acao` (entrada, ferramentas, resultado, quem aprovou); escrita em CLP só via Coletor + whitelist + limites duros; *kill switch*;
   `TWIN_DEMO_COMANDOS=false` com hardware real (já registrado no roadmap).
6. **Implementação:** Anthropic SDK (Messages API + tool runner, prompt caching), camada `LLMProvider` abstrata (deixa porta aberta p/ local),
   modelo rápido p/ classificação/resumos e modelo forte p/ análise profunda; jobs assíncronos p/ análises longas; memória de "lições aprendidas"
   com aprovação humana (pgvector); **evals** com cenários gravados antes de subir o nível de autonomia.

---

## Fases (cada uma termina demonstrável e com testes)

| Fase | Entrega | Observação |
|---|---|---|
| **0 — Fundação** | Postgres unificado (schemas `core/mes/erp/ts`), SQLAlchemy models + Alembic, esqueleto `domains/`, outbox/eventos, auditoria, **testes de caracterização** (Twin, Coletor, principais endpoints), CI local | Nada de feature nova. Congela contratos. |
| **1 — Migração do MES existente** | Portar por fatias `_core.py` → domínios (`linhas/maquinas`, `turnos`, `ordens`, `alertas`, `manutencao`, `historico`) em Postgres; script de migração de dados SQL Server→PG; shims p/ Twin; adaptador do coletor grava só no PG; aggregates Timescale | Ao fim: SQL Server desligado, `_core.py` apagado, `/detail` < 1 s |
| **2 — Cadastros + Estoque + Compras/Vendas básicos** | itens, BOM, roteiros, clientes/fornecedores, ledger de estoque+lotes, pedido de venda, requisição/OC, recebimento | OP passa a nascer de item+BOM+roteiro |
| **3 — PCP de verdade** | MPS, MRP, capacidade finita, Gantt/sequenciamento, apontamento, OEE, terminal do operador | Chão de fábrica alimenta o ledger sozinho |
| **4 — Plataforma de Agentes v1 + Copiloto** | Fundação de episódios, ferramentas, Copiloto (nível 1), briefing de turno, caso-âncora (ciclo ótimo) no twin Bausano | Entrega o "uau" cedo |
| **5 — Qualidade, Manutenção preditiva, Pessoas** | inspeção/CEP/laudos, preventiva+preditiva, habilidades/alocação; agentes de Manutenção e Qualidade | |
| **6 — Custos + Financeiro** | custo real vs padrão, AP/AR, fluxo de caixa, margem por pedido; agente de Compras | |
| **7 — Fiscal (via provedor) + BI + API pública** | NF-e/NFS-e por adapter, relatórios agendados, webhooks; agentes nível 2/3 sob evals | |
| **8 — Frontend/design system** *(contínuo)* | Shell único, componentes base, telas quebradas em componentes < 300 l; cada fase entrega suas telas | Não é fase final: acompanha as demais |

Multi-cliente/onboarding (fases 1–7 do plano anterior) continua valendo: manifesto+registry, branding em runtime, permissões `ver/gerenciar`.

---

## Arquivos críticos (existentes) e o que acontece com eles

- `src/api/services/queries/_core.py` (5.9k l) → **fatiado e apagado** ao longo da Fase 1; ordem: turnos → alertas → manutenção → OPs → histórico → snapshots por tipo (viram plugins).
- `src/api/services/db.py` → um engine só (PG); `run_query`/`run_query_telemetria` viram *shims* até o twin usar o novo acesso.
- `src/api/modules/{manifestos,registry,permissions}.py` → reaproveitados; ganham os domínios novos.
- `src/api/services/twin/{telemetria,fisica_bausano,comandos}.py` → **só mudam o acesso a dados**; física e rotas intactas.
- `src/monitoramento/{database,ingestao,sincronizacao}.py` → trocar `pyodbc` (SQL Server) por PG; sem alterar `coletor/`.
- `src/alembic/versions/*` → nova baseline PG (as migrações T-SQL atuais ficam arquivadas).
- `src/frontend/src/pages/*` → quebrar em `features/<dominio>/…`; `twin/` intocado.

## Verificação (por fase)

- **Testes de caracterização** (Fase 0) rodando antes/depois de cada fatia: `pytest src/api/tests coletor/tests src/monitoramento`; snapshots das respostas de `/api/twin/*` e `get_bausano_snapshot` comparados byte a byte.
- **Paridade de dados** SQL Server → PG (contagens, somas, amostras de OPs/turnos) antes de desligar o SQL Server.
- **Stack completa** via `docker compose -p pcp-validacao` (projeto isolado, como já feito) — nunca nos volumes reais do Bruno/Dominant.
- **Ponta a ponta no navegador** (pedido de venda → MRP → OP → apontamento pelo coletor simulado → estoque → custo) com a extensão do Chrome/`demo/`.
- **Agentes:** suíte de evals (cenários gravados do Bausano) + revisão do log `agente_acao`; nível de autonomia só sobe com evals verdes.

## Riscos
1. Escopo "ERP completo" é gigante → fases estritas, fiscal via provedor, MVP por módulo.
2. Migrar banco e reorganizar ao mesmo tempo → por isso Fase 0 (testes) e fatias pequenas, cada uma com rollback.
3. Dados reais da IA: hoje o histórico é de máquinas virtuais; a qualidade das recomendações só é validada com CLP físico.
4. Dominant/apresentações em andamento → instância protegida, migrada por último.

## Próximo passo imediato (se aprovado)
Iniciar **Fase 0**: (a) ler `_core.py` por blocos de domínio e produzir o mapa função→domínio-alvo; (b) escrever os testes de caracterização
do que o Twin e o Coletor consomem; (c) subir Postgres unificado no compose de dev com o esqueleto `domains/` + outbox.
