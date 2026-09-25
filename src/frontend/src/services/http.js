// Cliente JSON dos módulos novos (PCP 2.0): parseia a resposta, transforma erro HTTP em Error(detail)
// e expõe o hook `useApi` (carregar + recarregar) — as telas não repetem fetch/loading/erro.
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "./api";

export class ApiError extends Error {
  constructor(status, message, detalhes) {
    super(message);
    this.status = status;
    this.detalhes = detalhes;
  }
}

export async function api(path, { method = "GET", body, params } = {}) {
  let url = path;
  if (params) {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""));
    if ([...qs].length) url += (path.includes("?") ? "&" : "?") + qs.toString();
  }
  const res = await apiFetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const txt = await res.text();
  let dados = null;
  try { dados = txt ? JSON.parse(txt) : null; } catch { dados = txt; }
  if (!res.ok) {
    let msg = dados?.detail ?? `Erro ${res.status}`;
    if (Array.isArray(msg)) msg = msg.map((e) => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`).join("; ");
    throw new ApiError(res.status, msg, dados?.detalhes);
  }
  return dados;
}

export function useApi(path, params, { enabled = true } = {}) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState(null);
  const chave = JSON.stringify([path, params]);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const carregar = useCallback(async () => {
    if (!enabled || !path) return;
    setLoading(true);
    try {
      const d = await api(path, { params });
      if (alive.current) { setData(d); setError(null); }
    } catch (e) {
      if (alive.current) setError(e.message);
    } finally {
      if (alive.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chave, enabled]);

  useEffect(() => { carregar(); }, [carregar]);
  return { data, loading, error, reload: carregar };
}

export const fmt = {
  num: (v, casas = 2) => (v === null || v === undefined || v === "" ? "—" : Number(v).toLocaleString("pt-BR", { maximumFractionDigits: casas })),
  moeda: (v) => (v === null || v === undefined ? "—" : Number(v).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })),
  data: (v) => (v ? new Date(v.length === 10 ? v + "T12:00:00" : v).toLocaleDateString("pt-BR") : "—"),
  dataHora: (v) => (v ? new Date(v).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—"),
  pct: (v) => (v === null || v === undefined ? "—" : `${Number(v).toLocaleString("pt-BR", { maximumFractionDigits: 0 })}%`),
};
