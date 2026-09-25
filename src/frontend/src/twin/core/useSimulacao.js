// Busca o cenário (what-if) no backend: debounce de 350 ms e cancelamento da requisição
// anterior quando os controles mudam. O resultado vai para o store (`previsao`).
import { useEffect, useState } from "react";
import { apiFetch } from "../../services/api";
import { useTwin } from "./store";

export function useSimulacao(machineId, manifest, ativo) {
  const cenario = useTwin((s) => s.cenario);
  const setPrevisao = useTwin((s) => s.setPrevisao);
  const [estado, setEstado] = useState({ carregando: false, erro: null });

  useEffect(() => {
    if (!ativo) return undefined;
    const ctl = new AbortController();
    const t = setTimeout(async () => {
      setEstado({ carregando: true, erro: null });
      try {
        const r = await apiFetch(manifest.simulacao.endpoints.simular(machineId), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(manifest.simulacao.toBody(cenario)), signal: ctl.signal,
        });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `erro ${r.status}`);
        setPrevisao(await r.json());
        setEstado({ carregando: false, erro: null });
      } catch (e) {
        if (e.name !== "AbortError") setEstado({ carregando: false, erro: String(e.message || e) });
      }
    }, 350);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [machineId, manifest, ativo, cenario, setPrevisao]);

  return estado;
}
