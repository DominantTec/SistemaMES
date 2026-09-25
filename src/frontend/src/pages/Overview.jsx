import { useEffect, useRef, useState, memo } from "react";
import { Link } from "react-router-dom";
import { apiFetch, wsUrl } from "../services/api";
import "./overview.css";

const STATUS_CONFIG = {
  produzindo:               { color: "#0B7A62", bg: "#DDF6EF", bar: "#14B892", label: "Produzindo" },
  parada:                   { color: "#A11B27", bg: "#FDE8EA", bar: "#D92D3A", label: "Parada" },
  "aguardando manutentor":  { color: "#8A5A00", bg: "#FFF6D6", bar: "#F5B700", label: "Ag. Manutentor" },
  "máquina em manutenção":  { color: "#5B3FC7", bg: "#ECE8FB", bar: "#7C5CFA", label: "Em Manutenção" },
  limpeza:                  { color: "#1E40D8", bg: "#E4EAFB", bar: "#1E40D8", label: "Limpeza" },
  "passar padrão":          { color: "#0B6E8A", bg: "#D9F1F8", bar: "#29ABF2", label: "Passar Padrão" },
  "alteração de parâmetros":{ color: "#6D28C9", bg: "#F1E8FD", bar: "#9B5CF0", label: "Alt. Parâmetros" },
};

function getStatus(raw) {
  if (!raw) return { color: "#6B7A92", bg: "#EEF1F5", bar: "#B9C6D8", label: "-" };
  const key = String(raw).toLowerCase();
  for (const [k, v] of Object.entries(STATUS_CONFIG)) {
    if (key.includes(k)) return v;
  }
  return { color: "#6B7A92", bg: "#EEF1F5", bar: "#B9C6D8", label: raw };
}

function oeeColor(val) {
  const n = Number(val);
  if (isNaN(n)) return "#5A6B84";
  if (n >= 75) return "#0B9C7A";
  if (n >= 50) return "#C48A00";
  return "#D92D3A";
}

const ProgressBar = memo(function ProgressBar({ value, color }) {
  const pct = Math.min(Math.max(Number(value) || 0, 0), 100);
  return (
    <div className="ov-bar-track">
      <div className="ov-bar-fill" style={{ width: `${pct}%`, background: color }} />
    </div>
  );
});

const MetricRow = memo(function MetricRow({ label, value, color }) {
  return (
    <div className="ov-metric-row">
      <span className="ov-metric-label">{label}</span>
      <ProgressBar value={value} color={color} />
      <span className="ov-metric-value" style={{ color }}>{value}%</span>
    </div>
  );
});

const MachineCard = memo(function MachineCard({ machine }) {
  const st = getStatus(machine.status);
  const oc = oeeColor(machine.oee);
  return (
    <div className="ov-machine-card">
      <div className="ov-machine-status-bar" style={{ background: st.bar }} />
      <div className="ov-machine-body">
        <div className="ov-machine-header">
          <span className="ov-machine-name">{machine.nome}</span>
          <span className="ov-machine-status-badge" style={{ color: st.color, background: st.bg }}>
            {st.label}
          </span>
        </div>
        {machine.op && <span className="ov-machine-op">{machine.op}</span>}
        <div className="ov-oee-block">
          <span className="ov-oee-label">OEE ATUAL</span>
          <span className="ov-oee-value" style={{ color: oc }}>{machine.oee}%</span>
        </div>
        <div className="ov-metrics">
          <MetricRow label="Disp." value={machine.disponibilidade} color={oeeColor(machine.disponibilidade)} />
          <MetricRow label="Qual." value={machine.qualidade}       color={oeeColor(machine.qualidade)} />
        </div>
        <div className="ov-prod-row">
          <span className="ov-prod-label">Prod.</span>
          <span className="ov-prod-value">
            <strong style={{ color: "#0B9C7A" }}>{machine.produzido}</strong>
            <span className="ov-prod-sep"> / </span>
            <strong style={{ color: "#D92D3A" }}>{machine.reprovado ?? 0}</strong>
            <span className="ov-prod-meta"> / {machine.meta}</span>
          </span>
        </div>
      </div>
    </div>
  );
}, (prev, next) => {
  const m1 = prev.machine, m2 = next.machine;
  return m1.status === m2.status && m1.oee === m2.oee
    && m1.disponibilidade === m2.disponibilidade && m1.qualidade === m2.qualidade
    && m1.produzido === m2.produzido && m1.reprovado === m2.reprovado
    && m1.meta === m2.meta && m1.op === m2.op;
});

