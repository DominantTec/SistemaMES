# Twin 3D — Extrusora Bausano

> **Nota:** o twin 3D em HTML + `bridge.py` (pasta `twin3d/`) foi removido do repositório. Este documento continua valendo para o **mapa Modbus e o modelo da máquina**, que o mock de CLP e o Coletor ainda usam. O twin atual é o módulo React em `src/frontend/src/twin/`. O código antigo está na tag `legado-pre-limpeza`.

> **Legado.** O twin da Bausano agora vive dentro do PCP (`/twin/<id>`, código em
> `src/frontend/src/twin/`): peças interativas, simulação what-if e previsões. Esta versão
> standalone continua funcionando (bridge + HTML), mas não recebe novidades.

Cena three.js (vanilla, sem framework) + painel estilo IHM. Mesmo contrato HTTP dos outros
twins do projeto (Forno Mufla, Tração e Flexão, Extrusora ACM):

```
GET  /                 -> página 3D (twin3d.html)
GET  /telemetria       -> JSON do estado atual (poll do bridge a cada 0.05s)
POST /comando/<acao>   -> escreve D100 no CLP; acao em:
    partida | parar | forcar_aviso | forcar_parada | zerar_tonelada | reset_geral
```

## Modelo

Motor(es) + redutor (2 ou 4, conforme `num_motores` na telemetria) → acoplamento → barril
com 18 zonas que brilham por temperatura (PV) → cabeça/matriz (brilha pela temperatura
média das zonas) → um trecho curto de perfil extrudado, visível só enquanto `etapa==3`
(produzindo). **Não há nada depois da cabeça** — diferente da Extrusora ACM (que tem
laminação/esteira/guilhotina/pick&place), a Bausano do cliente termina no perfil.

Uma baliza (giroflex) no topo da cabeça acende:
- **âmbar** quando `aviso` está ativo (alarme de aviso — organicamente disparado por uma
  zona escapando do setpoint, ou manualmente pelo botão "Forçar aviso");
- **vermelho piscando** quando `parada` está ativo (alarme de parada — trava a máquina até
  "Reset alarmes", tanto disparado organicamente por pressão crítica quanto manualmente).

O painel lateral mostra as 18 zonas (PV/SP), a corrente de cada motor no inversor (só os
`num_motores` ativos aparecem), pressão da cabeça, força, tonelada (atual/mín/máx) e uma
tendência das últimas grandezas.

## Rodar
```powershell
python ../clp/mock_clp_bausano.py     # janela 1 — a máquina (Modbus :5033)
python bridge.py                       # janela 2 — a ponte (HTTP :8013)
# abra http://127.0.0.1:8013
```
