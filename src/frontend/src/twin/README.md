# Gêmeo digital (twin) — arquitetura

Tela cheia em `/twin/:machineId` (botão **Gêmeo digital** no cabeçalho da máquina). React +
react-three-fiber, dentro do PCP: herda login, permissões (`twin:ver` / `twin:gerenciar`) e branding.

```
twin/
  core/                    genérico — não sabe nada de nenhuma máquina
    TwinCanvas.jsx         palco: luz, ambiente, chão, pós-processamento, suavização de frames
    Part.jsx               <Part>: hover, clique, esmaecer, explodir, halo/tremor de alerta
    CameraRig.jsx          câmera coreografada (clique → voa até a peça; Esc/vazio → volta)
    store.js               estado de UI (zustand): seleção, modo, cenário, cursor da linha do tempo
    frame.js               suavização in-place (60 fps sobre dado de 1 s), frameEm(), fmtTempo()
    useLiveMachine.js      WebSocket /api/twin/ws/{id} (1 s) + histórico curto p/ tendências
    useInsights.js         saúde + tempo-até-o-limite do backend (30 s), fundidos ao estado das peças
    useSimulacao.js        POST /simular com debounce/cancelamento (modo what-if)
    comandos.js            /comando e /aplicar (escrita no CLP via Coletor)
    overlay.js + ui/TagLayer.jsx   selos "!" e dicas de hover (DOM único, projeção da câmera)
    ui/                    TwinShell, Chrome (barra, KPIs, alertas), Inspector, Simulacao, Demo
  machines/
    registry.js            tipo_maquina → manifesto do twin
    bausano/               a Extrusora Bausano (piloto)
```

## Como funciona

- **Uma fonte de verdade por frame.** A cena só renderiza um `frame` (objeto com números). Ao vivo,
  ele vem da telemetria; em modo Simulação, do cenário previsto no instante do cursor — por isso
  "viajar no tempo" é só trocar o frame. O `TwinCanvas` suaviza o frame (`Smoother`) e as peças
  leem o valor suavizado dentro de `useFrame`.
- **Peça = definição + modelo.** Cada peça é `{ id, label, group, Model, explode, focusScale?,
  desc?, specs?, spark? }`. `<Part>` cuida de toda a interação; o `Model` só desenha e anima.
- **Estado por peça vem do manifesto** (`deriveAll(frame)` → `{ status: ok|warn|fault, metrics,
  saude?, visible? }`). Os insights preditivos do backend entram por cima (`fundirInsights`).

### Regras para escrever modelos
1. `<Part>` **clona o material de cada malha** (materiais são compartilhados entre peças). Animações
   dinâmicas devem alterar `ref.current.material`, nunca uma referência guardada do original.
2. Mutar objetos three deve ficar em `useFrame` (ou em funções auxiliares) — o lint do React
   Compiler recusa mutação de valores capturados.
3. Não use `<Html>` do drei para rótulos (1 root React por rótulo; quebra ao desmontar durante o
   render). Rótulos vão pela `TagLayer`.

## Criar o twin de outra máquina

1. `machines/<maquina>/geometry.js` (medidas/limites), `materials.js`, `parts/*.jsx` (modelos).
2. `machines/<maquina>/manifest.jsx` exportando: `parts`, `toFrame(data)`, `deriveAll(frame)`,
   `estado(frame)`, `kpis(frame, derived)`, `origin`, `home` (câmera) e, opcionalmente,
   `simulacao` (alavancas, `toBody`, métricas) e `demo` (ações de demonstração).
3. Registrar em `machines/registry.js` com o **mesmo nome** do tipo em Configurações → Tipos de Máquina.
4. Backend: um módulo de física em `api/services/twin/` e os endpoints equivalentes (ver abaixo).

## Backend (`src/api/routers/twin.py`, `src/api/services/twin/`)

| Endpoint | Para quê |
|---|---|
| `GET /api/twin/{id}/estado`, `WS /api/twin/ws/{id}` | estado leve (≈0,2 s; o `/detail` do PCP leva ~8–11 s) |
| `POST /simular` | what-if: rotação %, ajuste de temperatura, motores ativos, horizonte → frames + resumo |
| `POST /otimizar` | recomendação (maior vazão dentro de pressão ≤ 90 % do limite, corrente ≤ nominal, ajuste ≤ +10 °C) |
| `GET /previsao` | tendência robusta (Theil–Sen) e minutos até o limite |
| `GET /saude` | saúde por peça: resíduo do modelo + comparação com a mediana dos pares |
| `POST/DELETE /calibrar` | ajusta `i0`, `k_i`, `pressao_max` ao histórico (exige rotação publicada; R² ≥ 0,9) |
| `POST /comando`, `POST /aplicar` | escrita no CLP via Coletor (`twin:gerenciar`) |

O modelo (`fisica_bausano.py`) é Python puro e é **o mesmo** que o mock do CLP usa
(`virtualizacao/extrusora_bausano/clp/mock_clp_bausano.py`) — testes em
`src/api/tests/test_twin_fisica.py`. É um modelo de ordem reduzida, não CFD: o painel rotula os
valores como estimativa e mostra as premissas ("Como o modelo calcula").

### Segurança das escritas
- `/aplicar` (rotação + ajuste de setpoint) exige `twin:gerenciar`, confirmação na UI e que o CLP
  publique o eco do ajuste (`rpm_pct_aplicado`).
- Ações de **demonstração** (falha de motor, superaquecer zona, forçar alarmes) só valem em máquina
  **virtual** (CLP em `host.docker.internal`/`127.0.0.1`); `TWIN_DEMO_COMANDOS=false` as desliga.
  **Ao ligar CLP físico (Fase 7), defina `TWIN_DEMO_COMANDOS=false`.**
