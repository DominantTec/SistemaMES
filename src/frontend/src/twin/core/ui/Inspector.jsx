// Inspetor lateral: abre ao selecionar uma peça. Genérico — tudo vem da definição da peça
// (`metrics` derivadas, `spark`, `desc`, `specs`) e de um slot opcional `Extra`.
import { Area, AreaChart, ReferenceLine, ResponsiveContainer, YAxis } from "recharts";
import { STATUS, corStatus } from "../health";

function Anel({ valor, cor }) {
  const r = 22, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, valor));
  return (
    <svg width="58" height="58" viewBox="0 0 58 58" className="tw-anel" aria-label={`Saúde ${valor}%`}>
      <circle cx="29" cy="29" r={r} fill="none" stroke="rgba(255,255,255,.08)" strokeWidth="5" />
      <circle cx="29" cy="29" r={r} fill="none" stroke={cor} strokeWidth="5" strokeLinecap="round"
              strokeDasharray={`${(v / 100) * c} ${c}`} transform="rotate(-90 29 29)"
              style={{ transition: "stroke-dasharray .5s ease, stroke .3s" }} />
      <text x="29" y="33" textAnchor="middle" className="tw-anel-txt">{Math.round(v)}</text>
    </svg>
  );
}

const nf = (v, d = 1) => Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });

/** Tendência e tempo até o limite, calculados pelo backend sobre o histórico. */
function Previsao({ p }) {
  const txt = {
    estavel: "Estável nos últimos minutos — sem tendência de chegar ao limite.",
    caindo: `Em queda (${nf(p.inclinacao_por_min, 2)} ${p.un}/min).`,
    subindo: p.minutos_ate_limite == null
      ? "Em alta."
      : `Em alta (+${nf(p.inclinacao_por_min, 2)} ${p.un}/min): limite de ${nf(p.limite, 0)} ${p.un} em ~${Math.max(1, Math.round(p.minutos_ate_limite))} min.`,
  }[p.estado];
  return <div className="tw-prev"><b>Tendência ({p.janela_min} min)</b>{txt}</div>;
}

function Tendencia({ spark, hist, cor, previsto }) {
  const dados = hist.map((h) => ({ t: h.t, v: spark.pick(h.frame), r: spark.ref ? spark.ref(h.frame) : undefined }));
  if (dados.length < 2) return <div className="tw-spark-vazio">Coletando histórico…</div>;
  const id = `g-${spark.rotulo.replace(/\W/g, "")}`;
  return (
    <div className="tw-spark">
      <div className="tw-spark-h"><span>{spark.rotulo}</span><span className="tw-mut">{previsto ? "previsto" : "últimos"} {Math.max(1, Math.round((dados[dados.length - 1].t - dados[0].t) / 60))} min</span></div>
      <ResponsiveContainer width="100%" height={84}>
        <AreaChart data={dados} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={cor} stopOpacity={0.45} />
              <stop offset="100%" stopColor={cor} stopOpacity={0} />
            </linearGradient>
          </defs>
          <YAxis hide domain={["auto", "auto"]} />
          {spark.warn != null && <ReferenceLine y={spark.warn} stroke="#fbbf24" strokeDasharray="3 3" strokeOpacity={0.6} />}
          {spark.fault != null && <ReferenceLine y={spark.fault} stroke="#f87171" strokeDasharray="3 3" strokeOpacity={0.6} />}
          <Area type="monotone" dataKey="r" stroke="rgba(255,255,255,.35)" strokeDasharray="4 3" fill="none" dot={false} isAnimationActive={false} />
          <Area type="monotone" dataKey="v" stroke={cor} strokeWidth={2} fill={`url(#${id})`} dot={false} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function Inspector({ def, info, hist, machineId, onClose, previsto }) {
  if (!def) return null;
  const st = STATUS[info?.status] || STATUS.ok;
  const cor = corStatus(info?.status);
  return (
    <aside className="tw-inspector tw-glass" key={def.id}>
      <header>
        <div>
          <div className="tw-eyebrow">{def.group}</div>
          <h2>{def.label}</h2>
          <span className="tw-chip" style={{ "--c": cor }}><i />{st.rotulo}</span>
        </div>
        {info?.saude != null && <Anel valor={info.saude} cor={cor} />}
        <button className="tw-x" onClick={onClose} aria-label="Fechar">×</button>
      </header>

      {info?.metrics?.length > 0 && (
        <div className="tw-metrics">
          {info.metrics.map((m) => (
            <div key={m.rotulo}>
              <span>{m.rotulo}</span>
              <b>{m.valor}<em>{m.un}</em></b>
            </div>
          ))}
        </div>
      )}

      {info?.alertaPreditivo && <div className="tw-prev warn"><b>Alerta preditivo</b>{info.alertaPreditivo}</div>}
      {info?.previsao && info.previsao.estado !== "sem_dados" && <Previsao p={info.previsao} />}
      {def.spark && <Tendencia spark={def.spark} hist={hist} cor={cor} previsto={previsto} />}
      {def.Extra && <def.Extra def={def} info={info} machineId={machineId} />}

      {info?.saudeMetodo && <p className="tw-mut tw-metodo">Saúde calculada por: {info.saudeMetodo}</p>}
      {def.desc && <p className="tw-desc">{def.desc}</p>}
      {def.specs?.length > 0 && (
        <dl className="tw-specs">
          {def.specs.map((s) => (<div key={s.k}><dt>{s.k}</dt><dd>{s.v}</dd></div>))}
        </dl>
      )}
    </aside>
  );
}
