import { createElement, useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import {
  LayoutDashboard, ClipboardList, History, BellRing, Wrench, MonitorPlay,
  CalendarRange, Receipt, ShoppingCart, Boxes, Landmark, ShieldCheck, HardHat, Users,
  FileText, FileBarChart, Plug, Database, Sparkles, Settings, UserCog,
} from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { apiFetch } from "../../services/api";
import Marca from "../Marca";
import "./Sidebar.css";

const ICO = { size: 17, strokeWidth: 1.75, "aria-hidden": true };

const GRUPOS_NEGOCIO = [
  ["/planejamento", "pcp:ver", CalendarRange, "Planejamento (PCP)"],
  ["/vendas", "comercial:ver", Receipt, "Pedidos de venda"],
  ["/compras", "suprimentos:ver", ShoppingCart, "Compras"],
  ["/estoque", "estoque:ver", Boxes, "Estoque"],
  ["/financeiro", "financeiro:ver", Landmark, "Financeiro e Custos"],
  ["/qualidade", "qualidade:ver", ShieldCheck, "Qualidade"],
  ["/ativos", "ativos:ver", HardHat, "Ativos e Preventivas"],
  ["/pessoas", "pessoas:ver", Users, "Pessoas e Equipes"],
  ["/fiscal", "fiscal:ver", FileText, "Notas Fiscais"],
  ["/relatorios", "relatorios:ver", FileBarChart, "Relatórios"],
  ["/integracoes", "integracoes:ver", Plug, "Integrações"],
  ["/cadastros", "cadastros:ver", Database, "Cadastros"],
];

function Item({ to, icone, rotulo, fim, badge, badgeTom }) {
  return (
    <NavLink to={to} end={fim} className={({ isActive }) => "sb-item" + (isActive ? " active" : "")}>
      {createElement(icone, { ...ICO, className: "sb-ico" })}
      <span className="sb-rotulo">{rotulo}</span>
      {badge > 0 && <span className={"sb-badge" + (badgeTom ? " " + badgeTom : "")}>{badge > 99 ? "99+" : badge}</span>}
    </NavLink>
  );
}

export default function Sidebar() {
  const { temPermissao } = useAuth();
  const hasOp = temPermissao("ordens:ver");
  const hasAlertas = temPermissao("alertas:ver");
  const hasOs = temPermissao("manutencao:ver");
  const temIa = temPermissao("ia:ver");

  const [linhas, setLinhas] = useState([]);
  const [alertasBadge, setAlertasBadge] = useState(0);
  const [acoesIa, setAcoesIa] = useState(0);

  const negocio = GRUPOS_NEGOCIO.filter(([, perm]) => temPermissao(perm));

  useEffect(() => {
    apiFetch("/api/lines").then((r) => r.json()).then(setLinhas).catch(() => {});
  }, []);

  useEffect(() => {
    if (!hasAlertas) return;
    const buscar = () => apiFetch("/api/alertas/stats").then((r) => r.json()).then((d) => setAlertasBadge(d.nao_reconhecidos ?? 0)).catch(() => {});
    buscar();
    const id = setInterval(buscar, 15_000);
    return () => clearInterval(id);
  }, [hasAlertas]);

  useEffect(() => {
    if (!temIa) return;
    const buscar = () => apiFetch("/api/ia/acoes?status=proposta&limit=100").then((r) => (r.ok ? r.json() : [])).then((d) => setAcoesIa(Array.isArray(d) ? d.length : 0)).catch(() => {});
    buscar();
    const id = setInterval(buscar, 30_000);
    return () => clearInterval(id);
  }, [temIa]);

  return (
    <aside className="sidebar" aria-label="Navegação principal">
      <div className="sb-header"><Marca /></div>

      <nav className="sb-scroll">
        <div className="sb-grupo">
          <div className="sb-grupo-titulo">Operação</div>
          <Item to="/" fim icone={LayoutDashboard} rotulo="Visão Geral" />
          {hasOp && <Item to="/ordens" icone={ClipboardList} rotulo="Ordens de Produção" />}
          <Item to="/historico" icone={History} rotulo="Histórico" />
          {hasAlertas && <Item to="/alertas" icone={BellRing} rotulo="Alertas" badge={alertasBadge} badgeTom="bad" />}
          {hasOs && <Item to="/manutencao" icone={Wrench} rotulo="Manutenção / OS" />}
          <a href="/painel-tv" target="_blank" rel="noopener noreferrer" className="sb-item">
            <MonitorPlay {...ICO} className="sb-ico" />
            <span className="sb-rotulo">Painel TV</span>
          </a>
        </div>

        {negocio.length > 0 && (
          <div className="sb-grupo">
            <div className="sb-grupo-titulo">Planejamento e negócio</div>
            {negocio.map(([to, , Ico, rotulo]) => <Item key={to} to={to} icone={Ico} rotulo={rotulo} />)}
          </div>
        )}

        {temIa && (
          <div className="sb-grupo">
            <div className="sb-grupo-titulo">Inteligência</div>
            <Item to="/ia" icone={Sparkles} rotulo="Agentes de IA" badge={acoesIa} badgeTom="info" />
          </div>
        )}

        <div className="sb-grupo">
          <div className="sb-grupo-titulo">Sistema</div>
          <Item to="/configuracoes" icone={Settings} rotulo="Configurações" />
          {temPermissao("usuarios:ver") && <Item to="/usuarios" icone={UserCog} rotulo="Usuários" />}
        </div>

        {linhas.length > 0 && (
          <div className="sb-grupo">
            <div className="sb-grupo-titulo">Linhas de produção</div>
            {linhas.map((l) => (
              <NavLink key={l.id} to={`/linha/${l.id}`} className={({ isActive }) => "sb-item sb-linha" + (isActive ? " active" : "")}>
                <span className="sb-no" aria-hidden="true" />
                <span className="sb-rotulo">{l.nome}</span>
              </NavLink>
            ))}
          </div>
        )}
      </nav>
    </aside>
  );
}
