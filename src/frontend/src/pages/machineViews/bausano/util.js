// Helpers compartilhados pelos componentes da tela da Extrusora Bausano.

export function fmt(v, dec = 1) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("pt-BR", {
    minimumFractionDigits: dec, maximumFractionDigits: dec,
  });
}

export function fmtDT(iso) {
  if (!iso) return "—";
  try { return new Date(iso).toLocaleString("pt-BR"); } catch { return iso; }
}

export function fmtHora(iso) {
  if (!iso) return "—";
  try { return new Date(iso).toLocaleTimeString("pt-BR"); } catch { return iso; }
}

export function fmtDur(s) {
  if (s === null || s === undefined || isNaN(s)) return "em andamento";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60), r = Math.round(s % 60);
  return `${m}min ${r}s`;
}

export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));

// Cor por fração da capacidade: verde até 85 %, âmbar até 100 %, vermelho acima.
export function corPorFracao(f) {
  if (f >= 1) return "var(--danger)";
  if (f >= 0.85) return "var(--signal)";
  return "var(--live)";
}
