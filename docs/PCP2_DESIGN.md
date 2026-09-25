# PCP — identidade visual (industrial)

Mescla das marcas **Dominant** (navy + azul elétrico, "placa de circuito") e **Automatic** (painel de controle: carbono, âmbar-sinal, teal de telemetria, monoespaçada).

**Estrutura:** moldura escura (sidebar + topbar, navy-carbono) + mesa de trabalho clara (painéis brancos de borda fina). Tabelas densas ficam legíveis por turnos inteiros sem perder a linguagem de HMI.

## Semântica de cor (igual a um HMI real)
| Cor | Token | Uso |
|---|---|---|
| Azul royal `#1E40D8` / elétrico `#29ABF2` | `--brand` / `--brand-accent` | ação, seleção, foco, links |
| Âmbar `#F5B700` | `--signal` | atenção, item ativo do menu, avisos |
| Teal `#14B892` | `--live` | rodando / OK / "ao vivo" |
| Vermelho `#D92D3A` | `--danger` | falha, parada |

## Tipografia (auto-hospedada via `@fontsource`, funciona offline no chão de fábrica)
- **Space Grotesk** — títulos (`--font-display`)
- **IBM Plex Sans** — corpo (`--font-body`)
- **IBM Plex Mono** — números, rótulos, telemetria (`--font-mono`), sempre com algarismos tabulares

## Onde mexer
- Tokens: `src/frontend/src/styles/globals.css` (`--shell-*` moldura, `--bg/--card/--line` mesa, `--brand*`, `--signal`, `--live`, `--danger`)
- Kit de UI (`Page/Card/Kpi/Badge/Tabs/Modal/...`): `features/ui/ui.css`
- Shell: `components/Sidebar`, `components/Topbar`, `layouts/AppLayout`
- Marca padrão (SVG): `components/Marca.jsx`; por instalação vale `BRANDING_LOGO/COR_BRAND/COR_ACENTO/FONTE_*` (docker-entrypoint.sh) — a Dominant continua sobrescrevendo cores/fontes.
- Emoji de telas antigas viram ícones de linha via `components/Glifo.jsx` (mapa emoji → lucide).

## Regras
- Cor só onde há significado; nada de gradiente decorativo nas telas de trabalho.
- Cantos: 4px elementos, 8px painéis. Sombras mínimas (borda de 1px em vez de sombra).
- Rótulos de dado em mono maiúscula; valor em mono tabular.
- Foco visível sempre (anel azul elétrico); respeita `prefers-reduced-motion`.
- Telas de TV (`/painel-tv`, `/painel`, `/painel-mes`) mantêm o visual próprio (tema escuro de sala).
