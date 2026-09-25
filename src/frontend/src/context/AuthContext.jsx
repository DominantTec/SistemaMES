import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch, getToken, setToken, setUnauthorizedHandler } from "../services/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [usuario, setUsuario] = useState(null);
  const [loading, setLoading] = useState(true);

  const carregarUsuario = useCallback(async () => {
    if (!getToken()) {
      setUsuario(null);
      setLoading(false);
      return;
    }
    try {
      const res = await apiFetch("/api/auth/me");
      setUsuario(res.ok ? await res.json() : null);
    } catch {
      setUsuario(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // 401 em qualquer chamada (token expirado, senha trocada em outra aba etc.)
    // derruba a sessão local — a próxima renderização protegida manda pro /login.
    setUnauthorizedHandler(() => setUsuario(null));
    carregarUsuario();
  }, [carregarUsuario]);

  async function login(tx_name, senha) {
    const res = await apiFetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tx_name, senha }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Usuário ou senha inválidos.");
    }
    const data = await res.json();
    setToken(data.token);
    setUsuario(data.usuario);
    return data.usuario;
  }

  function logout() {
    setToken(null);
    setUsuario(null);
  }

  // Catálogo de permissões (ex. "ordens:ver", "usuarios:gerenciar") calculado uma
  // vez no backend (Fase 4 — api/modules/registry.py) e devolvido no payload do
  // usuário em /login e /me. O frontend nunca sabe o que é um "módulo" ou um
  // "papel" — só filtra pelo que está em usuario.permissoes.
  function temPermissao(nome) {
    return !!usuario?.permissoes?.includes(nome);
  }

  return (
    <AuthContext.Provider value={{ usuario, loading, login, logout, temPermissao, recarregar: carregarUsuario }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
