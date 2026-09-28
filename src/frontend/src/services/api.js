// Wrapper fino sobre fetch — injeta o token de sessão e centraliza o que fazer
// num 401 (mesmo formato de base URL já usado em ModulesContext/Sidebar).
//
// Sem VITE_API_BASE (dev padrão), usa caminho relativo: o próprio Vite dev
// server repassa /api e /ws pra localhost:8000 (ver vite.config.js). Isso
// evita que o navegador precise falar direto com a porta 8000 — necessário
// pra acessar de outro aparelho na rede (celular), onde só a porta do Vite
// costuma estar alcançável (firewall/roteador bloqueiam a porta da API direto).
export const API_BASE = import.meta.env.VITE_API_BASE || "";
export const WS_BASE = API_BASE.replace(/^http/, "ws");

const TOKEN_KEY = "pcp_token";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

// Mesma assinatura de fetch (devolve a Response crua, sem parsear JSON) — troca
// mecânica nas páginas: fetch(`${API_BASE}/x`) vira apiFetch('/x').
export async function apiFetch(path, opts = {}) {
  const token = getToken();
  const headers = { ...(opts.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${API_BASE}${path}`, { ...opts, headers });

  if (res.status === 401) {
    setToken(null);
    onUnauthorized();
  }
  return res;
}

// Endpoints protegidos exigem ?token= na URL do WebSocket — o handshake nativo do
// browser não manda header custom. Painéis de TV (overview) não usam isto: o WS
// deles continua público, sem token.
export function wsUrl(path) {
  const token = getToken();
  if (!token) return `${WS_BASE}${path}`;
  const sep = path.includes("?") ? "&" : "?";
  return `${WS_BASE}${path}${sep}token=${encodeURIComponent(token)}`;
}
