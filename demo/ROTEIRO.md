# Roteiro da demonstração (≈ 10 minutos)

Máquina virtual: **Extrusora Bausano** (18 zonas de temperatura, 4 motores, pressão, força, 2 alarmes
físicos). É um CLP simulado que fala **Modbus TCP de verdade** — o mesmo protocolo e o mesmo caminho de
dados que um CLP físico usaria.

## Antes de sair (na sua mesa)

- [ ] Notebook carregado e na tomada. Docker Desktop **aberto e verde**.
- [ ] Rodar `demo\iniciar_demo.ps1` **uma vez** e ver as 3 telas abrirem (garante que tudo está baixado/construído).
- [ ] Fazer o login no MES (`http://localhost:3001`, usuário **Bruno**) e deixar o navegador lembrando a senha.
- [ ] Dar a *Partida* no twin, esperar entrar em produção, testar *Forçar aviso* e *Reset alarmes*.
- [ ] Rodar `demo\parar_demo.ps1` (não apaga nada). Levar o notebook — **não depende de internet**.

## Chegando no cliente (2 minutos, antes de todo mundo sentar)

```powershell
powershell -ExecutionPolicy Bypass -File demo\iniciar_demo.ps1
```
Sobe tudo em ~35 s e abre 3 abas: **MES** (3001), **Twin 3D** (8013) e **Painel de terceiros**.
Se o site abrir sem login, faça login. Deixe a máquina **parada** — a partida é parte da demo.

## Sequência

**1. O problema (30 s)** — "Hoje vocês não veem a máquina em tempo real / os dados ficam presos na IHM."

**2. Twin 3D — a máquina (2 min)** (`localhost:8013`)
- Mostre a máquina parada. Clique **▶ Partida**: as 18 zonas aquecem (~1 min) e ela entra em produção sozinha.
- Enquanto aquece, siga para o passo 3 e volte depois.

**3. MES — o que o gestor vê (3 min)** (`localhost:3001`)
- **Visão Geral**: a Extrusora Bausano mudando de estado sozinha (Parada → Aquecendo → Em Produção).
- Abra a máquina: aba **Tempo Real** (temperaturas por zona, pressão, força, tonelada) e **Relatório de período** (com exportação para Excel).
- Volte ao twin e clique **⚠ Forçar aviso**, depois **⛔ Forçar parada**: mostre o alarme aparecendo no MES em segundos e o registro no relatório. **✓ Reset alarmes** ao final.

**4. O diferencial: os dados são abertos (2 min)** (aba **Painel de terceiros**)
- Esta tela **se explica sozinha**: cada número tem uma legenda em português simples embaixo, e o topo tem uma frase de resumo ("A máquina está: PRODUZINDO. 18 de 18 trechos na meta. Nenhum alarme.").
- Mostre o desenho **"Como o dado chega até esta tela"** (Máquina → Coletor → Esta tela): "Este painel **não é do nosso sistema**. Ele lê a máquina direto do nosso Coletor. Se vocês já têm um ERP ou BI, ele consome exatamente isto — sem trocar nada do que já usam."
- Sem saber o que falar? Clique em **❓ Guia da apresentação** (canto inferior direito): tem a frase-resumo, os 3 pontos, um mini-roteiro, um dicionário e respostas para as perguntas mais comuns.
- Opcional: `http://localhost:8101/docs` mostra que a API é documentada.

**5. Confiabilidade ao vivo (1 min)** — o momento que mais convence:
```powershell
powershell -ExecutionPolicy Bypass -File demo\clp.ps1 parar
```
- Em segundos o painel mostra **CLP OFFLINE**, com os valores marcados como não confiáveis (não inventa dado).
```powershell
powershell -ExecutionPolicy Bypass -File demo\clp.ps1 ligar
```
- Ele reconecta sozinho (até ~30 s). Dê a **Partida** de novo no twin.

**6. Fechamento (30 s)** — "Trocar esta máquina virtual por o CLP de vocês é trocar um endereço IP no cadastro. O restante — tela, API, alarmes, relatórios — já está pronto."

## O que dizer (e o que NÃO dizer)

✅ Pode dizer: "Isto roda com uma máquina **simulada** que usa o mesmo protocolo (Modbus TCP) do CLP real."
✅ "O próximo passo é ligar no CLP de vocês em bancada e validar com os dados reais."
❌ Não diga "já está validado em campo / já rodamos em fábrica" — **ainda não foi validado em hardware real.**

## Se algo der errado

| Sintoma | O que fazer |
|---|---|
| Tela do MES sem dados | `docker ps` — todos `healthy`? Rode `demo\iniciar_demo.ps1` de novo (é seguro repetir). |
| Máquina "parada" no MES mas o twin está produzindo | Espere ~10 s; se persistir, `demo\clp.ps1 parar` e `ligar`. |
| Painel de terceiros diz "reconectando…" | O Coletor caiu: `docker start pcp-coletor-dominant`. |
| Twin sem resposta | `demo\iniciar_demo.ps1` (religa o que estiver parado). |
| Nada funciona | Plano B: mostre o twin 3D (`localhost:8013`) sozinho — ele roda independente do Docker. |

Ao terminar: `demo\parar_demo.ps1`.
