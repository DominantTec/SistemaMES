// Wrapper fino sobre fetch — injeta o token de sessão e centraliza o que fazer
// num 401 (mesmo formato de base URL já usado em ModulesContext/Sidebar).
const DEFAULT_API = `http://${window.location.hostname}:8000`;
export const API_BASE = import.meta.env.VITE_API_BASE || DEFAULT_API;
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
