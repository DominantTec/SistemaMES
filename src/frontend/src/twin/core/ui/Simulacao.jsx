// Modo Simulação (what-if): painel de cenário, resultado, recomendação do twin e linha do tempo.
// Tudo é consultivo — nada é enviado à máquina. Os números vêm do modelo do backend
// (/api/twin/{id}/simular e /otimizar) e o cenário aparece na cena arrastando a linha do tempo.
import { useEffect, useMemo, useRef, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, XAxis, YAxis } from "recharts";
import { apiFetch } from "../../../services/api";
import { aplicarCenario } from "../comandos";
import { CENARIO_PADRAO, useTwin } from "../store";
import { fmtTempo } from "../frame";

const nf = (v, d = 0) => (v == null || Number.isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d }));
const sinal = (v, d = 1) => `${v > 0 ? "+" : ""}${nf(v, d)}`;
const TOM_RISCO = { baixo: "ok", medio: "warn", alto: "fault" };
const COR = { ok: "#34d399", warn: "#fbbf24", fault: "#f87171" };

// ── peças de UI ─────────────────────────────────────────────────────────────────────

// `marca` = valor que a máquina roda agora (risco no controle); sem ele, usa o padrão.
function Lever({ def, valor, onChange, marca }) {
  const pct = ((valor - def.min) / (def.max - def.min)) * 100;
  const padrao = marca ?? CENARIO_PADRAO[def.id];
  const pPad = ((padrao - def.min) / (def.max - def.min)) * 100;
  return (
    <div className="tw-lever">
      <div className="tw-lever-h">
        <span>{def.rotulo}{def.soSimulacao && <i className="tw-so-sim">só simulação</i>}</span>
        <b>{def.sinal ? sinal(valor, 0) : nf(valor, 0)}<em>{def.un}</em></b>
      </div>
      <div className="tw-range" style={{ "--p": `${pct}%`, "--d": `${pPad}%` }}>
        <input type="range" min={def.min} max={def.max} step={def.step} value={valor}
               onChange={(e) => onChange(Number(e.target.value))} aria-label={def.rotulo} />
        <i className="tw-range-mark" />
      </div>
      <div className="tw-lever-d">{def.detalhe(valor)}</div>
    </div>
  );
}

function Delta({ v }) {
  if (v == null || Math.abs(v) < 0.05) return <span className="tw-delta">= atual</span>;
  return <span className={`tw-delta ${v > 0 ? "up" : "down"}`}>{sinal(v)}%</span>;
}

function Resultado({ resumo }) {
  const r = resumo.regime;
  const tom = TOM_RISCO[resumo.risco.nivel];
  return (
    <div className="tw-result">
      <div className="tw-eyebrow">Impacto previsto · vs. o que a máquina roda agora</div>
      <div className="tw-res-main">
        <b>{nf(r.vazao)}<em>kg/h</em></b>
        <Delta v={resumo.delta.vazao_pct} />
      </div>
      {resumo.producao && (
        <div className="tw-res-prod">
          <span>Produção em {nf(resumo.producao.horizonte_min, 0)} min</span>
          <b>{nf(resumo.producao.kg, 0)} kg</b>
          <Delta v={resumo.producao.delta_pct} />
        </div>
      )}
      <div className="tw-res-rows">
        <div><span>Potência</span><b>{nf(r.kw)} kW</b><Delta v={resumo.delta.kw_pct} /></div>
        <div><span>Energia por tonelada</span><b>{nf(resumo.kwh_por_ton, 0)} kWh/t</b><span className="tw-mut">atual {nf(resumo.kwh_por_ton_base, 0)}</span></div>
        <div><span>Pressão da cabeça</span><b>{nf(r.pressao)} bar</b><span className="tw-mut">margem {nf(resumo.margem_pressao_pct, 0)}%</span></div>
        <div><span>Corrente por motor</span><b>{nf(r.corrente_max)} A</b><span className="tw-mut">margem {nf(resumo.margem_corrente_pct, 0)}%</span></div>
      </div>
      <div className="tw-risco">
        <span className="tw-chip" style={{ "--c": COR[tom] }}><i />Risco {resumo.risco.nivel}</span>
        {resumo.risco.motivos.map((m) => <p key={m}>{m}</p>)}
      </div>
    </div>
  );
}

