import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { apiFetch, wsUrl } from "../../services/api";
import { getStatus, oeeColor } from "./statusHelpers";
import "./mobile.css";

function MachineRow({ machine }) {
  const st = getStatus(machine.status);
  return (
    <Link to={`/app/maquina/${machine.id}`} className="mb-card">
      <span className="mb-card-bar" style={{ background: st.color }} />
      <div className="mb-card-body">
        <div className="mb-card-top">
          <span className="mb-card-nome">{machine.nome}</span>
          <span className="mb-card-badge" style={{ color: st.color, background: st.bg }}>{st.label}</span>
        </div>
        {machine.op && <span className="mb-card-op">{machine.op}</span>}
        <div className="mb-card-metrics">
          <span>
            OEE <strong style={{ color: oeeColor(machine.oee) }}>{machine.oee}%</strong>
          </span>
          <span>
            Prod. <strong>{machine.produzido}</strong>/{machine.meta}
          </span>
        </div>
      </div>
      <span className="mb-card-chevron">›</span>
    </Link>
  );
}

export default function MobileMachineList() {
  const { logout, usuario } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const wsRef = useRef(null);
  const retryRef = useRef(0);
  const retryTimerRef = useRef(null);
  const aliveRef = useRef(true);

  useEffect(() => {
    aliveRef.current = true;

    apiFetch("/api/overview")
      .then((r) => r.json())
      .then(setData)
      .catch((e) => setError(String(e)));

    const connect = () => {
      if (!aliveRef.current) return;
      const ws = new WebSocket(wsUrl("/api/overview/ws"));
      wsRef.current = ws;
      ws.onopen = () => { retryRef.current = 0; };
      ws.onmessage = (ev) => { try { setData(JSON.parse(ev.data)); } catch { /* quadro malformado: ignora */ } };
      ws.onclose = () => {
        if (!aliveRef.current) return;
        retryRef.current += 1;
        retryTimerRef.current = setTimeout(connect, Math.min(1000 * 2 ** (retryRef.current - 1), 10000));
      };
    };
    connect();

    return () => {
      aliveRef.current = false;
      if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
      if (wsRef.current) wsRef.current.close();
    };
  }, []);

  return (
    <div className="mb-root">
      <header className="mb-header">
        <div>
          <div className="mb-header-title">Máquinas</div>
          {usuario && <div className="mb-header-sub">{usuario.tx_name}</div>}
        </div>
        <button className="mb-logout-btn" onClick={logout} aria-label="Sair">⏻</button>
      </header>

      {error && <div className="mb-error">Erro ao carregar: {error}</div>}
      {!error && !data && <div className="mb-loading"><div className="mb-spinner" />Carregando…</div>}

      {data && (
        <div className="mb-list">
          {data.linhas.map((linha) => (
            <section key={linha.id} className="mb-linha">
              <div className="mb-linha-titulo">{linha.nome}</div>
              {linha.maquinas.map((m) => <MachineRow key={m.id} machine={m} />)}
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
