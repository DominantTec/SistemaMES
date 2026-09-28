import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import AppLayout from "./layouts/AppLayout";
import Login from "./pages/Login";
import Overview from "./pages/Overview";
import LinhaDetalhe from "./pages/linhadetalhe";
import MaquinaDetalhe from "./pages/MaquinaDetalhe";
import Configuracoes from "./pages/Configuracoes";
import Painel from "./pages/Painel";
import PainelMES from "./pages/PainelMES";
import PainelTV from "./pages/PainelTV";
import Historico from "./pages/Historico";
import OrdensProducao from "./pages/OrdensProducao";
import Alertas from "./pages/Alertas";
import Manutencao from "./pages/Manutencao";
import Usuarios from "./pages/Usuarios";
import MobileMachineList from "./pages/mobile/MobileMachineList";
import MobileMachineDetail from "./pages/mobile/MobileMachineDetail";

// Módulos do PCP 2.0 (banco unificado) — carregados sob demanda; só aparecem para quem tem a permissão.
import { ToastProvider } from "./features/ui";
const Cadastros    = lazy(() => import("./features/cadastros/Cadastros"));
const Estoque      = lazy(() => import("./features/estoque/Estoque"));
const PedidosVenda = lazy(() => import("./features/comercial/PedidosVenda"));
const PedidosCompra = lazy(() => import("./features/suprimentos/PedidosCompra"));
const Planejamento = lazy(() => import("./features/pcp/Planejamento"));
const IA           = lazy(() => import("./features/ia/IA"));
const Financeiro   = lazy(() => import("./features/financeiro/Financeiro"));
const Qualidade    = lazy(() => import("./features/qualidade/Qualidade"));
const Ativos       = lazy(() => import("./features/ativos/Ativos"));
const Pessoas      = lazy(() => import("./features/pessoas/Pessoas"));
const Integracoes  = lazy(() => import("./features/integracoes/Integracoes"));
const Relatorios   = lazy(() => import("./features/relatorios/Relatorios"));
const Fiscal       = lazy(() => import("./features/fiscal/Fiscal"));

// three.js pesa ~1 MB — só baixa quando alguém abre o gêmeo digital.
const TwinPage = lazy(() => import("./pages/TwinPage"));

// Só evita a UX ruim de renderizar uma tela que vai falhar em toda chamada à API
// — a proteção de verdade é o 401 do backend em cada rota (dependencies=[Depends
// (usuario_atual)]), não isto.
function RequireAuth({ children }) {
  const { usuario, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!usuario) return <Navigate to="/login" state={{ from: location }} replace />;
  return children;
}

function AppRoutes() {
  const { temPermissao } = useAuth();
  const hasOp      = temPermissao("ordens:ver");
  const hasAlertas = temPermissao("alertas:ver");
  const hasOs      = temPermissao("manutencao:ver");
  const novos = [
    ["/planejamento", "pcp:ver", <Planejamento />], ["/vendas", "comercial:ver", <PedidosVenda />], ["/compras", "suprimentos:ver", <PedidosCompra />],
    ["/estoque", "estoque:ver", <Estoque />], ["/financeiro", "financeiro:ver", <Financeiro />], ["/qualidade", "qualidade:ver", <Qualidade />], ["/ativos", "ativos:ver", <Ativos />], ["/pessoas", "pessoas:ver", <Pessoas />], ["/fiscal", "fiscal:ver", <Fiscal />], ["/relatorios", "relatorios:ver", <Relatorios />], ["/integracoes", "integracoes:ver", <Integracoes />], ["/cadastros", "cadastros:ver", <Cadastros />], ["/ia", "ia:ver", <IA />],
  ];

  return (
    <Routes>
      {/* Painéis TV — sem sidebar, tela cheia, sem login (ficam ligados no chão
          de fábrica; só leem /api/overview, que é público de propósito). */}
      <Route path="/painel-tv"  element={<PainelTV />} />
      <Route path="/painel"     element={<Painel />} />
      <Route path="/painel-mes" element={<PainelMES />} />

      <Route path="/login" element={<Login />} />

      {/* Gêmeo digital — tela cheia (sem sidebar), mas exige sessão */}
      <Route path="/twin/:machineId" element={<RequireAuth><Suspense fallback={null}><TwinPage /></Suspense></RequireAuth>} />

      {/* App mobile — tela cheia (sem sidebar), exige sessão. PWA instalável
          aponta start_url aqui (ver vite.config.js). */}
      <Route path="/app/*" element={
        <RequireAuth>
          <Routes>
            <Route path="/" element={<MobileMachineList />} />
            <Route path="/maquina/:machineId" element={<MobileMachineDetail />} />
          </Routes>
        </RequireAuth>
      } />

      {/* Rotas normais com sidebar — exigem sessão */}
      <Route path="/*" element={
        <RequireAuth>
          <AppLayout>
            <Routes>
              <Route path="/"                    element={<Overview />} />
              <Route path="/linha/:lineId"        element={<LinhaDetalhe />} />
              <Route path="/maquina/:machineId"   element={<MaquinaDetalhe />} />
              <Route path="/configuracoes"        element={<Configuracoes />} />
              <Route path="/historico"            element={<Historico />} />
              <Route path="/usuarios"             element={<Usuarios />} />
              {hasOp      && <Route path="/ordens"     element={<OrdensProducao />} />}
              {hasAlertas && <Route path="/alertas"    element={<Alertas />} />}
              {hasOs      && <Route path="/manutencao" element={<Manutencao />} />}
              {novos.filter(([, perm]) => temPermissao(perm)).map(([path, , el]) => (
                <Route key={path} path={path} element={<Suspense fallback={<div className="empty">Carregando…</div>}>{el}</Suspense>} />
              ))}
            </Routes>
          </AppLayout>
        </RequireAuth>
      } />
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <ToastProvider>
          <AppRoutes />
        </ToastProvider>
      </BrowserRouter>
    </AuthProvider>
  );
}