/** Aplica o cenário no CLP (rotação, temperaturas e alimentação). Dois passos (confirmação) — é uma escrita real. */
function AplicarNaMaquina({ machineId, cenario, vazaoAtual }) {
  const setMode = useTwin((s) => s.setMode);
  const setUltimaAplicacao = useTwin((s) => s.setUltimaAplicacao);
  const [fase, setFase] = useState("idle"); // idle | confirmar | enviando | ok | erro
  const [erro, setErro] = useState(null);
  const { rpmPct, offsetC, offsetFerC, alimPct, viscPct } = cenario;

  const enviar = async () => {
    setFase("enviando");
    try {
      await aplicarCenario(machineId, { rpmPct, offsetC, offsetFerC, alimPct });
      setUltimaAplicacao({ quando: Date.now(), vazaoAntes: vazaoAtual });
      setFase("ok");
      setTimeout(() => setMode("vivo"), 1400);
    } catch (e) {
      setErro(String(e.message || e));
      setFase("erro");
    }
  };

  if (fase === "ok") return <p className="tw-ok">Aplicado. Acompanhe a produção no modo ao vivo…</p>;
  if (fase === "confirmar" || fase === "enviando") {
    return (
      <div className="tw-confirma">
        <p>Enviar à máquina: rotação <b>{nf(rpmPct, 0)}%</b> · setpoints <b>{sinal(offsetC, 0)} °C</b>
          {offsetFerC !== 0 && <> · ferramenta <b>{sinal(offsetFerC, 0)} °C</b> extra</>}
          {alimPct !== 100 && <> · alimentação <b>{nf(alimPct, 0)}%</b></>}?
          {viscPct !== 100 && <span className="tw-mut"> (a viscosidade do material é só simulação e não é enviada)</span>}</p>
        <div className="tw-reco-a">
          <button className="tw-btn-pri" onClick={enviar} disabled={fase === "enviando"}>{fase === "enviando" ? "Enviando…" : "Confirmar"}</button>
          <button className="tw-btn-sec" onClick={() => setFase("idle")} disabled={fase === "enviando"}>Cancelar</button>
        </div>
      </div>
    );
  }
  return (
    <>
      <button className="tw-btn-aplicar" onClick={() => setFase("confirmar")}>Aplicar na máquina…</button>
      {fase === "erro" && <p className="tw-erro">{erro}</p>}
    </>
  );
}

/** Reajusta os parâmetros do modelo ao histórico recente da máquina (twin:gerenciar). */
function Calibrar({ machineId }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const rodar = async () => {
    setBusy(true);
    try {
      const r = await apiFetch(`/api/twin/${machineId}/calibrar?horas=1`, { method: "POST" });
      setRes(await r.json());
    } catch (e) {
      setRes({ ok: false, motivo: String(e.message || e) });
    } finally { setBusy(false); }
  };
  return (
    <div className="tw-calibrar">
      <button className="tw-btn-sec" onClick={rodar} disabled={busy}>{busy ? "Calibrando…" : "Recalibrar com o histórico"}</button>
      {res && (res.ok
        ? <p className="tw-ok">Ajustado com {res.amostras} amostras (R² {nf(res.r2, 3)}): corrente em vazio {nf(res.parametros.i0, 1)} A, {nf(res.parametros.k_i, 2)} A/RPM.</p>
        : <p className="tw-erro">Não calibrou: {res.motivo}</p>)}
    </div>
  );
}

function Recomendacao({ manifest, machineId, motoresAtivos }) {
  const setCenario = useTwin((s) => s.setCenario);
  const [dados, setDados] = useState(null);
  const [busy, setBusy] = useState(false);

  const gerar = async () => {
    setBusy(true);
    try {
      const q = motoresAtivos != null ? `?motores_ativos=${motoresAtivos}` : "";
      const r = await apiFetch(manifest.simulacao.endpoints.otimizar(machineId) + q, { method: "POST" });
      if (r.ok) setDados(await r.json());
    } finally { setBusy(false); }
  };
  const o = dados?.otimo;
  return (
    <div className="tw-reco">
      {!o && (
        <button className="tw-btn-reco" onClick={gerar} disabled={busy}>
          <span>✦</span>{busy ? "Analisando…" : "Sugerir melhor ajuste"}
        </button>
      )}
      {dados && !o && <p className="tw-mut">Nenhum ajuste melhora a operação dentro dos limites seguros.</p>}
      {o && (
        <div className="tw-reco-card">
          <div className="tw-eyebrow">Recomendação do twin</div>
          <p className="tw-reco-t">Rotação {nf(o.rpm_pct, 0)}% · {sinal(o.offset_c, 0)} °C</p>
          <p className="tw-reco-s"><b>{sinal(o.vazao_pct)}%</b> de vazão ({nf(o.vazao)} kg/h) · energia {nf(o.kwh_por_ton, 0)} kWh/t ·
            pressão a {nf(o.pressao)} bar (limite seguro {nf(dados.restricoes.pressao_max_bar, 0)})</p>
          <div className="tw-reco-a">
            <button className="tw-btn-pri" onClick={() => setCenario({ rpmPct: o.rpm_pct, offsetC: o.offset_c })}>Aplicar no cenário</button>
            <button className="tw-btn-sec" onClick={() => setDados(null)}>Descartar</button>
          </div>
        </div>
      )}
    </div>
  );
}

