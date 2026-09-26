# Twin 3D — Extrusora ACM (painel composto de alumínio)

> **Nota:** o twin 3D em HTML + `bridge.py` (pasta `twin3d/`) foi removido do repositório. Este documento continua valendo para o **mapa Modbus e o modelo da máquina**, que o mock de CLP e o Coletor ainda usam. O twin atual é o módulo React em `src/frontend/src/twin/`. O código antigo está na tag `legado-pre-limpeza`.

Mesmo molde do twin do Forno Mufla e da Tração e Flexão: `twin3d.html` (three.js) + bridge
Python que serve a página e expõe telemetria/comandos por HTTP. **Não há CLP acessível** nesta
máquina — só temos a foto da IHM (tela *Operação*, Delta) e a descrição do processo. A simulação
inteira vive num servidor Modbus TCP em Python (`../clp/mock_clp_extrusora.py`).

Processo: canhão de 8 zonas → **Tidey** (matriz plana; sai a chapa de polímero) → **laminação**
(duas bobinas de alumínio entram por cima e por baixo) → **rolo de compressão** (prensa as 3
camadas) → **esteira de ventiladores** (resfriamento) → **guilhotina + encoder** (o encoder conta
a metragem e a guilhotina corta no comprimento programado) → **garra pick&place** empilha as peças.

## Arquitetura — uma fonte de verdade só
```
navegador (three.js) ──HTTP──► bridge.py ──Modbus──► mock_clp_extrusora.py ◄──Modbus── coletor MES
   twin3d.html         telemetria/comando  poller 20Hz      :5032                     (container)
                                                              │
                                                              └──► tb_log_registrador ──► API ──► dashboard
```
O bridge **não tem física nenhuma** — só traduz Modbus↔HTTP. É de propósito: o coletor do MES
lê o mesmo servidor Modbus, então o que aparece no 3D e o que vai pro dashboard **não podem
divergir**.

## Como rodar
```powershell
# 1) CLP virtual (a máquina)
python ../clp/mock_clp_extrusora.py

# 2) ponte do 3D
python bridge.py

# 3) abra
http://127.0.0.1:8012
```
**▶ Partida** liga o aquecimento; quando as 8 zonas + tidey chegam no perfil, a máquina
**entra em produção sozinha**: a rosca sobe a 60 RPM, o dosador alimenta, a pressão sobe a
~150 bar, sai a chapa pelo tidey, o alumínio lamina as 3 camadas, a esteira resfria, o encoder
conta a metragem e a guilhotina corta a cada 3 m — a garra empilha cada peça cortada.

Botões toggle (abrem/fecham):
- **⛃ Dosador** — liga/desliga a alimentação. **Ligado**: caem grãos de material no funil (a tremonha
  é translúcida p/ ver o material). **Desligado**: sem material a **linha inteira para** de avançar
  (vel e vazão → 0, a chapa some, a guilhotina para) — mesmo com a rosca girando.
- **≋ Degasagem** — abre/fecha o respiro de desgaseificação: sai um **vapor** visível pelo respiro.
- **✦ Limpeza** — modo purga: a rosca gira devagar sem material; a produção e a **garra param**.

**■ Parar** derruba tudo e esfria. **⟲ Zerar** volta ao ambiente (e esvazia a pilha).

Simulação **12x acelerada** (`SPEED` no mock): ~1 min de relógio até o perfil pronto; depois
um corte a cada ~2,5 s.

## O que está representado
| Elemento 3D | Significa |
|---|---|
| Motor + caixa azul (redutor) | acionamento da rosca (Cx Redução) |
| Funil + caixa sobre a garganta | dosador / alimentação |
| Barril com 8 bandas | canhão de extrusão; cada banda **brilha** conforme a temperatura da zona |
| Respiro no topo | degasagem — solta vapor quando ligada |
| Peça + bloco laranja | transição + **tidey** (matriz plana); o tidey **incandesce** com a temperatura |
| Fita prata (3 camadas) + marcas | chapa ACM: núcleo de polímero + alumínio em cima e embaixo; as marcas **correm** com a linha |
| Dois discos (topo/fundo) | bobinas de alumínio laminando as faces |
| Par de rolos | rolo de compressão (prensa as 3 camadas) |
| Caixa azul com ventiladores | esteira de resfriamento; os cones de ar **sopram** na fita |
| Roda medidora | encoder — conta a metragem |
| Moldura + lâmina | guilhotina — a lâmina **desce e corta** a cada corte publicado |
| Trilho + garra | pick&place — pega a peça cortada e **empilha** no pallet |
| Painel direito | replica os dados da IHM (operação + zonas + laminação/corte) + tendência |

A velocidade das marcas/rolos e a cadência de corte são proporcionais à **velocidade da linha**
e à **metragem** publicadas pelo CLP.

## Modelo (mock)
Números **plausíveis, não calibrados**, escolhidos para bater com a foto da IHM:

- **Térmica das zonas** — 1ª ordem por banda: `pv += (sp - pv)·k·dt`. Perfil crescente
  165 → 215 °C (alimentação → tidey), tidey 220 °C, transição 210 °C.
- **Acionamento** — a rosca ramps a 60 RPM. `corrente ≈ 25 + 2,9·RPM·(0,7 + 0,3·carga)` →
  ~200 A a plena carga (foto: 203,8 A). `torque ∝ carga`, `vazão ≈ 4,2·RPM` → ~250 kg/h.
- **Pressão de tidey** acompanha a vazão (material comprimido contra a matriz plana) → ~150 bar.
- **Linha ACM** — velocidade 6 m/min; a metragem acumula (`vel·dt/60`) e a guilhotina corta a
  cada `CORTE_LEN = 3 m`, incrementando o contador de peças. A metragem total **não é
  registrador** (a word estouraria): a API deriva de `cortes·corte_len + metragem_atual`.
- **Produção entra sozinha** quando todas as zonas estão dentro de ±3 °C do SP.

Validado com o pipeline real (headless): partida → aquecimento → produção com corrente 199 A,
rosca 60 RPM, dosador 60 RPM/4,5 A, linha 6 m/min, cortes acumulando e peças empilhando.

## Contrato da API
Base: `http://127.0.0.1:8012`

| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/telemetria` | JSON do estado atual (inclui a lista `zonas[]` com `{pv, sp}`) |
| POST | `/comando/<acao>` | `partida`, `parar`, `dosador`, `degasagem`, `limpeza`, `zerar` → escreve D100 |

`modo`: 0=parado · 1=aquecendo · 2=produzindo · 3=limpeza.
`etapa`: 0 parado · 1 aquecendo · 2 perfil pronto · 3 produzindo · 4 limpeza · 5 resfriando.

## Mapa Modbus
Ver o cabeçalho de `../clp/mock_clp_extrusora.py` e `../cadastro_mes.sql`. Resumo: `D(n)` →
holding register `n` direto, words 16 bits **sem sinal** escaladas (o MES aplica `nu_divisor`).
Zonas em `D30..D37` (PV) e `D40..D47` (SP); tidey/transição em `D50..D53`; laminação/corte em
`D60..D67`; comando em `D100`.

## Próximos passos
- Perfis de temperatura e comprimento de corte configuráveis por receita (hoje são fixos no mock).
- Injeção de adesivo entre as camadas (existe na máquina real; omitida na demonstração).
- Documentar as funcionalidades da ladder quando houver acesso ao CLP.
- Quando houver CLP físico: trocar o IP/porta no cadastro do MES — nada mais muda.
