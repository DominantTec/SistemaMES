// Default de dev/build — em produção (nginx), docker-entrypoint.sh (Fase 7)
// sobrescreve este arquivo com os valores reais da instalação, a partir de
// BRANDING_NOME/BRANDING_ICONE. Mantém os mesmos defaults de services/branding.js
// pra não ter 404 em `npm run dev`.
window.__BRANDING__ = {
  nome: "PCP Monitor",
  icone: "📈",
};
