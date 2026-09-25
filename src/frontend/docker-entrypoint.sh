#!/bin/sh
set -eu

# Fase 7 (onboarding de cliente) — a imagem é a mesma pra todo cliente; só o que
# o docker-compose/.env passa de env var muda o branding. Escreve um branding.js
# estático ANTES do nginx subir, servido junto do resto do build (ver index.html,
# que carrega isto antes do app React montar). Mesmo princípio do branding.js do
# sistema de lojas.
#
# jsval: emite "valor" (string JS) se a env var estiver setada, senão null —
# evita crase/aspas quebrando o branding.js quando o cliente não usa aquele campo.
jsval() {
  if [ -n "${1:-}" ]; then printf '"%s"' "$1"; else printf 'null'; fi
}

cat > /usr/share/nginx/html/branding.js <<EOF
window.__BRANDING__ = {
  nome: "${BRANDING_NOME:-PCP Monitor}",
  icone: "${BRANDING_ICONE:-📈}",
  logoUrl: $(jsval "${BRANDING_LOGO:-}"),
  faviconUrl: $(jsval "${BRANDING_FAVICON:-}"),
  corBrand: $(jsval "${BRANDING_COR_BRAND:-}"),
  corAcento: $(jsval "${BRANDING_COR_ACENTO:-}"),
  fonteDisplay: $(jsval "${BRANDING_FONTE_DISPLAY:-}"),
  fonteMono: $(jsval "${BRANDING_FONTE_MONO:-}")
};
EOF

exec nginx -g 'daemon off;'
