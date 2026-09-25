import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { API_BASE } from "../services/api";
import { getBranding } from "../services/branding";
import "./Login.css";

export default function Login() {
  const { usuario, login } = useAuth();
  const navigate = useNavigate();
  const branding = getBranding();

  const [precisaConfiguracao, setPrecisaConfiguracao] = useState(null); // null = carregando
  const [txName, setTxName] = useState("");
  const [senha, setSenha] = useState("");
  const [erro, setErro] = useState("");
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (usuario) navigate("/", { replace: true });
  }, [usuario, navigate]);

  useEffect(() => {
    fetch(`${API_BASE}/api/auth/instalacao`)
      .then((r) => r.json())
      .then((d) => setPrecisaConfiguracao(d.precisa_configuracao))
      .catch(() => setPrecisaConfiguracao(false));
  }, []);

  async function handleSubmit(e) {
    e.preventDefault();
    setErro("");
    setEnviando(true);
    try {
      if (precisaConfiguracao) {
        const res = await fetch(`${API_BASE}/api/auth/registrar`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tx_name: txName, senha }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || "Não foi possível criar a conta.");
        }
      }
      await login(txName, senha);
      navigate("/", { replace: true });
    } catch (err) {
      setErro(err.message);
    } finally {
      setEnviando(false);
    }
  }

  if (precisaConfiguracao === null) return null; // evita flash do formulário errado

  return (
    <div className="login-page">
      <form className="login-card" onSubmit={handleSubmit}>
        {branding.logoUrl
          ? <img className="login-logo-img" src={branding.logoUrl} alt={branding.nome} />
          : <div className="login-logo">{branding.icone}</div>}
        <h1 className="login-title">{branding.nome}</h1>

        {precisaConfiguracao ? (
          <p className="login-sub">
            Primeira vez aqui — crie a conta de gestor. Ela terá acesso completo ao sistema.
          </p>
        ) : (
          <p className="login-sub">Entre com seu usuário e senha.</p>
        )}

        <label className="login-label">
          Usuário
          <input
            className="login-input"
            value={txName}
            onChange={(e) => setTxName(e.target.value)}
            autoFocus
            required
          />
        </label>

        <label className="login-label">
          Senha
          <input
            className="login-input"
            type="password"
            value={senha}
            onChange={(e) => setSenha(e.target.value)}
            required
          />
        </label>

        {erro && <div className="login-erro">{erro}</div>}

        <button className="login-btn" type="submit" disabled={enviando}>
          {enviando ? "Aguarde..." : precisaConfiguracao ? "Criar conta de gestor" : "Entrar"}
        </button>
      </form>
    </div>
  );
}
