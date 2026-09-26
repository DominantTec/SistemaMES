import { fmt } from "./util";

// Cilindro da extrusora no molde da tela de temperatura da IHM:
//   linha de cima  →  Massa (10) · 09 … 01   (01 = alimentação, à direita)
//   linha de baixo →  Ferramenta 11 … 18
// Cada zona mostra a resistência (estimada), o setpoint (SP) e a temperatura atual (PV).

// Faixa "no setpoint": 3 °C abaixo até 8 °C acima do SP. Em produção o cisalhamento do material
// esquenta a zona ~5 °C acima do SP (comportamento normal); só acima disso vira "acima do SP".
const TOL_ABAIXO = 3;
const TOL_ACIMA = 8;

// Estado visual da zona. O PV é comparado ao SP e aos limites de aviso/parada configurados.
function estadoZona(pv, sp, cfg, ligada) {
  if (pv == null || isNaN(pv)) return "off";
  if (cfg?.parada != null && pv >= cfg.parada) return "alarme";
  if (cfg?.aviso != null && pv >= cfg.aviso) return "aviso";
  if (!ligada) return "off";
  if (sp != null && pv >= sp - TOL_ABAIXO && pv <= sp + TOL_ACIMA) return "ok";
  if (sp != null && pv > sp + TOL_ACIMA) return "quente";
  return "aquecendo";
}

const ROTULO = {
  ok: "no setpoint", quente: "acima do setpoint", aquecendo: "aquecendo",
  aviso: "acima do limite de aviso", alarme: "acima do limite de parada", off: "desligada",
};

function Zona({ z, cfg, ligada, selecionada, onSelect }) {
  const est = estadoZona(z.pv, z.sp, cfg, ligada);
  const resistencia = ligada && z.pv != null && z.sp != null && z.pv < z.sp - 0.5;
  return (
    <button
      type="button"
      className={`hmi-zona hmi-z-${est}${selecionada ? " hmi-zona-sel" : ""}`}
      onClick={() => onSelect?.(z.n)}
      title={`Zona ${z.n}: ${fmt(z.pv, 1)} °C (SP ${fmt(z.sp, 1)} °C) — ${ROTULO[est]}`}
      aria-label={`Zona ${z.n}, ${fmt(z.pv, 1)} graus, ${ROTULO[est]}`}
      aria-pressed={selecionada}
    >
      <span className={`hmi-resist${resistencia ? " on" : ""}`} aria-hidden="true" />
      <span className="hmi-sp"><small>SP</small>{fmt(z.sp, 1)}<i>°</i></span>
      <span className="hmi-pv">{fmt(z.pv, 1)}<i>°</i></span>
      <span className="hmi-seg" aria-hidden="true"><b>{String(z.n).padStart(2, "0")}</b></span>
    </button>
  );
}

export default function Cilindro({ zonas, config, selecionada, onSelect, ligada, pressao }) {
  if (!zonas?.length) return null;
  const cfgPorZona = Object.fromEntries((config || []).map((c) => [c.zona, c]));
  const porN = Object.fromEntries(zonas.map((z) => [z.n, z]));
  const cell = (n) => porN[n] && (
    <Zona key={n} z={porN[n]} cfg={cfgPorZona[n]} ligada={ligada} selecionada={selecionada === n} onSelect={onSelect} />
  );

  // colunas: Massa(10) · 9 · 8 · [cabeça] · 7 … 1        embaixo: 11 … 18 sob as 8 últimas colunas
  const topo = [10, 9, 8, null, 7, 6, 5, 4, 3, 2, 1];
  const base = [11, 12, 13, 14, 15, 16, 17, 18];

  return (
    <div className="hmi-cil-wrap">
      <div className="hmi-cil" role="group" aria-label="Zonas de temperatura do cilindro">
        <div className="hmi-cil-linha hmi-cil-topo">
          {topo.map((n, i) => n == null ? (
            <div key={`c${i}`} className="hmi-cabeca" title="Cabeça / matriz">
              <span className="hmi-cabeca-rot">Pressão cabeça</span>
              <span className="hmi-cabeca-val">{fmt(pressao, 0)}<small> bar</small></span>
              <span className="hmi-cabeca-cano" aria-hidden="true" />
            </div>
          ) : (n === 10 ? (
            <div key={n} className="hmi-massa">
              <span className="hmi-massa-rot">Massa</span>
              {cell(n)}
            </div>
          ) : cell(n)))}
        </div>
        <div className="hmi-cil-linha hmi-cil-base">
          <span className="hmi-grupo-rot">Ferramenta · zonas 11–18</span>
          {base.map(cell)}
        </div>
      </div>
      <div className="hmi-cil-legenda" aria-hidden="true">
        <span><i className="hmi-leg hmi-leg-ok" />no setpoint</span>
        <span><i className="hmi-leg hmi-leg-aq" />aquecendo</span>
        <span><i className="hmi-leg hmi-leg-qt" />acima do SP</span>
        <span><i className="hmi-leg hmi-leg-av" />aviso / parada</span>
        <span><i className="hmi-resist on hmi-leg-r" />resistência ligada (estimada: PV abaixo do SP)</span>
        <span className="hmi-cil-dica">← cabeça · alimentação →   ·   clique numa zona para o gráfico e a configuração</span>
      </div>
    </div>
  );
}
