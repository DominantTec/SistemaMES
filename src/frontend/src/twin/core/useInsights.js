// Insights preditivos do backend (saúde por peça, tempo até o limite) — atualizados a cada 30 s
// e fundidos ao estado derivado das peças. É a camada "preditiva" do twin em modo ao vivo.
import { useEffect, useState } from "react";
import { apiFetch } from "../../services/api";

const INTERVALO_MS = 30000;

export function useInsights(machineId, ativo) {
  const [insights, setInsights] = useState({ saude: null, previsao: null });

  useEffect(() => {
    if (!ativo) return undefined;
    let vivo = true;
    const buscar = async () => {
      try {
        const [s, p] = await Promise.all([
          apiFetch(`/api/twin/${machineId}/saude`).then((r) => (r.ok ? r.json() : null)),
          apiFetch(`/api/twin/${machineId}/previsao`).then((r) => (r.ok ? r.json() : null)),
        ]);
        if (vivo) setInsights({ saude: s, previsao: p });
      } catch { /* mantém o último resultado */ }
    };
    buscar();
    const t = setInterval(buscar, INTERVALO_MS);
    return () => { vivo = false; clearInterval(t); };
  }, [machineId, ativo]);

  return insights;
}

/** Funde saúde/previsão do backend no estado derivado (não altera o objeto original). */
export function fundirInsights(derived, insights) {
  const { saude, previsao } = insights;
  if (!saude?.pecas && !previsao?.itens) return derived;
  const out = { ...derived };
  for (const [id, h] of Object.entries(saude?.pecas || {})) {
    if (out[id]) out[id] = { ...out[id], saude: h.saude, saudeMetodo: h.metodo, saudeDetalhe: h };
  }
  for (const it of previsao?.itens || []) {
    if (!out[it.id]) continue;
    const info = { ...out[it.id], previsao: it };
    // alerta preditivo: tendência de alta que alcança o limite em breve
    if (it.estado === "subindo" && it.minutos_ate_limite != null && it.minutos_ate_limite <= 30 && info.status === "ok") {
      info.status = "warn";
      info.alertaPreditivo = `Atinge o limite em ~${Math.max(1, Math.round(it.minutos_ate_limite))} min`;
    }
    out[it.id] = info;
  }
  return out;
}
