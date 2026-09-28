import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiFetch, wsUrl } from "../../services/api";
import { getStatus, oeeColor } from "./statusHelpers";
import "./mobile.css";

function KpiRow({ label, value }) {
  const c = oeeColor(value);
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div className="mb-kpi-row">
      <span className="mb-kpi-label">{label}</span>
      <div className="mb-kpi-bar-track">
        <div className="mb-kpi-bar-fill" style={{ width: `${pct}%`, background: c }} />
      </div>
      <span className="mb-kpi-value" style={{ color: c }}>
        {value !== null && value !== undefined ? `${value}%` : "-"}
      </span>
    </div>
  );
}

export default function MobileMachineDetail() {
  const { machineId } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const wsRef = useRef(null);
  const retryRef = useRef(0);
  const retryTimerRef = useRef(null);
  const aliveRef = useRef(true);

  useEffect(() => {
    aliveRef.current = true;

    apiFetch(`/api/machines/${machineId}/detail`)
      .then((r) => r.json())
      .then(setData)
      .catch((e) => setError(String(e)));

    const connect = () => {
      if (!aliveRef.current) return;
      const ws = new WebSocket(wsUrl(`/api/machines/ws/${machineId}/detail`));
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
  }, [machineId]);

  if (error) return <div className="mb-error">Erro ao carregar: {error}</div>;
  if (!data) return <div className="mb-loading"><div className="mb-spinner" />Carregando…</div>;
  if (data.erro) return <div className="mb-error">{data.erro}</div>;

  const st = getStatus(data.status);
  const paradas = (data.registros_parada || []).filter((p) => p.codigo < 54).slice(-5).reverse();

  return (
    <div className="mb-root">
      <header className="mb-header">
        <Link to="/app" className="mb-back-btn" aria-label="Voltar">‹</Link>
        <div className="mb-header-machine">
          <div className="mb-header-title">{data.nome}</div>
          <div className="mb-header-sub">{data.linha}</div>
        </div>
        <span className="mb-card-badge" style={{ color: st.color, background: st.bg }}>{st.label}</span>
      </header>

      <div className="mb-detail-body">
        {data.parada_ha && (
          <div className="mb-parada-ha" style={{ color: st.color }}>Parada há {data.parada_ha}</div>
        )}

        {data.op_ativa && (
          <div className="mb-op-card">
            <div className="mb-op-top">
              <span className="mb-op-numero">{data.op_ativa.numero}</span>
              <span className="mb-op-peca">{data.op_ativa.peca}</span>
            </div>
            <div className="mb-kpi-bar-track">
              <div className="mb-kpi-bar-fill" style={{ width: `${Math.min(100, data.op_ativa.progresso || 0)}%`, background: "#2563eb" }} />
            </div>
            <div className="mb-op-footer">
              {data.op_ativa.produzido.toLocaleString("pt-BR")} / {data.op_ativa.quantidade.toLocaleString("pt-BR")} un
              {data.op_ativa.refugo > 0 && <span className="mb-op-refugo"> · {data.op_ativa.refugo} refugo</span>}
            </div>
          </div>
        )}

        <div className="mb-section-title">Indicadores do turno</div>
        <div className="mb-card mb-kpis-card">
          <KpiRow label="OEE" value={data.oee} />
          <KpiRow label="Disponibilidade" value={data.disponibilidade} />
          <KpiRow label="Performance" value={data.performance} />
          <KpiRow label="Qualidade" value={data.qualidade} />
        </div>

        <div className="mb-prod-row">
          <div className="mb-prod-stat">
            <span className="mb-prod-stat-label">Produzido</span>
            <span className="mb-prod-stat-value" style={{ color: "#16a34a" }}>{(data.produzido || 0).toLocaleString("pt-BR")}</span>
          </div>
          <div className="mb-prod-stat">
            <span className="mb-prod-stat-label">Meta</span>
            <span className="mb-prod-stat-value">{(data.meta || 0).toLocaleString("pt-BR")}</span>
          </div>
          <div className="mb-prod-stat">
            <span className="mb-prod-stat-label">Refugo</span>
            <span className="mb-prod-stat-value" style={{ color: "#dc2626" }}>{(data.refugo_turno || 0).toLocaleString("pt-BR")}</span>
          </div>
        </div>

        <div className="mb-section-title">
          Paradas do turno
          {data.num_paradas > 0 && <span className="mb-section-count">{data.num_paradas}</span>}
        </div>
        {paradas.length > 0 ? (
          <div className="mb-card">
            {paradas.map((p, i) => (
              <div key={i} className="mb-parada-row">
                <span className="mb-parada-hora">{p.inicio}</span>
                <span className="mb-parada-motivo">{p.motivo || "—"}</span>
                <span className="mb-parada-dur">{p.duracao}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="mb-card mb-empty-card">Nenhuma parada registrada neste turno.</div>
        )}
      </div>
    </div>
  );
}
