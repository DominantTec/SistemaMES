import { useEffect, useState } from "react";
import { apiFetch } from "../../../services/api";
import { clamp, fmt } from "./util";

// Produção da máquina, em três números que respondem "quanto ela está produzindo e o que mudou":
//   1) vazão agora (kg/h) e quanto isso é da vazão nominal
//   2) quanto foi produzido na última hora
//   3) o efeito da última alteração de rotação/temperatura/alimentação (antes → depois)
// A vazão é a ESTIMADA pelo modelo da máquina (rotação das roscas × alimentação), não uma balança.

const SINAL = (v, d = 0) => `${v > 0 ? "+" : ""}${fmt(v, d)}`;

// Descreve o que mudou, só com os ajustes que realmente variaram.
function mudancas(alt) {
  const itens = [
    ["rotação", "rpm_pct", "%", false],
    ["temperatura", "offset_c", "°C", true],
    ["ferramenta", "offset_fer_c", "°C", true],
    ["alimentação", "alim_pct", "%", false],
  ];
  return itens
    .filter(([, k]) => alt.antes?.[k] != null && alt.depois?.[k] != null && Math.abs(alt.antes[k] - alt.depois[k]) > 0.05)
    .map(([nome, k, un, sinal]) => (
      `${nome} ${sinal ? SINAL(alt.antes[k]) : fmt(alt.antes[k], 0)} → ${sinal ? SINAL(alt.depois[k]) : fmt(alt.depois[k], 0)} ${un}`
    ));
}

function haQuanto(s) {
  if (s < 90) return "agora há pouco";
  if (s < 3600) return `há ${Math.round(s / 60)} min`;
  return `há ${fmt(s / 3600, 1)} h`;
}

export default function Producao({ machineId }) {
  const [d, setD] = useState(null);

  useEffect(() => {
    let vivo = true;
    async function carregar() {
      try {
        const r = await apiFetch(`/api/machines/${machineId}/bausano/producao?minutos=60`);
        if (!r.ok) return;
        const j = await r.json();
        if (vivo) setD(j);
      } catch {
        // mantém o último valor bom
      }
    }
    carregar();
    const id = setInterval(carregar, 5000);
    return () => { vivo = false; clearInterval(id); };
  }, [machineId]);

  const alt = d?.alteracao;
  const delta = alt?.delta_pct;
  const pctNom = d?.pct_nominal;

  return (
    <div className="hmi-prod" aria-label="Produção da máquina">
      <div className="hmi-prod-cel hmi-prod-destaque">
        <span className="hmi-prod-rot">Produção agora</span>
        <b className="hmi-prod-num">{fmt(d?.vazao_kg_h, 0)}<small> kg/h</small></b>
        <div className="hmi-prod-trilho" role="meter" aria-label="Vazão em % da nominal" aria-valuenow={pctNom ?? 0} aria-valuemin={0} aria-valuemax={150}>
          <div className="hmi-prod-fill" style={{ width: `${clamp((pctNom ?? 0) / 150, 0, 1) * 100}%` }} />
          <i className="hmi-prod-marca" style={{ left: `${100 / 150 * 100}%` }} title="vazão nominal" />
        </div>
        <span className="hmi-prod-sub">{pctNom != null ? `${fmt(pctNom, 0)} % da nominal (${fmt(d.vazao_nominal, 0)} kg/h)` : "sem dados de produção"}</span>
      </div>

      <div className="hmi-prod-cel">
        <span className="hmi-prod-rot">Produzido na última hora</span>
        <b className="hmi-prod-num">{fmt(d?.kg_janela, 0)}<small> kg</small></b>
        <span className="hmi-prod-sub">soma da vazão no período</span>
      </div>

      <div className="hmi-prod-cel hmi-prod-efeito">
        <span className="hmi-prod-rot">Efeito da última alteração</span>
        {!alt ? (
          <>
            <b className="hmi-prod-num hmi-prod-neutro">—</b>
            <span className="hmi-prod-sub">nenhuma alteração de rotação, temperatura ou alimentação registrada</span>
          </>
        ) : (
          <>
            <b className={`hmi-prod-num ${delta == null ? "hmi-prod-neutro" : delta > 0 ? "hmi-prod-sobe" : delta < 0 ? "hmi-prod-desce" : "hmi-prod-neutro"}`}>
              {delta == null ? "—" : `${SINAL(delta, 1)} %`}
            </b>
            <span className="hmi-prod-sub">
              {alt.vazao_antes != null ? `${fmt(alt.vazao_antes, 0)} → ${fmt(alt.vazao_depois, 0)} kg/h` : `agora ${fmt(alt.vazao_depois, 0)} kg/h`}
              {alt.estabilizando && " · estabilizando…"}
            </span>
            <span className="hmi-prod-sub hmi-prod-quando">
              {haQuanto(alt.ha_s)}{mudancas(alt).length ? ` · ${mudancas(alt).join(" · ")}` : ""}
            </span>
          </>
        )}
      </div>
    </div>
  );
}
