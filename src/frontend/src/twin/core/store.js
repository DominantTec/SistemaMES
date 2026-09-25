// Estado de UI do twin (seleção, hover, modo, cursor de tempo). Só estado de interface —
// a telemetria vive em useLiveMachine / contexto de frame, não aqui.
import { create } from "zustand";

export const CENARIO_PADRAO = {
  rpmPct: 100,        // % da rotação nominal das roscas
  offsetC: 0,         // °C somados ao setpoint de todas as zonas
  motoresAtivos: null, // null = todos
  horizonteMin: 30,
  partida: false,      // simular como se a máquina fosse ligada agora
};

export const useTwin = create((set) => ({
  selectedId: null,
  hoveredId: null,
  explode: false,
  presentation: false,
  painelPecas: false,
  vista: 0,                // contador: cada "Reiniciar vista" reposiciona a câmera

  mode: "vivo",            // "vivo" | "simulacao"
  cenario: { ...CENARIO_PADRAO },
  previsao: null,          // resposta de /simular (frames futuros) — ver ui/Simulacao.jsx
  cursor: 0,               // instante (s) do cenário exibido na cena; 0 = agora

  select: (id) => set((s) => ({ selectedId: s.selectedId === id ? null : id })),
  clearSelection: () => set({ selectedId: null }),
  hover: (id) => set({ hoveredId: id }),
  toggleExplode: () => set((s) => ({ explode: !s.explode })),
  togglePresentation: () => set((s) => ({ presentation: !s.presentation })),
  togglePainelPecas: () => set((s) => ({ painelPecas: !s.painelPecas })),

  setMode: (mode) => set({ mode, cursor: 0, selectedId: null }),
  setCenario: (patch) => set((s) => ({ cenario: { ...s.cenario, ...patch } })),
  resetCenario: () => set({ cenario: { ...CENARIO_PADRAO }, previsao: null, cursor: 0 }),
  setPrevisao: (previsao) => set({ previsao }),
  setCursor: (cursor) => set({ cursor }),

  reset: () => set((s) => ({ selectedId: null, hoveredId: null, explode: false, vista: s.vista + 1 })),
}));
