import { clamp, fmt } from "./util";

// Indicador em arco (semicírculo) no estilo dos mostradores da IHM da máquina.
// `max` = fundo de escala; `limite` = marca vermelha (limite do equipamento);
// `aviso` = a partir daqui o arco fica âmbar; `>= limite` fica vermelho.

const CX = 100, CY = 96, R = 78;

function ponto(frac, raio = R) {
  const ang = Math.PI * (1 - frac);              // 0 → esquerda, 1 → direita
  return [CX + raio * Math.cos(ang), CY - raio * Math.sin(ang)];
}

function arco(f0, f1) {
  const [x0, y0] = ponto(f0), [x1, y1] = ponto(f1);
  return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${R} ${R} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
}

export default function Gauge({ titulo, valor, unidade, max, dec = 0, limite, aviso, sub, subTitulo }) {
  const tem = valor !== null && valor !== undefined && !isNaN(valor);
  const f = tem ? clamp(valor / max, 0, 1) : 0;
  let cor = "var(--brand-accent)";
  if (tem && limite != null && valor >= limite) cor = "var(--danger)";
  else if (tem && aviso != null && valor >= aviso) cor = "var(--signal)";

  return (
    <figure className="hmi-gauge" role="img" aria-label={`${titulo}: ${tem ? fmt(valor, dec) : "sem dado"} ${unidade}`}>
      <figcaption className="hmi-gauge-titulo">{titulo}</figcaption>
      <svg viewBox="0 0 200 118" className="hmi-gauge-svg">
        <path d={arco(0, 1)} className="hmi-gauge-trilho" />
        {f > 0.004 && <path d={arco(0, f)} className="hmi-gauge-valor" style={{ stroke: cor }} />}
        {limite != null && (() => {
          const fl = clamp(limite / max, 0, 1);
          const [xa, ya] = ponto(fl, R - 11), [xb, yb] = ponto(fl, R + 9);
          return <line x1={xa} y1={ya} x2={xb} y2={yb} className="hmi-gauge-limite" />;
        })()}
        <text x={CX} y={CY - 8} textAnchor="middle" className="hmi-gauge-num">{tem ? fmt(valor, dec) : "—"}</text>
        <text x={CX} y={CY + 10} textAnchor="middle" className="hmi-gauge-un">{unidade}</text>
        <text x={CX - R} y={CY + 22} textAnchor="middle" className="hmi-gauge-esc">0</text>
        <text x={CX + R} y={CY + 22} textAnchor="middle" className="hmi-gauge-esc">{fmt(max, 0)}</text>
      </svg>
      {sub != null && <div className="hmi-gauge-sub"><span>{subTitulo}</span> {sub}</div>}
    </figure>
  );
}
