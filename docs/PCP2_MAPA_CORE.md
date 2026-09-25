# Mapa `_core.py` → domínios-alvo (PCP 2.0, Fase 0)

`src/api/services/queries/_core.py` tem 5.908 linhas / ~150 funções. Cada função abaixo tem **um** domínio dono na
Fase 1; ela é reescrita em Postgres (SQLAlchemy) dentro do domínio e **apagada** de `_core.py`. Números = linha atual.

Legenda de destino: `mes/` = chão de fábrica · `pcp/` = planejamento · `manut/` = manutenção · `alertas/` · `cad/` = cadastros ·
`twin/` = já isolado · `nucleo/` = infra.

## Ordem de fatiamento (menor risco → maior)
1. **turnos** → 2. **alertas** → 3. **manutenção** → 4. **cadastros de máquina/linha/tipo** → 5. **ordens (OP)** → 6. **histórico/overview** → 7. **snapshots por tipo** (viram plugins)

## 1. Turnos → `mes/turnos`
`get_line_shifts` 2064 · `update_line_shifts` 2130 · `_ensure_ocorrencias_futuras` 2231 · `_abrir_turno` 2291 · `_fechar_turno` 2326 ·
`get_proximos_turnos` 2350 · `abrir_turno_manual` 2392 · `fechar_turno_manual` 2410 · `get_historico_turnos` 2427 ·
`link_modelo_to_linhas` 2458 · `_ensure_ocorrencias_futuras_from_modelo` 2486 · `_get_current_shift_window` 328 ·
`get_machine_shifts` 150 · `get_historico_turnos_machine` 538 · `_get_horas_restantes_turno` 4649

## 2. Alertas → `alertas/`
`_criar_alerta_interno` 5204 · `_resolver_alerta_interno` 5223 · `_handle_alert` 5238 · `_check_op_atrasada` 5252 ·
`_snapshot_status_maquinas` 5304 · `_detectar_e_criar_alertas` 5370 · `detectar_alertas_throttled` 5457 · `get_alertas` 5469 ·
`get_alertas_stats` 5531 · `reconhecer_alerta` 5552 · `resolver_alerta` 5560 · `get_alertas_config` 5570 · `save_alerta_config` 5594 ·
`delete_alerta_config` 5622 · `toggle_alerta_config` 5626
> `_check_op_atrasada` depende de OPs → passa a consumir **evento** `OPAtrasada` em vez de consultar a tabela de OPs.

## 3. Manutenção → `manut/`
`_detectar_os_manutencao` 5637 · `detectar_os_manutencao_throttled` 5721 · `get_os_manutencao` 5730 · `create_os_manual` 5801 ·
`iniciar_atendimento_os` 5818 · `concluir_os` 5829 · `cancelar_os` 5846 · `get_manutencao_stats` 5857 · `get_manutentores_ihm` 5896

## 4. Cadastros de máquina/linha/tipo → `cad/`
`get_lines_df` 22 · `get_machines_by_line_df` 53 · `get_all_machines` 1952 · `update_machine_tipo` 1984 · `listar_tipos_maquina` 2000 ·
`criar_tipo_maquina` 2013 · `atualizar_tipo_maquina` 2029 · `excluir_tipo_maquina` 2046 · `get_machine_config_data` 2536 ·
`update_machine_config` 2633 · `set_meta_manual_ihm` 2610 · `get_pecas_by_linha` 4527 · `update_peca_meta` 4546 · `create_peca` 4553 ·
`delete_peca` 4560 · `get_rota_peca` 4565 · `update_rota_peca` 4634 · `get_possible_pieces` 230 · `get_producao_teorica*` 4174–4198 ·
`_resolve_nome` 1828 · `_avatar` 1843
> `peca` + `rota_peca` são o embrião de **item + roteiro** (Fase 2): migrar já com o modelo novo, sem cópia 1:1.

## 5. Ordens de produção → `pcp/ordens`
`get_all_ordens` 3603 · `proximo_numero_op` 3646 · `create_ordem` 3657 · `update_ordem_status` 3995 (≈150 l de regra → máquina de estados) ·
`delete_ordem` 4147 · `calcular_metas_op` 4209 · `_recalcular_metas_linha` 3684 · `_set_meta_linha` 3912 · `_op_ativa_linha` 3934 ·
`_ativar_proxima_op` 3951 · `_get_producao_linha_desde` 4322 · `_get_terminal_ihms` 4365 · `_get_producao_refugo_op` 4378 ·
`_criar_complemento_se_necessario` 4461 · `_finalizar_op_automatico` 4493 · `_get_n_etapas` 4589 · `_init_op_pecas` 4606 ·
`_set_meta_rota` 4678 · `_clear_meta_rota` 4689 · `recalcular_turno_ordens_ativas` 4698 (≈150 l) · `save_op_distribuicao` 4854 ·
`_get_machine_stats_op` 4879 · `get_op_fluxo` 4936
> Vira máquina de estados explícita (planejada→firme→liberada→em execução→encerrada) publicando eventos (`OPLiberada`, `OPConcluida`).

## 6. Visões, histórico e KPIs → `mes/visoes` (leituras sobre Timescale + continuous aggregates)
`get_machine_timeline` 64 · `get_meta` 278 · `get_meta_register` 314 · `get_selected_piece` 246 · `get_metrics_machine` 390 (**≈4,5 s — alvo do aggregate**) ·
`get_machine_detail` 1429 (**8–11 s**) · `get_overview_topbar` 1854 · `get_overview_turno` 2660 · `get_overview_linhas` 2716 · `get_overview_data` 2780 ·
`get_historico_data` 2795 · `get_producao_hora_maquina` 2932 · `get_pareto_paradas` 2957 · `get_ordens_funil` 3107 ·
`get_historico_linha_detalhe` 3132 · `get_historico_maquina_detalhe` 3315 · `get_line_detail` 3356 · `_gravar_log_registrador` 2597

## 7. Snapshots por tipo → plugins de tipo de máquina (`mes/tipos/<tipo>`)
`_is_ensaio` 612 · `_get_registrador_snapshot_recente` 620 · `_resolve_registrador_id` 652 · `_resolve_registradores_por_ihm` 664 ·
`get_ensaio_snapshot` 685 · `_is_forno` 769 · `get_forno_snapshot` 789 · `_is_extrusora` 955 · `get_extrusora_snapshot` 977 ·
`_is_bausano` 1118 · `_bausano_alarm_events` 1135 · **`get_bausano_snapshot` 1168 (contrato do Twin)** · `get_bausano_zona_curva` 1283 ·
`get_bausano_zonas_config` 1318 · `set_bausano_zona_config` 1362 · `get_bausano_periodo` 1377
> `get_bausano_snapshot(machine_id, com_alarmes)` é o único símbolo que o Twin importa: mantém-se como shim até o Twin ter camada própria.

## Infra/simulação → `nucleo/`
`_mark_meta_dirty` 47 · `setup_ghost_data` 5095 (semente de máquinas fantasma → vira *seed* em `demo/`, fora da API)

## Fragilidades encontradas (corrigir na Fase 1)
- Import circular: `api.routers.twin` → `api.modules.registry` → `manifestos` → `api.routers.twin` (só funciona se `registry` for importado antes).
- Detecção de alertas/OS "throttled" rodando dentro de leituras HTTP (`detectar_*_throttled`) → mover para *job* em background.
- Regra de negócio dentro de funções de query (`update_ordem_status`, `recalcular_turno_ordens_ativas`) e lógica de `tipo` por `if _is_forno(...)`.
- `run_query*` devolve DataFrame para tudo; CRUD simples não precisa de pandas.