// ecos do que a máquina roda agora (vêm na resposta do /simular) → chaves do cenário
const mapAtual = (a) => {
  if (!a) return {};
  const m = { rpmPct: a.rpm_pct, offsetC: a.offset_c, offsetFerC: a.offset_fer_c, alimPct: a.alim_pct };
  return Object.fromEntries(Object.entries(m).filter(([, v]) => v != null));
};

export function ScenarioPanel({ manifest, machineId, frameVivo, estado, podeAplicar, gerencia }) {
  const { cenario, setCenario, previsao } = useTwin();
  const sim = manifest.simulacao;
  const nMot = frameVivo?.nMotores || 4;
  const ativos = cenario.motoresAtivos ?? nMot;
  const parada = frameVivo && frameVivo.etapa === 0;
  const [premissas, setPremissas] = useState(false);
  const atualCfg = useMemo(() => mapAtual(previsao?.atual), [previsao?.atual]);
  const alvoInicial = { ...CENARIO_PADRAO, ...atualCfg };

  // Na primeira resposta, os controles passam a partir do que a máquina roda agora (não do nominal)
  const iniciou = useRef(false);
  useEffect(() => {
    if (!iniciou.current && previsao?.atual) {
      iniciou.current = true;
      setCenario(mapAtual(previsao.atual));
    }
  }, [previsao, setCenario]);

  const mudou = ["rpmPct", "offsetC", "offsetFerC", "alimPct"].some((k) => cenario[k] !== alvoInicial[k]);

  return (
    <aside className="tw-scenario tw-glass">
      <header>
        <div>
          <div className="tw-eyebrow">Simulação</div>
          <h2>E se…?</h2>
        </div>
        <button className="tw-btn-sec" onClick={() => setCenario(alvoInicial)}>Restaurar</button>
      </header>
      <p className="tw-desc" style={{ marginTop: 0 }}>Ajuste os controles: o twin recalcula o processo e mostra o impacto sobre a produção.
        O risco em cada controle marca o valor que a máquina roda agora. Nada é enviado sem você confirmar.</p>

      {sim.levers.map((l) => (
        <Lever key={l.id} def={l} valor={cenario[l.id]} marca={atualCfg[l.id]} onChange={(v) => setCenario({ [l.id]: v })} />
      ))}

      <div className="tw-lever">
        <div className="tw-lever-h"><span>{sim.motores.rotulo}</span><b>{ativos}<em>de {nMot}</em></b></div>
        <div className="tw-seg">
          {Array.from({ length: nMot }, (_, i) => i + 1).map((n) => (
            <button key={n} className={ativos === n ? "on" : ""} onClick={() => setCenario({ motoresAtivos: n === nMot ? null : n })}>{n}</button>
          ))}
        </div>
      </div>

      <div className="tw-lever">
        <div className="tw-lever-h"><span>Horizonte</span></div>
        <div className="tw-seg">
          {[10, 30, 60].map((m) => (
            <button key={m} className={cenario.horizonteMin === m ? "on" : ""} onClick={() => setCenario({ horizonteMin: m })}>{m} min</button>
          ))}
        </div>
      </div>

      {parada && (
        <label className="tw-check">
          <input type="checkbox" checked={cenario.partida} onChange={(e) => setCenario({ partida: e.target.checked })} />
          A máquina está parada — simular a partida agora
        </label>
      )}

      {estado.erro && <p className="tw-erro">Não foi possível simular: {estado.erro}</p>}
      {previsao && <Resultado resumo={previsao.resumo} />}
      {estado.carregando && <div className="tw-calc">recalculando…</div>}

      <Recomendacao manifest={manifest} machineId={machineId} motoresAtivos={cenario.motoresAtivos} />

      {podeAplicar && previsao && mudou && (
        <div className="tw-aplicar">
          <AplicarNaMaquina machineId={machineId} cenario={cenario} vazaoAtual={frameVivo?.vazao} />
        </div>
      )}

      {previsao?.premissas && (
        <div className="tw-prem">
          <button onClick={() => setPremissas((v) => !v)}>{premissas ? "Ocultar" : "Como o modelo calcula"}</button>
          {premissas && (
            <>
              <p className="tw-mut">Origem dos parâmetros: {previsao.premissas.origem}</p>
              {gerencia && <Calibrar machineId={machineId} />}
              <dl className="tw-specs">
                {previsao.premissas.itens.map((i) => (<div key={i.k}><dt>{i.k}</dt><dd>{i.v}</dd></div>))}
              </dl>
            </>
          )}
        </div>
      )}
    </aside>
  );
}

