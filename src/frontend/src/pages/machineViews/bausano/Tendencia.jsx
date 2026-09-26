import { useEffect, useMemo, useState } from "react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
  ResponsiveContainer, ReferenceLine,
} from "recharts";
import { apiFetch } from "../../../services/api";
import { fmt } from "./util";

// Gráfico geral de processo. Um grupo de sinais por vez (mesma unidade no eixo Y).
const COR_MOTOR = ["#29ABF2", "#14B892", "#F5B700", "#7C3AED"];

const JANELAS = [
  { min: 15, rot: "15 min" },
  { min: 60, rot: "1 h" },
  { min: 180, rot: "3 h" },
];

function grupos(lim, tonelada, nMotores) {
  return {
    pressao: {
      rot: "Pressão da cabeça", un: "bar", dec: 0, dominio: [0, (lim?.pressao_parada ?? 200) + 15],
      linhas: [{ k: "pressao", nome: "Pressão", cor: "#D92D3A" }],
      refs: [
        lim?.pressao_max != null && { y: lim.pressao_max, rot: `regime ${fmt(lim.pressao_max, 0)}`, cor: "#8A5A00" },
        lim?.pressao_parada != null && { y: lim.pressao_parada, rot: `parada ${fmt(lim.pressao_parada, 0)}`, cor: "#D92D3A" },
      ],
    },
    tonelada: {
      rot: "Tonelada (força)", un: "t", dec: 1, dominio: [0, "auto"],
      linhas: [{ k: "tonelada", nome: "Atual", cor: "#0891B2" }],
      refs: [
        tonelada?.min != null && tonelada.min > 0 && { y: tonelada.min, rot: `mín ${fmt(tonelada.min, 1)}`, cor: "#6B7280" },
        tonelada?.max != null && tonelada.max > 0 && { y: tonelada.max, rot: `máx ${fmt(tonelada.max, 1)}`, cor: "#6B7280" },
      ],
    },
    corrente: {
      rot: "Corrente dos motores (inversor)", un: "A", dec: 0, dominio: [0, (lim?.corrente_nom ?? 150) * 1.15],
      linhas: Array.from({ length: nMotores }, (_, i) => ({ k: `corrente_motor${i + 1}`, nome: `Motor ${i + 1}`, cor: COR_MOTOR[i] })),
      refs: [lim?.corrente_nom != null && { y: lim.corrente_nom, rot: `nominal ${fmt(lim.corrente_nom, 0)}`, cor: "#D92D3A" }],
    },
    rotacao: {
      rot: "Rotação: extrusora × dosador", un: "RPM", dec: 1, dominio: [0, (lim?.rpm_max ?? 70) + 5],
      linhas: [
        { k: "rpm_extrusora", nome: "Extrusora", cor: "#1E40D8" },
        { k: "rpm_dosador", nome: "Dosador", cor: "#14B892" },
      ],
      refs: [lim?.rpm_max != null && { y: lim.rpm_max, rot: `limite do motor ${fmt(lim.rpm_max, 1)}`, cor: "#D92D3A" }],
    },
  };
}

export default function Tendencia({ machineId, limites, tonelada, numMotores }) {
  const [grupo, setGrupo] = useState("pressao");
  const [janela, setJanela] = useState(15);
  const [serie, setSerie] = useState(null);
  const [erro, setErro] = useState(false);

  useEffect(() => {
    let vivo = true;
    async function carregar() {
      try {
        const r = await apiFetch(`/api/machines/${machineId}/bausano/serie?minutos=${janela}&pontos=120`);
        if (!r.ok) throw new Error(r.status);
        const d = await r.json();
        if (vivo) { setSerie(d); setErro(false); }
      } catch {
        if (vivo) setErro(true);       // mantém a última série boa
      }
    }
    carregar();
    const id = setInterval(carregar, 5000);
    return () => { vivo = false; clearInterval(id); };
  }, [machineId, janela]);

  const nM = numMotores || serie?.num_motores || 4;
  const G = useMemo(() => grupos(limites, tonelada, nM), [limites, tonelada, nM]);
  const g = G[grupo];

  const dados = useMemo(() => {
    if (!serie?.t) return [];
    return serie.t.map((t, i) => {
      const linha = { t: new Date(t).getTime() };
      Object.entries(serie.series || {}).forEach(([k, arr]) => { linha[k] = arr[i]; });
      return linha;
    });
  }, [serie]);

  const temDado = g.linhas.some((l) => dados.some((d) => d[l.k] != null));

  return (
    <div className="md-card">
      <div className="md-card-title">
        Tendência de processo
        <span className="md-card-title-sub">atualiza a cada 5 s{erro ? " · sem resposta, mostrando o último dado" : ""}</span>
      </div>
      <div className="hmi-tend-barra">
        <div className="hmi-chips" role="tablist" aria-label="Sinal do gráfico">
          {Object.entries(G).map(([k, v]) => (
            <button key={k} role="tab" aria-selected={grupo === k} className={`hmi-chip${grupo === k ? " sel" : ""}`} onClick={() => setGrupo(k)}>
              {v.rot}
            </button>
          ))}
        </div>
        <div className="hmi-chips" role="group" aria-label="Janela de tempo">
          {JANELAS.map((j) => (
            <button key={j.min} className={`hmi-chip peq${janela === j.min ? " sel" : ""}`} onClick={() => setJanela(j.min)}>{j.rot}</button>
          ))}
        </div>
      </div>

      {!serie ? <div className="eb-vazio">Carregando…</div>
        : !temDado ? <div className="eb-vazio">Sem telemetria neste período para “{g.rot}”. Ligue a máquina para ver a curva.</div>
        : (
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={dados} margin={{ top: 10, right: 16, left: 0, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
              <XAxis
                dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]}
                tickFormatter={(v) => new Date(v).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}
                tick={{ fontSize: 11 }} minTickGap={40}
              />
              <YAxis domain={g.dominio} tick={{ fontSize: 11 }} width={50} unit={` ${g.un === "RPM" ? "" : g.un}`.trimEnd()} allowDecimals={g.dec > 0} />
              <Tooltip
                labelFormatter={(v) => new Date(v).toLocaleTimeString("pt-BR")}
                formatter={(v, nome) => [`${fmt(v, g.dec)} ${g.un}`, nome]}
              />
              {g.linhas.length > 1 && <Legend />}
              {g.refs.filter(Boolean).map((r, i) => (
                <ReferenceLine key={i} y={r.y} stroke={r.cor} strokeDasharray="5 4" strokeWidth={1.2}
                  label={{ value: r.rot, position: "insideTopRight", fontSize: 10, fill: r.cor }} />
              ))}
              {g.linhas.map((l) => (
                <Line key={l.k} type="monotone" dataKey={l.k} name={l.nome} stroke={l.cor} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
    </div>
  );
}
