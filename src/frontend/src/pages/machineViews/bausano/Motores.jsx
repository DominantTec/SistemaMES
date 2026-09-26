import { clamp, corPorFracao, fmt } from "./util";

// Motores (2 ou 4) com corrente no inversor e rotação frente ao limite, mais o dosador.

// Barra simples: valor, barra até o limite e uma linha de texto com o limite.
// A cor compara `valor` com `refCor` (padrão: o fundo de escala `max`): corrente -> nominal;
// rotação -> limite do motor (rodar no nominal é operação normal, não alarme).
function Barra({ rotulo, valor, un, max, dec = 1, refCor, legenda }) {
  const tem = valor != null && !isNaN(valor);
  const f = tem && max ? valor / max : 0;
  const cor = tem ? corPorFracao(valor / (refCor || max)) : "var(--muted)";
  return (
    <div className="hmi-barra">
      <div className="hmi-barra-topo">
        <span>{rotulo}</span>
        <b style={{ color: cor }}>{fmt(valor, dec)} <small>{un}</small></b>
      </div>
      <div className="hmi-barra-trilho" role="meter" aria-label={rotulo} aria-valuenow={tem ? valor : 0} aria-valuemin={0} aria-valuemax={max}>
        <div className="hmi-barra-fill" style={{ width: `${clamp(f, 0, 1) * 100}%`, background: cor }} />
      </div>
      <div className="hmi-barra-esc">{legenda}</div>
    </div>
  );
}

export default function Motores({ motores, rpms, limites, dosador }) {
  if (!motores?.length) return null;
  const lim = limites || {};
  return (
    <div className="md-card">
      <div className="md-card-title">
        Motores e dosador
        <span className="md-card-title-sub">{motores.length} motor(es)</span>
      </div>
      <div className="hmi-motores">
        {motores.map((a, i) => (
          <div key={i} className="hmi-motor">
            <div className="hmi-motor-nome">Motor {i + 1}</div>
            <Barra rotulo="Corrente" valor={a} un="A" max={(lim.corrente_nom || 150) * 1.15} refCor={lim.corrente_nom} dec={1} legenda={`nominal ${fmt(lim.corrente_nom, 0)} A`} />
            <Barra rotulo="Rotação" valor={rpms?.[i]} un="RPM" max={lim.rpm_max || 70} dec={1} legenda={`limite do motor ${fmt(lim.rpm_max, 1)} RPM`} />
          </div>
        ))}
        <div className="hmi-motor hmi-motor-dos">
          <div className="hmi-motor-nome">Dosador</div>
          <Barra rotulo="Rotação" valor={dosador?.rpm} un="RPM" max={(lim.dosador_rpm_nom || 30) * 1.5} dec={1} legenda={`limite ${fmt((lim.dosador_rpm_nom || 30) * 1.5, 0)} RPM`} />
          <div className="hmi-dos-corr">
            <span>Corrente</span>
            <b>{fmt(dosador?.corrente, 1)} <small>A</small></b>
          </div>
        </div>
      </div>
    </div>
  );
}