const LineSection = memo(function LineSection({ linha }) {
  return (
    <div className="ov-line-section">
      <div className="ov-line-header">
        <span className="ov-line-badge">{linha.nome}</span>
        <span className="ov-line-meta">
          Meta Hora: <strong>{linha.meta_hora} un</strong>
          {" • "}
          Realizado: <strong>{linha.realizado} un ({linha.realizado_pct}%)</strong>
        </span>
      </div>
      <div className="ov-machine-grid">
        {linha.maquinas.map((m) => (
          <Link key={m.id} to={`/maquina/${m.id}`} style={{ textDecoration: "none", color: "inherit" }}>
            <MachineCard machine={m} />
          </Link>
        ))}
      </div>
    </div>
  );
}, (prev, next) => {
  const l1 = prev.linha, l2 = next.linha;
  return l1.meta_hora === l2.meta_hora && l1.realizado === l2.realizado
    && l1.realizado_pct === l2.realizado_pct
    && JSON.stringify(l1.maquinas) === JSON.stringify(l2.maquinas);
});

function EventTicker({ eventos }) {
  if (!eventos || eventos.length === 0) return null;
  return (
    <div className="ov-ticker">
      <span className="ov-ticker-label">ÚLTIMOS EVENTOS:</span>
      <div className="ov-ticker-items">
        {eventos.map((ev, i) => (
          <span key={i} className="ov-ticker-item">
            <span className="ov-ticker-time">{ev.hora}</span>
            <span className="ov-ticker-machine">{ev.maquina}</span>
            <span className="ov-ticker-desc">{ev.descricao}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

export default function Overview() {
  const [data, setData]   = useState(null);
  const [error, setError] = useState(null);
  const wsRef             = useRef(null);
  const retryRef          = useRef(0);
  const retryTimerRef     = useRef(null);
  const aliveRef          = useRef(true);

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
      ws.onopen  = () => { retryRef.current = 0; };
      ws.onmessage = (ev) => { try { setData(JSON.parse(ev.data)); } catch { /* quadro malformado: ignora e espera o próximo */ } };
      ws.onclose = () => {
        if (!aliveRef.current) return;
        retryRef.current += 1;
        const delay = Math.min(1000 * 2 ** (retryRef.current - 1), 10000);
        retryTimerRef.current = setTimeout(connect, delay);
      };
    };
    connect();

    return () => {
      aliveRef.current = false;
      if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
      if (wsRef.current) wsRef.current.close();
    };
  }, []);

  if (error) return <div className="ov-error">Erro ao carregar: {error}</div>;
  if (!data) return <div className="ov-loading"><div className="ov-spinner" />Carregando...</div>;

  const { topbar, linhas } = data;

  return (
    <div className="ov-root">
      {/* ── Topbar ─────────────────────────────────────────── */}
      <header className="ov-topbar">
        <div className="ov-topbar-left">
          <h1 className="ov-topbar-title">{topbar.titulo}</h1>
          <div className="ov-topbar-kpis">
            <span className="ov-kpi-dot" />
            <span className="ov-kpi">
              <span className="ov-kpi-label">OEE Global:</span>
              <strong style={{ color: oeeColor(topbar.oee_global) }}>{topbar.oee_global}%</strong>
            </span>
            <span className="ov-kpi-sep">•</span>
            <span className="ov-kpi">
              <span className="ov-kpi-label">Máquinas Ativas:</span>
              <strong>{topbar.maquinas_ativas}/{topbar.maquinas_total}</strong>
            </span>
          </div>
        </div>
      </header>

      {/* ── Ticker ─────────────────────────────────────────── */}
      <EventTicker eventos={topbar.eventos_recentes} />

      {/* ── Linhas ─────────────────────────────────────────── */}
      <div className="ov-lines">
        {linhas.map((l) => <LineSection key={l.id} linha={l} />)}
      </div>
    </div>
  );
}