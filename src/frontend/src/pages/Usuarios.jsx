import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { apiFetch } from "../services/api";
import "./Usuarios.css";

const PERFIS = ["operador", "supervisor", "gestor"];

export default function Usuarios() {
  const { temPermissao } = useAuth();
  const [usuarios, setUsuarios] = useState([]);
  const [txName, setTxName] = useState("");
  const [senha, setSenha] = useState("");
  const [perfil, setPerfil] = useState("operador");
  const [erro, setErro] = useState("");
  const [enviando, setEnviando] = useState(false);

  function carregar() {
    apiFetch("/api/auth/usuarios")
      .then((r) => (r.ok ? r.json() : []))
      .then(setUsuarios)
      .catch(() => {});
  }

  useEffect(carregar, []);

  // Proteção real é no backend (exige_permissao("usuarios:ver"/"usuarios:gerenciar")
  // em cada rota de /auth) — isto só evita a tela aparecer pra quem não vai
  // conseguir usá-la.
  if (!temPermissao("usuarios:ver")) return <Navigate to="/" replace />;

  async function handleSubmit(e) {
    e.preventDefault();
    setErro("");
    setEnviando(true);
    try {
      const res = await apiFetch("/api/auth/registrar-usuario", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tx_name: txName, senha, tx_role: perfil }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Não foi possível criar o usuário.");
      }
      setTxName("");
      setSenha("");
      setPerfil("operador");
      carregar();
    } catch (err) {
      setErro(err.message);
    } finally {
      setEnviando(false);
    }
  }

  return (
    <div className="usuarios-page">
      <h1>Usuários</h1>

      <table className="usuarios-table">
        <thead>
          <tr>
            <th>Usuário</th>
            <th>Perfil</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {usuarios.map((u) => (
            <tr key={u.id_users}>
              <td>{u.tx_name}</td>
              <td>{u.tx_role}</td>
              <td>{u.bl_ativo ? "ativo" : "desativado"}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <form className="usuarios-form" onSubmit={handleSubmit}>
        <h2>Novo usuário</h2>
        <label>
          Usuário
          <input value={txName} onChange={(e) => setTxName(e.target.value)} required />
        </label>
        <label>
          Senha
          <input type="password" value={senha} onChange={(e) => setSenha(e.target.value)} required />
        </label>
        <label>
          Perfil
          <select value={perfil} onChange={(e) => setPerfil(e.target.value)}>
            {PERFIS.map((p) => (
              <option key={p} value={p}>{p}</option>
            ))}
          </select>
        </label>
        {erro && <div className="usuarios-erro">{erro}</div>}
        <button type="submit" disabled={enviando}>
          {enviando ? "Aguarde..." : "Criar usuário"}
        </button>
      </form>
    </div>
  );
}
