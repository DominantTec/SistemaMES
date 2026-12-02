import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { API_BASE } from "../services/api";
import { getBranding } from "../services/branding";
import Marca from "../components/Marca";
import "./Login.css";

export default function Login() {
  const { usuario, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const destino = location.state?.from?.pathname ?? "/";
  const branding = getBranding();

  const [precisaConfiguracao, setPrecisaConfiguracao] = useState(null); // null = carregando
  const [txName, setTxName] = useState("");
  const [senha, setSenha] = useState("");
  const [erro, setErro] = useState("");
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (usuario) navigate(destino, { replace: true });
  }, [usuario, navigate, destino]);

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
      // O login fixo "desenvolvedor" entra direto, mesmo antes de existir o primeiro gestor.
      const ehDesenvolvedor = txName.trim().toLowerCase() === "desenvolvedor";
      if (precisaConfiguracao && !ehDesenvolvedor) {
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
      navigate(destino, { replace: true });
    } catch (err) {
      setErro(err.message);
    } finally {
      setEnviando(false);
    }
  }

  if (precisaConfiguracao === null) return null; // evita flash do formulário errado

  return (
    <div className="login-page">
      <div className="login-grade" aria-hidden="true" />
      <div className="login-scan" aria-hidden="true" />

      <section className="login-hero" aria-hidden="true">
        <Marca tamanho={40} className="login-marca" />
        <h2 className="login-lema"><span className="l1">Do pedido ao chão de fábrica,</span><br /><span>em um só painel.</span></h2>
        <ul className="login-pontos">
          <li><b>01</b> Máquinas e linhas em tempo real</li>
          <li><b>02</b> Planejamento, estoque e ordens</li>
          <li><b>03</b> Agentes de IA sobre a sua produção</li>
        </ul>
        <div className="login-rodape">{branding.nome} · sistema de execução da manufatura</div>
      </section>

      <form className="login-card" onSubmit={handleSubmit}>
        <span className="login-tick tl" /><span className="login-tick tr" /><span className="login-tick bl" /><span className="login-tick br" />
        <div className="login-tag">{precisaConfiguracao ? "// primeiro acesso" : "// acesso restrito"}</div>
        <h1 className="login-title">{precisaConfiguracao ? "Criar conta de gestor" : "Entrar"}</h1>

        {precisaConfiguracao ? (
          <p className="login-sub">
            Primeira vez aqui — crie a conta de gestor. Ela terá acesso completo ao sistema.
          </p>
        ) : (
          <p className="login-sub">Use seu usuário e senha para acessar o painel.</p>
        )}

        <label className="login-label">
          Usuário
          <input
            className="login-input"
            value={txName}
            onChange={(e) => setTxName(e.target.value)}
            autoComplete="username"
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
            autoComplete={precisaConfiguracao ? "new-password" : "current-password"}
            required
          />
        </label>

        {erro && <div className="login-erro" role="alert">{erro}</div>}

        <button className="login-btn" type="submit" disabled={enviando}>
          {enviando ? "Aguarde..." : precisaConfiguracao ? "Criar conta de gestor" : "Entrar"}
        </button>
      </form>
    </div>
  );
}
