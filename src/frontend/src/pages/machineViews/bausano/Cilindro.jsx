import { fmt } from "./util";

// Zonas de temperatura do cilindro, 1 a 18. Cada zona mostra só o essencial:
// o número, a temperatura atual (PV) e o setpoint (SP).
//   linha de cima  →  zonas 10 a 1   (a 1 fica à direita, na alimentação)
//   linha de baixo →  zonas 11 a 18

// "No setpoint": de 3 °C abaixo até 8 °C acima do SP. Em produção o material esquenta a zona
// ~5 °C acima do SP (normal); só acima disso vira "acima do limite".
const TOL_ABAIXO = 3;
const TOL_ACIMA = 8;

function estadoZona(pv, sp, cfg, ligada) {
  if (pv == null || isNaN(pv)) return "off";
  if (cfg?.parada != null && pv >= cfg.parada) return "alarme";
  if (cfg?.aviso != null && pv >= cfg.aviso) return "aviso";
  if (!ligada) return "off";
  if (sp != null && pv >= sp - TOL_ABAIXO && pv <= sp + TOL_ACIMA) return "ok";
  if (sp != null && pv > sp + TOL_ACIMA) return "aviso";
  return "aquecendo";
}

const ROTULO = {
  ok: "no setpoint", aquecendo: "aquecendo", aviso: "acima do limite",
  alarme: "acima do limite de parada", off: "máquina desligada",
};

function Zona({ z, cfg, ligada, selecionada, onSelect }) {
  const est = estadoZona(z.pv, z.sp, cfg, ligada);
  return (
    <button
      type="button"
      className={`hmi-zona hmi-z-${est}${selecionada ? " hmi-zona-sel" : ""}`}
      onClick={() => onSelect?.(z.n)}
      title={`Zona ${z.n}: ${fmt(z.pv, 1)} °C (SP ${fmt(z.sp, 1)} °C) — ${ROTULO[est]}`}
      aria-label={`Zona ${z.n}, ${fmt(z.pv, 1)} graus, ${ROTULO[est]}`}
      aria-pressed={selecionada}
    >
      <span className="hmi-zn">Zona {z.n}</span>
      <span className="hmi-pv">{fmt(z.pv, 1)}<i>°C</i></span>
      <span className="hmi-sp">SP {fmt(z.sp, 1)}°</span>
    </button>
  );
}

export default function Cilindro({ zonas, config, selecionada, onSelect, ligada }) {
  if (!zonas?.length) return null;
  const cfgPorZona = Object.fromEntries((config || []).map((c) => [c.zona, c]));
  const porN = Object.fromEntries(zonas.map((z) => [z.n, z]));
  const cell = (n) => porN[n] && (
    <Zona key={n} z={porN[n]} cfg={cfgPorZona[n]} ligada={ligada} selecionada={selecionada === n} onSelect={onSelect} />
  );

  const topo = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1];
  const base = [11, 12, 13, 14, 15, 16, 17, 18];

  return (
    <div className="hmi-cil-wrap">
      <div className="hmi-cil-titulo">
        <span>Temperatura das zonas</span>
        <span className="hmi-cil-dica">cabeça ← → alimentação · clique numa zona para ver o gráfico</span>
      </div>
      <div className="hmi-cil" role="group" aria-label="Zonas de temperatura do cilindro">
        <div className="hmi-cil-linha hmi-cil-topo">{topo.map(cell)}</div>
        <div className="hmi-cil-linha hmi-cil-base">{base.map(cell)}</div>
      </div>
      <div className="hmi-cil-legenda" aria-hidden="true">
        <span><i className="hmi-leg hmi-leg-ok" />no setpoint</span>
        <span><i className="hmi-leg hmi-leg-aq" />aquecendo</span>
        <span><i className="hmi-leg hmi-leg-av" />acima do limite</span>
      </div>
    </div>
  );
}
