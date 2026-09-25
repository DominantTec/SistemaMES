import {
  ComposedChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine, ReferenceArea, Legend,
} from "recharts";
import "./FornoView.css";

// Etapas do ensaio (vêm do CLP em D4; só avançam). Cor por etapa é usada tanto na
// linha do tempo quanto no badge de estado.
const ETAPAS = {
  0: { label: "Ocioso",           cor: "#6b7280" },
  1: { label: "Aquecimento",      cor: "#ea580c" },
  2: { label: "Queima do betume", cor: "#d97706" },
  3: { label: "Patamar 540 °C",   cor: "#dc2626" },
  4: { label: "Concluído",        cor: "#16a34a" },
  5: { label: "Resfriamento",     cor: "#0891b2" },
};

// ── helpers ───────────────────────────────────────────────────────────────────

function fmt(v, dec = 1) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("pt-BR", {
    minimumFractionDigits: dec, maximumFractionDigits: dec,
  });
}

function estadoForno(atual) {
  if (!atual) return { label: "SEM DADOS", color: "#6b7280", bg: "#f3f4f6", pulse: false };
  const e = ETAPAS[atual.etapa] || ETAPAS[0];
  const bg = {
    0: "#f3f4f6", 1: "#ffedd5", 2: "#fef3c7", 3: "#fee2e2", 4: "#dcfce7", 5: "#cffafe",
  }[atual.etapa] || "#f3f4f6";
  return {
    label: e.label.toUpperCase(),
    color: e.cor,
    bg,
    pulse: atual.etapa >= 1 && atual.etapa <= 3,   // pulsa só enquanto o ensaio corre
  };
}

