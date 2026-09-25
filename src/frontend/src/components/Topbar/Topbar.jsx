import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { LogOut, Menu } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { apiFetch } from "../../services/api";
import "./Topbar.css";

// [prefixo da rota, seção, título] — usado no "caminho" (breadcrumb) da barra.
const ROTAS = [
  ["/linha", "Operação", "Linha de produção"],
  ["/maquina", "Operação", "Máquina"],
  ["/ordens", "Operação", "Ordens de Produção"],
  ["/historico", "Operação", "Histórico"],
  ["/alertas", "Operação", "Alertas"],
  ["/manutencao", "Operação", "Manutenção / OS"],
  ["/planejamento", "Negócio", "Planejamento (PCP)"],
  ["/vendas", "Negócio", "Pedidos de venda"],
  ["/compras", "Negócio", "Compras"],
  ["/estoque", "Negócio", "Estoque"],
  ["/financeiro", "Negócio", "Financeiro e Custos"],
  ["/qualidade", "Negócio", "Qualidade"],
  ["/ativos", "Negócio", "Ativos e Preventivas"],
  ["/pessoas", "Negócio", "Pessoas e Equipes"],
  ["/fiscal", "Negócio", "Notas Fiscais"],
  ["/relatorios", "Negócio", "Relatórios"],
  ["/integracoes", "Negócio", "Integrações"],
  ["/cadastros", "Negócio", "Cadastros"],
  ["/ia", "Inteligência", "Agentes de IA"],
  ["/configuracoes", "Sistema", "Configurações"],
  ["/usuarios", "Sistema", "Usuários"],
];

function Relogio() {
  const [agora, setAgora] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setAgora(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <time className="tb-relogio" dateTime={agora.toISOString()}>
      <span className="tb-data">{agora.toLocaleDateString("pt-BR")}</span>
      <span className="tb-hora">{agora.toLocaleTimeString("pt-BR")}</span>
    </time>
  );
}

function Turno({ turno }) {
  if (!turno) return null;
  const ativo = turno.nome && turno.nome !== "-";
  const aguardando = turno.status === "aguardando_inicio";
  const pct = Math.min(100, Math.max(0, turno.progresso_pct || 0));
  const tom = aguardando ? "warn" : pct < 75 ? "ok" : "hot";
  return (
    <div className={"tb-turno " + (ativo ? tom : "off")} title={aguardando ? "Iniciar em Configurações → Turnos" : undefined}>
      <div className="tb-turno-txt">
        <span className="tb-rot">Turno</span>
        <strong>{ativo ? turno.nome : "—"}</strong>
        <span className="tb-turno-sub">{!ativo ? "nenhum ativo" : aguardando ? "aguardando início" : `encerra ${turno.encerra_em}`}</span>
      </div>
      <div className="tb-turno-barra" aria-hidden="true"><i style={{ width: `${ativo && !aguardando ? pct : 0}%` }} /></div>
    </div>
  );
}

export default function Topbar({ onMenu }) {
  const { usuario, logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [turno, setTurno] = useState(null);
  const [online, setOnline] = useState(true);

  useEffect(() => {
    const buscar = () => apiFetch("/api/config/turno/atual")
      .then((r) => { setOnline(r.ok); return r.json(); })
      .then(setTurno)
      .catch(() => setOnline(false));
    buscar();
    const id = setInterval(buscar, 30_000);
    return () => clearInterval(id);
  }, []);

  const rota = ROTAS.find(([p]) => pathname === p || pathname.startsWith(p + "/"));
  const [secao, titulo] = rota ? [rota[1], rota[2]] : ["Operação", "Visão Geral"];
  const iniciais = (usuario?.tx_name || "?").split(/\s+/).map((s) => s[0]).slice(0, 2).join("").toUpperCase();

  return (
    <header className="topbar">
      <button className="tb-menu" onClick={onMenu} aria-label="Abrir menu"><Menu size={18} /></button>
      <nav className="tb-caminho" aria-label="Você está em">
        <span className="tb-secao">{secao}</span>
        <span className="tb-sep">/</span>
        <span className="tb-atual">{titulo}</span>
      </nav>

      <div className="tb-spacer" />

      <Turno turno={turno} />

      <div className={"tb-status " + (online ? "on" : "off")} role="status">
        <span className="tb-led" aria-hidden="true" />
        {online ? "Ao vivo" : "Sem conexão"}
      </div>

      <Relogio />

      {usuario && (
        <div className="tb-user">
          <div className="tb-avatar" aria-hidden="true">{iniciais}</div>
          <div className="tb-user-info">
            <span className="tb-user-nome">{usuario.tx_name}</span>
            <span className="tb-user-papel">{usuario.tx_role}</span>
          </div>
          <button className="tb-sair" title="Sair" aria-label="Sair" onClick={() => { logout(); navigate("/login", { replace: true }); }}>
            <LogOut size={16} />
          </button>
        </div>
      )}
    </header>
  );
}