export function Timeline({ manifest }) {
  const { previsao, cursor, setCursor } = useTwin();
  const [metricaId, setMetricaId] = useState(manifest.simulacao.metricas[0].id);
  const [tocando, setTocando] = useState(false);
  const horizonte = (previsao?.cenario.horizonte_min || 30) * 60;
  const cursorRef = useRef(cursor);
  useEffect(() => { cursorRef.current = cursor; }, [cursor]);

  useEffect(() => {
    if (!tocando) return undefined;
    const id = setInterval(() => {
      const prox = cursorRef.current + horizonte / 90;
      if (prox >= horizonte) { setCursor(horizonte); setTocando(false); } else setCursor(prox);
    }, 90);
    return () => clearInterval(id);
  }, [tocando, horizonte, setCursor]);

  if (!previsao) return null;
  const metrica = manifest.simulacao.metricas.find((m) => m.id === metricaId);
  const dados = previsao.frames.map((f) => ({ t: f.t / 60, v: metrica.pick(f) }));
  const base = metrica.pick(previsao.resumo.base);
  const eventos = previsao.eventos || [];

  return (
    <div className="tw-timeline tw-glass">
      <div className="tw-tl-h">
        <button className="tw-play" onClick={() => { if (cursor >= horizonte) setCursor(0); setTocando((v) => !v); }} aria-label={tocando ? "Pausar" : "Reproduzir"}>
          {tocando ? "❚❚" : "▶"}
        </button>
        <div>
          <div className="tw-eyebrow">Linha do tempo</div>
          <b>{fmtTempo(cursor)}</b>
        </div>
        <div className="tw-seg tw-seg-s">
          {manifest.simulacao.metricas.map((m) => (
            <button key={m.id} className={metricaId === m.id ? "on" : ""} onClick={() => setMetricaId(m.id)}>{m.rotulo}</button>
          ))}
        </div>
      </div>
      <ResponsiveContainer width="100%" height={92}>
        <LineChart data={dados} margin={{ top: 6, right: 8, left: 8, bottom: 0 }}>
          <CartesianGrid stroke="rgba(255,255,255,.06)" vertical={false} />
          <XAxis dataKey="t" type="number" domain={[0, horizonte / 60]} hide />
          <YAxis hide domain={["auto", "auto"]} />
          <ReferenceLine y={base} stroke="rgba(255,255,255,.35)" strokeDasharray="4 4" />
          {metrica.limite != null && <ReferenceLine y={metrica.limite} stroke="#f87171" strokeDasharray="3 3" strokeOpacity={0.7} />}
          {eventos.map((e) => <ReferenceLine key={`${e.tipo}${e.t}`} x={e.t / 60} stroke={e.tipo === "parada" ? "#f87171" : "#fbbf24"} strokeOpacity={0.8} />)}
          <ReferenceLine x={cursor / 60} stroke="#9fd0ff" strokeWidth={1.5} />
          <Line type="monotone" dataKey="v" stroke="#60a5fa" strokeWidth={2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
      <input className="tw-scrub" type="range" min={0} max={horizonte} step={horizonte / 300} value={cursor}
             onChange={(e) => { setTocando(false); setCursor(Number(e.target.value)); }} aria-label="Instante da simulação" />
      <div className="tw-tl-f">
        <span>agora</span>
        <span className="tw-mut">{metrica.rotulo} ({metrica.un}) — tracejado: valor atual</span>
        <span>{fmtTempo(horizonte)}</span>
      </div>
    </div>
  );
}
