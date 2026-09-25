// Suavização de frames de telemetria.
//
// O PCP entrega dados a cada ~2 s; a cena roda a 60 fps. Em vez de trocar valores em degrau,
// mantemos um frame "suavizado" que persegue o frame-alvo com amortecimento exponencial.
// A atualização é IN-PLACE (sem alocar objetos por quadro) e genérica: qualquer número,
// array ou objeto aninhado do frame é suavizado; booleanos/strings são copiados direto.

export function smoothInto(dst, src, k) {
  if (Array.isArray(src)) {
    if (!Array.isArray(dst)) return src.map((v) => smoothInto(undefined, v, 1));
    dst.length = src.length;
    for (let i = 0; i < src.length; i++) dst[i] = smoothInto(dst[i], src[i], k);
    return dst;
  }
  if (src && typeof src === "object") {
    const out = dst && typeof dst === "object" && !Array.isArray(dst) ? dst : {};
    for (const key in src) out[key] = smoothInto(out[key], src[key], k);
    return out;
  }
  if (typeof src === "number") {
    return typeof dst === "number" ? dst + (src - dst) * k : src;
  }
  return src;
}

/** Fator de amortecimento independente de FPS. `taxa` ~ 1/tempo-de-resposta em segundos. */
export function fatorDamp(taxa, dt) {
  return 1 - Math.exp(-taxa * dt);
}

export function damp(atual, alvo, taxa, dt) {
  return atual + (alvo - atual) * fatorDamp(taxa, dt);
}

/** Último frame com `t` ≤ instante (frames vêm ordenados por t). */
export function frameEm(frames, t) {
  if (!frames?.length) return null;
  let lo = 0, hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (frames[mid].t <= t) lo = mid; else hi = mid - 1;
  }
  return frames[lo];
}

export function fmtTempo(seg) {
  if (!seg || seg < 1) return "agora";
  if (seg < 90) return `+${Math.round(seg)} s`;
  const m = seg / 60;
  return m < 100 ? `+${m.toFixed(m < 10 ? 1 : 0).replace(".", ",")} min` : `+${Math.floor(m / 60)} h ${Math.round(m % 60)} min`;
}
