// Estados de saúde de uma peça e como cada um aparece na cena.
export const STATUS = {
  ok:    { rotulo: "Normal",  cor: "#34d399", ordem: 0 },
  warn:  { rotulo: "Atenção", cor: "#fbbf24", ordem: 1 },
  fault: { rotulo: "Falha",   cor: "#f87171", ordem: 2 },
};

export const corStatus = (s) => (STATUS[s] || STATUS.ok).cor;

/** O pior de vários status (fault > warn > ok). */
export function piorStatus(lista) {
  let pior = "ok";
  for (const s of lista) if ((STATUS[s]?.ordem ?? 0) > STATUS[pior].ordem) pior = s;
  return pior;
}

/** Pulso 0..1 com frequência dependente da gravidade (falha pulsa mais rápido). */
export function pulso(status, t) {
  if (status === "fault") return 0.5 + 0.5 * Math.sin(t * 9);
  if (status === "warn") return 0.5 + 0.5 * Math.sin(t * 4);
  return 0;
}

/** Limita v em [a, b]. */
export const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
