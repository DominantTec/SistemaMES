import {
  ComposedChart, Line, Area, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine, Legend,
} from "recharts";
import "./ExtrusoraView.css";

// Etapas publicadas pelo CLP em D5. Mesma cor no badge e na linha do tempo.
const ETAPAS = {
  0: { label: "Parada",              cor: "#6b7280" },
  1: { label: "Aquecendo o canhão",  cor: "#ea580c" },
  2: { label: "Perfil pronto",       cor: "#d97706" },
  3: { label: "Produzindo",          cor: "#16a34a" },
  4: { label: "Limpeza",             cor: "#0891b2" },
  5: { label: "Resfriando",          cor: "#2563eb" },
};

// ── helpers ───────────────────────────────────────────────────────────────────

function fmt(v, dec = 1) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("pt-BR", {
    minimumFractionDigits: dec, maximumFractionDigits: dec,
  });
}

function mmss(s) {
  if (s === null || s === undefined || isNaN(s)) return "—";
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, "0")}`;
}

function estadoExtrusora(atual) {
  if (!atual) return { label: "SEM DADOS", color: "#6b7280", bg: "#f3f4f6", pulse: false };
  const e = ETAPAS[atual.etapa] || ETAPAS[0];
  const bg = {
    0: "#f3f4f6", 1: "#ffedd5", 2: "#fef3c7", 3: "#dcfce7", 4: "#cffafe", 5: "#dbeafe",
  }[atual.etapa] || "#f3f4f6";
  return { label: e.label.toUpperCase(), color: e.cor, bg, pulse: atual.etapa === 1 || atual.etapa === 3 };
}

// ── faixa da ordem do PCP ─────────────────────────────────────────────────────
// Só aparece quando a ordem realmente desceu até o CLP (origem_pcp vem do registrador,
// não de um estado local da tela) — é a confirmação de que o comando chegou na máquina.

function OrdemPCP({ atual }) {
  if (!atual?.origem_pcp) return null;
  const fim = atual.meta_atingida;
  const pct = Math.min(atual.progresso_pct ?? 0, 100);

  return (
    <div className={`ev-ordem${fim ? " ev-ordem-fim" : ""}`}>
      <div className="ev-ordem-head">
        <span className="ev-ordem-tag">
          {fim ? "✔ META ATINGIDA — LINHA PARADA" : "▶ PRODUZINDO POR ORDEM DO PCP"}
        </span>
        <span className="ev-ordem-turno">Turno #{atual.turno_id || "—"}</span>
      </div>
      <div className="ev-ordem-bar">
        <div className="ev-ordem-fill" style={{ width: `${pct}%` }} />
      </div>
      <div className="ev-ordem-nums">
        <span><b>{fmt(atual.produzido_m, 0)}</b> m produzidos</span>
        <span><b>{fmt(atual.meta_m, 0)}</b> m de meta</span>
        <span><b>{fmt(atual.restante_m, 0)}</b> m restantes</span>
        <span className="ev-ordem-pct">{fmt(pct, 1)}%</span>
      </div>
    </div>
  );
}

// ── card de resultado ─────────────────────────────────────────────────────────

function Card({ label, value, unit, color, dec = 1, destaque }) {
  return (
    <div className={`ev-card${destaque ? " ev-card-destaque" : ""}`} style={{ borderTop: `3px solid ${color}` }}>
      <div className="ev-card-label">{label}</div>
      <div className="ev-card-value" style={{ color }}>
        {fmt(value, dec)}
        {unit && <span className="ev-card-unit"> {unit}</span>}
      </div>
    </div>
  );
}

// ── perfil térmico do canhão ──────────────────────────────────────────────────
// 8 zonas da alimentação ao tidey. O desvio PV−SP é o que interessa ao operador:
// enquanto alguma zona estiver fora da tolerância, a linha não entra em produção.

function PerfilCanhao({ zonas, tideyPv, tideySp }) {
  if (!zonas?.length) return null;
  const TOL = 3;

  return (
    <div className="md-card">
      <div className="md-card-title">
        Perfil térmico do canhão
        <span className="md-card-title-sub">alimentação → tidey · PV / SP em °C</span>
      </div>
      <div className="ev-zonas">
        {zonas.map((z) => {
          const ok = Math.abs(z.pv - z.sp) <= TOL;
          return (
            <div key={z.n} className={`ev-zona${ok ? " ev-zona-ok" : ""}`}>
              <div className="ev-zona-n">Z{z.n}</div>
              <div className="ev-zona-pv">{fmt(z.pv, 0)}</div>
              <div className="ev-zona-sp">SP {fmt(z.sp, 0)}</div>
            </div>
          );
        })}
        <div className={`ev-zona ev-zona-tidey${Math.abs(tideyPv - tideySp) <= TOL ? " ev-zona-ok" : ""}`}>
          <div className="ev-zona-n">TIDEY</div>
          <div className="ev-zona-pv">{fmt(tideyPv, 0)}</div>
          <div className="ev-zona-sp">SP {fmt(tideySp, 0)}</div>
        </div>
      </div>
    </div>
  );
}

// ── curva de produção ─────────────────────────────────────────────────────────

function CurvaProducao({ curva, meta }) {
  if (!curva?.length) {
    return <div className="ev-vazio">Sem dados de produção no turno corrente.</div>;
  }

  return (
    <ResponsiveContainer width="100%" height={280}>
      <ComposedChart data={curva} margin={{ top: 10, right: 55, left: 5, bottom: 5 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
        <XAxis
          dataKey="t" type="number" domain={["dataMin", "dataMax"]}
          tickFormatter={mmss} tick={{ fontSize: 11 }}
          label={{ value: "tempo de turno", position: "insideBottom", offset: -3, fontSize: 11 }}
        />
        <YAxis
          yAxisId="m" tick={{ fontSize: 11 }}
          label={{ value: "metragem (m)", angle: -90, position: "insideLeft", fontSize: 11 }}
        />
        <YAxis
          yAxisId="v" orientation="right" tick={{ fontSize: 11 }}
          label={{ value: "linha (m/min) · tidey (°C)", angle: 90, position: "insideRight", fontSize: 11 }}
        />
        <Tooltip
          labelFormatter={(t) => `t = ${mmss(t)}`}
          formatter={(v, n) => [fmt(v, n === "produzido" ? 0 : 1), n]}
        />
        <Legend wrapperStyle={{ fontSize: 11 }} />

        {/* A meta é a linha que o CLP persegue: ao cruzá-la a máquina para sozinha. */}
        {meta > 0 && (
          <ReferenceLine
            yAxisId="m" y={meta} stroke="#dc2626" strokeDasharray="6 4"
            label={{ value: `meta ${fmt(meta, 0)} m`, position: "insideTopRight", fontSize: 11, fill: "#dc2626" }}
          />
        )}

        <Area yAxisId="m" type="monotone" dataKey="produzido" name="produzido"
              stroke="#16a34a" fill="#16a34a" fillOpacity={0.16} strokeWidth={2} dot={false} />
        <Line yAxisId="v" type="monotone" dataKey="vel"   name="vel. da linha" stroke="#2563eb" strokeWidth={1.6} dot={false} />
        <Line yAxisId="v" type="monotone" dataKey="tidey" name="tidey"         stroke="#ea580c" strokeWidth={1.4} dot={false} strokeDasharray="4 3" />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

// ── corpo da tela da Extrusora ────────────────────────────────────────────────

export default function ExtrusoraView({ data }) {
  const ex    = data.extrusora;
  const atual = ex?.atual;
  const est   = estadoExtrusora(atual);

  return (
    <div className="ev-root">

      <OrdemPCP atual={atual} />

      {/* Faixa de estado + macros */}
      <div className="ev-status-strip">
        <div className="ev-status-main">
          <span className="ev-status-badge" style={{ color: est.color, background: est.bg }}>
            <span className={`ev-status-dot${est.pulse ? " ev-status-dot-pulse" : ""}`} style={{ background: est.color }} />
            {est.label}
          </span>
          {atual?.dosador   && <span className="ev-tag">⛃ Dosador</span>}
          {atual?.degasagem && <span className="ev-tag">≋ Degasagem</span>}
        </div>

        <div className="ev-macros">
          <div className="ev-macro">
            <span className="ev-macro-label">Metragem do turno</span>
            <span className="ev-macro-value">{fmt(atual?.produzido_m, 0)}<small> m</small></span>
          </div>
          <div className="ev-macro">
            <span className="ev-macro-label">Vel. da linha</span>
            <span className="ev-macro-value">{fmt(atual?.vel_linha, 1)}<small> m/min</small></span>
          </div>
          <div className="ev-macro">
            <span className="ev-macro-label">Peças cortadas</span>
            <span className="ev-macro-value">{fmt(atual?.cortes, 0)}<small> un</small></span>
          </div>
          <div className="ev-macro">
            <span className="ev-macro-label">Tempo ativo</span>
            <span className="ev-macro-value">{mmss(atual?.tempo_s)}</span>
          </div>
        </div>
      </div>

      {/* Cards de acionamento */}
      <div className="ev-cards">
        <Card label="VAZÃO"          value={atual?.vazao_kg_h}  unit="kg/h" color="#0891b2" dec={0} destaque />
        <Card label="PRESSÃO TIDEY"  value={atual?.pressao_bar} unit="bar"  color="#dc2626" dec={0} />
        <Card label="ROTAÇÃO ROSCA"  value={atual?.rosca_rpm}   unit="RPM"  color="#7c3aed" dec={1} />
        <Card label="CORRENTE"       value={atual?.corrente_a}  unit="A"    color="#d97706" dec={1} />
        <Card label="TORQUE"         value={atual?.torque_ton}  unit="ton"  color="#6b7280" dec={1} />
        <Card label="CORTE A CADA"   value={atual?.corte_len}   unit="m"    color="#16a34a" dec={1} />
      </div>

      <PerfilCanhao zonas={ex?.zonas} tideyPv={atual?.tidey_pv_c} tideySp={atual?.tidey_sp_c} />

      <div className="md-card">
        <div className="md-card-title">
          Produção × tempo
          <span className="md-card-title-sub">
            {atual?.meta_atingida ? "meta atingida — linha parada"
              : atual?.produzindo ? "ao vivo" : "último turno"}
          </span>
        </div>
        <CurvaProducao curva={ex?.curva} meta={atual?.meta_m} />
      </div>

    </div>
  );
}
