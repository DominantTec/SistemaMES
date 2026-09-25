import { useState } from "react";
import { useLocation } from "react-router-dom";
import Sidebar from "../components/Sidebar/Sidebar";
import Topbar from "../components/Topbar/Topbar";
import "./AppLayout.css";

export default function AppLayout({ children }) {
  const { pathname } = useLocation();
  // guarda a rota em que o menu foi aberto: ao navegar, ele fecha sozinho (sem efeito colateral)
  const [abertoEm, setAbertoEm] = useState(null);
  const menuAberto = abertoEm === pathname;

  return (
    <div className={"app-shell" + (menuAberto ? " menu-aberto" : "")}>
      <Sidebar />
      <div className="app-corpo">
        <Topbar onMenu={() => setAbertoEm(menuAberto ? null : pathname)} />
        <main className="app-main">{children}</main>
      </div>
      <div className="app-veu" onClick={() => setAbertoEm(null)} aria-hidden="true" />
    </div>
  );
}
