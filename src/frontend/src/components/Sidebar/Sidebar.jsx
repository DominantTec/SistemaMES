import { useEffect, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { apiFetch } from "../../services/api";
import { getBranding } from "../../services/branding";
import "./Sidebar.css";

export default function Sidebar() {
  const { usuario, logout, temPermissao } = useAuth();
  const branding = getBranding();
  const hasOp      = temPermissao("ordens:ver");
  const hasAlertas = temPermissao("alertas:ver");
  const hasOs      = temPermissao("manutencao:ver");
  const navigate = useNavigate();

  const [linhas,       setLinhas]       = useState([]);
  const [turno,        setTurno]        = useState(null);
  const [alertasBadge, setAlertasBadge] = useState(0);
  const [acoesIa, setAcoesIa] = useState(0);
  const modulosNovos = [
    ["/planejamento", "pcp:ver", "🗓", "Planejamento (PCP)"], ["/vendas", "comercial:ver", "🧾", "Pedidos de venda"], ["/compras", "suprimentos:ver", "🛒", "Compras"],
    ["/estoque", "estoque:ver", "📦", "Estoque"], ["/financeiro", "financeiro:ver", "💰", "Financeiro e Custos"], ["/qualidade", "qualidade:ver", "✅", "Qualidade"], ["/ativos", "ativos:ver", "🛠", "Ativos e Preventivas"], ["/pessoas", "pessoas:ver", "👥", "Pessoas e Equipes"], ["/fiscal", "fiscal:ver", "🧮", "Notas Fiscais"], ["/relatorios", "relatorios:ver", "📑", "Relatórios"], ["/integracoes", "integracoes:ver", "🔌", "Integrações"], ["/cadastros", "cadastros:ver", "🗂", "Cadastros"], ["/ia", "ia:ver", "✨", "Inteligência Artificial"],
  ].filter(([, perm]) => temPermissao(perm));
  const temIa = temPermissao("ia:ver");

  useEffect(() => {
    apiFetch("/api/lines")
      .then((r) => r.json())
      .then(setLinhas)
      .catch(() => {});
  }, []);

  useEffect(() => {
    function fetchTurno() {
      apiFetch("/api/config/turno/atual")
        .then((r) => r.json())
        .then(setTurno)
        .catch(() => {});
    }
    fetchTurno();
    const id = setInterval(fetchTurno, 30_000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (!hasAlertas) return;
    function fetchAlertStats() {
      apiFetch("/api/alertas/stats")
        .then((r) => r.json())
        .then((d) => setAlertasBadge(d.nao_reconhecidos ?? 0))
        .catch(() => {});
    }
    fetchAlertStats();
    const id = setInterval(fetchAlertStats, 15_000);
    return () => clearInterval(id);
  }, [hasAlertas]);

  useEffect(() => {
    if (!temIa) return;
    const buscar = () => apiFetch("/api/ia/acoes?status=proposta&limit=100").then((r) => (r.ok ? r.json() : [])).then((d) => setAcoesIa(Array.isArray(d) ? d.length : 0)).catch(() => {});
    buscar();
    const id = setInterval(buscar, 30_000);
    return () => clearInterval(id);
  }, [temIa]);

  function handleLogout() {
    logout();
    navigate("/login", { replace: true });
  }

  const emTurno          = turno && turno.nome !== "-";
  const aguardandoInicio = turno && turno.status === "aguardando_inicio";
  const progresso        = turno ? turno.progresso_pct : 0;
  const barColor         = aguardandoInicio ? "#f59e0b"
                         : progresso < 40   ? "#22c55e"
                         : progresso < 75   ? "#f59e0b"
                         : "#ef4444";

  return (
    <aside className="sidebar">
      <div className="sb-header">
        {branding.logoUrl
          ? <img className="sb-logo-img" src={branding.logoUrl} alt={branding.nome} />
          : <div className="sb-logo">{branding.icone}</div>}
        <div className="sb-title">{branding.nome}</div>
      </div>

      <nav className="sb-nav">
        <NavLink
          to="/"
          end
          className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
        >
          <span className="sb-ico">▦</span>
          <span>Visão Geral</span>
        </NavLink>

        {hasOp && (
          <NavLink
            to="/ordens"
            className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
          >
            <span className="sb-ico">≡</span>
            <span>Ordens de Produção</span>
          </NavLink>
        )}

        <NavLink
          to="/historico"
          className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
        >
          <span className="sb-ico">📊</span>
          <span>Histórico</span>
        </NavLink>

        {hasAlertas && (
          <NavLink
            to="/alertas"
            className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
          >
            <span className="sb-ico">🔔</span>
            <span>Alertas</span>
            {alertasBadge > 0 && (
              <span className="sb-badge">{alertasBadge > 99 ? "99+" : alertasBadge}</span>
            )}
          </NavLink>
        )}

        {hasOs && (
          <NavLink
            to="/manutencao"
            className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
          >
            <span className="sb-ico">🔧</span>
            <span>Manutenção / OS</span>
          </NavLink>
        )}

        <a
          href="/painel-tv"
          target="_blank"
          rel="noopener noreferrer"
          className="sb-item"
        >
          <span className="sb-ico">📺</span>
          <span>Painel TV</span>
        </a>
      </nav>

      {modulosNovos.length > 0 && (
        <div className="sb-section">
          <div className="sb-section-title">PLANEJAMENTO E GESTÃO</div>
          {modulosNovos.map(([to, , ico, rotulo]) => (
            <NavLink key={to} to={to} className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}>
              <span className="sb-ico">{ico}</span>
              <span>{rotulo}</span>
              {to === "/ia" && acoesIa > 0 && <span className="sb-badge">{acoesIa}</span>}
            </NavLink>
          ))}
        </div>
      )}

      <div className="sb-section">
        <div className="sb-section-title">GESTÃO</div>
        <NavLink
          to="/configuracoes"
          className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
        >
          <span className="sb-ico">⚙</span>
          <span>Configurações</span>
        </NavLink>
        {temPermissao("usuarios:ver") && (
          <NavLink
            to="/usuarios"
            className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}
          >
            <span className="sb-ico">👤</span>
            <span>Usuários</span>
          </NavLink>
        )}
      </div>

      <div className="sb-section">
        <div className="sb-section-title">LINHAS DE PRODUÇÃO</div>
        {linhas.map((l) => (
          <NavLink
            key={l.id}
            to={`/linha/${l.id}`}
            className={({ isActive }) => "sb-line" + (isActive ? " active" : "")}
          >
            <span className="dot" />
            {l.nome}
          </NavLink>
        ))}
      </div>

      <div className="sb-spacer" />

      <div className="sb-card">
        {emTurno && !aguardandoInicio ? (
          <>
            <div className="sb-card-title">
              Turno Atual: <strong>{turno.nome}</strong>
            </div>
            <div className="sb-card-sub">Encerra em {turno.encerra_em}</div>
          </>
        ) : emTurno && aguardandoInicio ? (
          <>
            <div className="sb-card-title" style={{ color: "#f59e0b" }}>
              Aguardando início: <strong>{turno.nome}</strong>
            </div>
            <div className="sb-card-sub">Iniciar em Configurações → Turnos</div>
          </>
        ) : (
          <>
            <div className="sb-card-title">Turno Atual</div>
            <div className="sb-card-sub">Nenhum turno ativo</div>
          </>
        )}
        <div className="progress">
          <div className="progress-bar" style={{ width: `${progresso}%`, background: barColor }} />
        </div>
      </div>

      {usuario && (
        <div className="sb-user">
          <div className="sb-user-info">
            <div className="sb-user-nome">{usuario.tx_name}</div>
            <div className="sb-user-papel">{usuario.tx_role}</div>
          </div>
          <button className="sb-logout" onClick={handleLogout} title="Sair">⏻</button>
        </div>
      )}
    </aside>
  );
}
