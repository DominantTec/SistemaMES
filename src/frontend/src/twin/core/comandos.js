// Chamadas de comando do twin ao backend (que escreve no CLP via Coletor).
import { apiFetch } from "../../services/api";

async function post(caminho, corpo) {
  const r = await apiFetch(caminho, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || `erro ${r.status}`);
  return d;
}

export const enviarComando = (machineId, acao, arg) => post(`/api/twin/${machineId}/comando`, { acao, arg });
export const aplicarCenario = (machineId, { rpmPct, offsetC, offsetFerC = 0, alimPct = 100 }) =>
  post(`/api/twin/${machineId}/aplicar`, {
    rpm_pct: rpmPct, offset_c: offsetC, offset_ferramenta_c: offsetFerC, alimentacao_pct: alimPct,
  });