// tempo de ensaio (s) -> mm:ss
function mmss(s) {
  if (s === null || s === undefined || isNaN(s)) return "—";
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, "0")}`;
}

// ── card de resultado ─────────────────────────────────────────────────────────

function ResultCard({ label, value, unit, color, dec = 1, destaque }) {
  return (
    <div className={`fv-card${destaque ? " fv-card-destaque" : ""}`} style={{ borderTop: `3px solid ${color}` }}>
      <div className="fv-card-label">{label}</div>
      <div className="fv-card-value" style={{ color }}>
        {fmt(value, dec)}
        {unit && <span className="fv-card-unit"> {unit}</span>}
      </div>
    </div>
  );
}

// ── linha do tempo das etapas ─────────────────────────────────────────────────

function LinhaDoTempo({ etapas, atual }) {
  if (!etapas?.length) {
    return <div className="fv-chart-empty">Inicie o ensaio no twin 3D para acompanhar as etapas.</div>;
  }

  // a barra mede do início da 1ª etapa até agora — o ensaio pode ter começado
  // alguns segundos depois do relógio zerar
  const base = etapas[0].inicio;
  const fim = etapas[etapas.length - 1].fim;
  const total = Math.max(fim - base, 1);
  const emAndamento = atual?.etapa;
  // Etapas do ensaio que ainda não aconteceram: mostradas apagadas, para dar a
  // noção de "o que falta" além do "por onde passou".
  const previstas = [1, 2, 3, 4].filter((e) => !etapas.some((s) => s.etapa === e));

  return (
    <div className="md-card">
      <div className="md-card-title">
        Etapas do ensaio
        <span className="md-card-title-sub">
          {atual?.concluido ? `concluído em ${mmss(total)}` : `em andamento — ${mmss(total)}`}
        </span>
      </div>

      <div className="fv-tl-head">
        {atual?.concluido
          ? "O ensaio terminou sozinho: o Δpeso chegou a zero, ou seja, o betume acabou."
          : "As etapas se formam conforme o ensaio corre. Ele termina quando o Δpeso zerar."}
      </div>

      <div className="fv-tl">
        <div className="fv-tl-bar">
          {etapas.map((s, i) => {
            const largura = (s.duracao / total) * 100;
            const cor = (ETAPAS[s.etapa] || ETAPAS[0]).cor;
            const ativa = s.etapa === emAndamento && !atual?.concluido;
            return (
              <div
                key={i}
                className={`fv-tl-seg${ativa ? " fv-tl-seg-ativa" : ""}`}
                style={{ width: `${largura}%`, background: cor }}
                title={`${s.label}: ${mmss(s.inicio - base)} → ${mmss(s.fim - base)} (${mmss(s.duracao)})`}
              >
                {largura > 12 && <span className="fv-tl-seg-txt">{s.label}</span>}
              </div>
            );
          })}
        </div>

        <div className="fv-tl-eixo">
          <span>0:00</span>
          <span>{mmss(total)}</span>
        </div>
        {/* eixo relativo ao início do ensaio (base), não ao relógio do CLP */}

        <div className="fv-tl-legenda">
          {etapas.map((s, i) => (
            <span key={i} className="fv-tl-item">
              <i style={{ background: (ETAPAS[s.etapa] || ETAPAS[0]).cor }} />
              {s.label}
              <small>{mmss(s.duracao)}</small>
            </span>
          ))}
          {previstas.map((e) => (
            <span key={`p${e}`} className="fv-tl-item fv-tl-item-futura">
              <i style={{ background: "#d1d5db" }} />
              {ETAPAS[e].label}
              <small>—</small>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── comparativo da balança ────────────────────────────────────────────────────

function Balanca({ atual }) {
  const ini = atual?.peso_inicial_g ?? 0;
  const at  = atual?.peso_atual_g ?? 0;
  const perdido = atual?.peso_perdido_g ?? 0;
  const pct = atual?.perda_massa_pct ?? 0;
  const retidoPct = ini > 0 ? Math.max(0, Math.min((at / ini) * 100, 100)) : 100;

  return (
    <div className="md-card">
      <div className="md-card-title">
        Balança — teor de betume
        <span className="md-card-title-sub">peso inicial × peso atual</span>
      </div>

      <div className="fv-bal">
        <div className="fv-bal-nums">
          <div className="fv-bal-item">
            <span className="fv-bal-label">Peso inicial</span>
            <span className="fv-bal-value">{fmt(ini, 1)}<small> g</small></span>
          </div>
          <div className="fv-bal-arrow">→</div>
          <div className="fv-bal-item">
            <span className="fv-bal-label">Peso atual</span>
            <span className="fv-bal-value fv-bal-atual">{fmt(at, 1)}<small> g</small></span>
          </div>
          <div className="fv-bal-item fv-bal-delta">
            <span className="fv-bal-label">Perdeu</span>
            <span className="fv-bal-value" style={{ color: "#d97706" }}>
              −{fmt(perdido, 1)}<small> g</small>
            </span>
          </div>
          <div className="fv-bal-item">
            <span className="fv-bal-label">Teor de betume</span>
            <span className="fv-bal-value" style={{ color: "#d97706" }}>
              {fmt(pct, 2)}<small> %</small>
            </span>
          </div>
        </div>

        {/* barra: massa retida (verde) sobre o total inicial (âmbar = perdido) */}
        <div className="fv-bal-bar" title={`${fmt(retidoPct, 1)}% da massa inicial`}>
          <div className="fv-bal-bar-fill" style={{ width: `${retidoPct}%` }} />
        </div>
        <div className="fv-bal-legend">
          <span><i style={{ background: "#16a34a" }} />agregado (massa retida)</span>
          <span><i style={{ background: "#f59e0b" }} />betume queimado</span>
        </div>
      </div>
    </div>
  );
}

// ── curva do ensaio: temperatura × tempo + peso da amostra ────────────────────
//
// Um gráfico só, no formato TGA (termogravimetria): tempo no eixo X, temperatura no
// eixo Y ESQUERDO (câmara + amostra) e o peso da amostra numa curva verde descendente
// no eixo Y DIREITO — a "linha que passa no meio" enquanto o forno aquece e o betume
// queima. Os dois eixos são escalas diferentes de propósito (°C e g); para o leitor
// nunca confundir qual curva usa qual escala, o eixo direito é pintado de VERDE (a cor
// do peso) e a massa ganha área preenchida, enquanto o esquerdo fica neutro com as duas
// linhas de temperatura. É a convenção clássica de curva de perda ao fogo.

const MAX_AMOSTRAS = 160;

function reamostrar(curva, alvo = MAX_AMOSTRAS) {
  if (curva.length <= alvo) return curva;
  const passo = (curva.length - 1) / (alvo - 1);
  return Array.from({ length: alvo }, (_, i) => curva[Math.round(i * passo)]);
}

// Um único tooltip para as três séries no mesmo instante de tempo.
const TooltipCombinado = ({ active, payload }) => {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="fv-chart-tooltip">
      <div className="fv-tt-x">{mmss(d.t)} de ensaio</div>
      <div className="fv-tt-camara">câmara {fmt(d.camara, 1)} °C</div>
      <div className="fv-tt-amostra">amostra {fmt(d.amostra, 1)} °C</div>
      <div className="fv-tt-massa">peso {fmt(d.peso, 1)} g</div>
      {d.potencia != null && <div className="fv-tt-pot">{fmt(d.potencia, 0)} W</div>}
    </div>
  );
};

function CurvaEnsaio({ curva, setpoint, etapas, ventoinhaOn, pesoInicial }) {
  if (!curva?.length) {
    return <div className="fv-chart-empty">Inicie o ensaio no twin 3D para ver a curva.</div>;
  }

  const amostras = reamostrar(curva);
  const last = amostras.length - 1;
  const tMax = amostras[last]?.t ?? 0;
  const dominioT = [0, tMax || "dataMax"];

  // Eixo direito (peso): a queda é de só ~8% (500 -> ~460 g). Numa base 0..500 g a curva
  // ficaria colada no topo e a queima sumiria; então o eixo dá zoom na faixa REAL dos
  // dados, arredondada a 10 g. Os ticks (…,470,480,490,500) deixam a escala explícita —
  // é um recorte, não um exagero.
  const pesos = amostras.map((p) => p.peso).filter((v) => v != null);
  const pMax = pesoInicial ?? (pesos.length ? Math.max(...pesos) : 500);
  const pMin = pesos.length ? Math.min(...pesos) : pMax;
  const pLo = Math.max(0, Math.floor((pMin - 5) / 10) * 10);
  const pHi = Math.ceil(pMax / 10) * 10;
  const dominioP = pHi > pLo ? [pLo, pHi] : [0, pMax || 500];

  // Só o último ponto de cada série recebe um marcador — são os "3 pontos" que fixam o
  // valor atual da câmara, da amostra e do peso. Os demais ficam como linha limpa.
  const pontoAtual = (cor) => (props) =>
    props.index === last && props.cx != null && props.cy != null ? (
      <circle key={props.key} cx={props.cx} cy={props.cy} r={4.5}
              fill={cor} stroke="#ffffff" strokeWidth={1.5} />
    ) : null;

  // Anotações de contexto. A combustão vai do início da queima até o ensaio concluir
  // (o mock entra no patamar ainda queimando); enquanto não concluiu, segue até o fim
  // dos dados. As marcas da ventoinha vêm da API já detectadas antes do downsample.
  const eQueima = (etapas || []).find((e) => e.etapa === 2);
  const eConcl  = (etapas || []).find((e) => e.etapa === 4);
  const combustao = eQueima
    ? { inicio: eQueima.inicio, fim: eConcl ? eConcl.inicio : tMax }
    : null;
  const ventos = (ventoinhaOn || []).filter((t) => t >= 0 && t <= tMax);

  return (
    <div className="fv-chart-single">
      <ResponsiveContainer width="100%" height={360}>
        <ComposedChart data={amostras} margin={{ top: 16, right: 12, left: 8, bottom: 28 }}>
          <CartesianGrid stroke="#f3f4f6" vertical={false} />

          <XAxis dataKey="t" type="number" domain={dominioT}
                 tick={{ fontSize: 11, fill: "#9ca3af" }} tickFormatter={mmss}
                 axisLine={{ stroke: "#e5e7eb" }} tickLine={false}
                 label={{ value: "Tempo de ensaio (mm:ss)", position: "insideBottom",
                          offset: -16, fontSize: 11, fill: "#6b7280" }} />

          {/* Y esquerdo — temperatura (neutro: serve às duas linhas de °C) */}
          <YAxis yAxisId="temp" width={48} domain={[0, "auto"]}
                 tick={{ fontSize: 11, fill: "#9ca3af" }} axisLine={false} tickLine={false}
                 label={{ value: "Temperatura (°C)", angle: -90, position: "insideLeft",
                          offset: 16, fontSize: 11, fill: "#6b7280",
                          style: { textAnchor: "middle" } }} />

          {/* Y direito — peso da amostra (verde: amarrado à curva de massa) */}
          <YAxis yAxisId="peso" orientation="right" width={54} domain={dominioP}
                 tick={{ fontSize: 11, fill: "#16a34a" }} tickFormatter={(v) => fmt(v, 0)}
                 axisLine={{ stroke: "#16a34a" }} tickLine={{ stroke: "#16a34a" }}
                 label={{ value: "Peso da amostra (g)", angle: 90, position: "insideRight",
                          offset: 8, fontSize: 11, fill: "#16a34a",
                          style: { textAnchor: "middle" } }} />

          <Tooltip content={<TooltipCombinado />} cursor={{ stroke: "#d1d5db", strokeWidth: 1 }} />
          <Legend verticalAlign="top" align="right" height={26}
                  iconType="plainline" wrapperStyle={{ fontSize: 12 }} />

          {combustao && combustao.fim > combustao.inicio && (
            <ReferenceArea yAxisId="temp" x1={combustao.inicio} x2={combustao.fim}
              fill={ETAPAS[2].cor} fillOpacity={0.07} stroke="none"
              label={{ value: `◀ Combustão · ${mmss(combustao.fim - combustao.inicio)} ▶`,
                       position: "insideTop", fontSize: 10, fill: ETAPAS[2].cor }} />
          )}

          {ventos.map((t, i) => (
            <ReferenceLine key={`v${i}`} yAxisId="temp" x={t}
              stroke="#6b7280" strokeDasharray="3 3" strokeOpacity={0.7}
              label={i === 0 ? { value: "❋ ventoinha", position: "insideBottomLeft",
                                 fontSize: 10, fill: "#6b7280" } : undefined} />
          ))}

          {setpoint > 0 && (
            <ReferenceLine yAxisId="temp" y={setpoint} stroke="#dc2626" strokeDasharray="5 4"
              label={{ value: `setpoint ${fmt(setpoint, 0)} °C`, position: "insideTopRight",
                       fontSize: 10, fill: "#dc2626" }} />
          )}

          {/* Temperatura: câmara (linha grossa) e amostra (linha fina) no mesmo eixo °C. */}
          <Line yAxisId="temp" dataKey="camara" name="câmara (°C)" type="monotone"
                stroke="#ea580c" strokeWidth={2.5} dot={pontoAtual("#ea580c")}
                activeDot={{ r: 5 }} isAnimationActive={false} connectNulls />
          <Line yAxisId="temp" dataKey="amostra" name="amostra (°C)" type="monotone"
                stroke="#0891b2" strokeWidth={2} dot={pontoAtual("#0891b2")}
                activeDot={{ r: 5 }} isAnimationActive={false} connectNulls />

          {/* Peso da amostra: a linha verde que cruza o gráfico (eixo direito, em g).
              Linha, não área — para não lavar o fundo; é a métrica-destaque do ensaio. */}
          <Line yAxisId="peso" dataKey="peso" name="peso da amostra (g)" type="monotone"
                stroke="#16a34a" strokeWidth={3} dot={pontoAtual("#16a34a")}
                activeDot={{ r: 5 }} isAnimationActive={false} connectNulls />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

// ── corpo da tela do Forno Mufla ──────────────────────────────────────────────

export default function FornoView({ data }) {
  const forno = data.forno;
  const atual = forno?.atual;
  const est   = estadoForno(atual);
  const taxa  = forno?.taxa_c_min ?? 0;

  return (
    <div className="fv-root">

      {/* Faixa de estado + macros */}
      <div className="fv-status-strip">
        <div className="fv-status-main">
          <span className="fv-status-badge" style={{ color: est.color, background: est.bg }}>
            <span className={`fv-status-dot${est.pulse ? " fv-status-dot-pulse" : ""}`} style={{ background: est.color }} />
            {est.label}
          </span>
          {atual?.ventoinha && (
            <span className="fv-tag-vent">❋ Exaustão ligada</span>
          )}
        </div>

        <div className="fv-macros">
          <div className="fv-macro">
            <span className="fv-macro-label">Câmara</span>
            <span className="fv-macro-value">{fmt(atual?.temperatura_c, 1)}<small> °C</small></span>
          </div>
          <div className="fv-macro">
            <span className="fv-macro-label">Setpoint</span>
            <span className="fv-macro-value">{fmt(atual?.setpoint_c, 0)}<small> °C</small></span>
          </div>
          <div className="fv-macro">
            <span className="fv-macro-label">Taxa</span>
            <span className="fv-macro-value">{fmt(taxa, 1)}<small> °C/min</small></span>
          </div>
          <div className="fv-macro">
            <span className="fv-macro-label">Tempo de ensaio</span>
            <span className="fv-macro-value">{mmss(atual?.tempo_s)}</span>
          </div>
        </div>
      </div>

      {/* Cards */}
      <div className="fv-cards">
        <ResultCard label="TEOR DE BETUME"   value={atual?.perda_massa_pct} unit="%"  color="#d97706" dec={2} destaque />
        <ResultCard label="TEMP. DA AMOSTRA" value={atual?.temp_amostra_c} unit="°C" color="#0891b2" dec={1} />
        <ResultCard label="POTÊNCIA"         value={atual?.potencia_w}     unit="W"  color="#dc2626" dec={0} />
        <ResultCard label="ENERGIA FORNECIDA" value={atual?.energia_kj}    unit="kJ" color="#7c3aed" dec={0} />
        <ResultCard label="PESO ATUAL"       value={atual?.peso_atual_g}   unit="g"  color="#16a34a" dec={1} />
        <ResultCard label="TAXA DE QUEIMA"   value={atual ? atual.taxa_betume * 100 : null} unit="%" color="#6b7280" dec={0} />
      </div>

      {/* Linha do tempo das etapas */}
      <LinhaDoTempo etapas={forno?.etapas} atual={atual} />

      {/* Curva do ensaio: temperatura e peso no mesmo eixo de tempo */}
      <div className="md-card">
        <div className="md-card-title">
          Temperatura e peso da amostra × tempo
          <span className="md-card-title-sub">
            {atual?.concluido ? "ensaio concluído — betume esgotado"
              : atual?.rodando ? "ao vivo" : "último ensaio"}
          </span>
        </div>
        <CurvaEnsaio
          curva={forno?.curva}
          setpoint={atual?.setpoint_c}
          etapas={forno?.etapas}
          ventoinhaOn={forno?.ventoinha_on}
          pesoInicial={atual?.peso_inicial_g}
        />
      </div>

      {/* Balança */}
      <Balanca atual={atual} />

    </div>
  );
}
