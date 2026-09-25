// Fase 7 (onboarding de cliente) — nome/ícone vêm de branding.js, escrito em
// runtime pelo docker-entrypoint.sh a partir de BRANDING_NOME/BRANDING_ICONE
// (uma imagem Docker só, identidade por instalação). Em dev (`npm run dev`),
// branding.js não existe — os defaults abaixo mantêm o comportamento de sempre.
//
// logoUrl/corBrand/corAcento/fonteDisplay/fonteMono são opcionais (null = usa o
// visual padrão de sempre) — permitem uma identidade visual real por cliente
// (logo de verdade em vez de emoji, cores/fontes da marca) sem mexer em CSS por
// instalação; ver applyBranding() em main.jsx.
const DEFAULTS = {
  nome: "PCP Monitor",
  icone: "📈",
  logoUrl: null,
  faviconUrl: null,
  corBrand: null,
  corAcento: null,
  fonteDisplay: null,
  fonteMono: null,
};

export function getBranding() {
  return { ...DEFAULTS, ...(window.__BRANDING__ || {}) };
}

// Aplica as cores/fontes da marca como CSS custom properties em :root e o nome
// no <title> — chamado uma vez no boot (main.jsx), antes do React montar.
export function applyBranding() {
  const b = getBranding();
  const root = document.documentElement.style;
  if (b.corBrand)      root.setProperty("--brand", b.corBrand);
  if (b.corAcento)     root.setProperty("--brand-accent", b.corAcento);
  if (b.fonteDisplay)  root.setProperty("--font-display", b.fonteDisplay);
  if (b.fonteMono)     root.setProperty("--font-mono", b.fonteMono);
  if (b.faviconUrl) {
    const link = document.getElementById("favicon");
    if (link) link.href = b.faviconUrl;
  }
  document.title = b.nome;
}
