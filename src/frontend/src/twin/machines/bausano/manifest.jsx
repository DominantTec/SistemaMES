// Manifesto do twin da Extrusora Bausano: lista de peças + como o dado do PCP vira frame,
// como cada peça deriva seu estado (ok/warn/fault) e quais são os KPIs macro.
// O núcleo (twin/core) não sabe nada disto — só consome este contrato.
import { piorStatus, clamp } from "../../core/health";
import { LIM, MAX_MOTORES, NZ, ORIGEM, motorZ } from "./geometry";
import Motor from "./parts/Motor";
import Gearbox from "./parts/Gearbox";
import Barrel from "./parts/Barrel";
import Zone from "./parts/Zone";
import Hopper from "./parts/Hopper";
import Die from "./parts/Die";
import Perfil from "./parts/Perfil";
import Bancada from "./parts/Bancada";

// ── frame ──────────────────────────────────────────────────────────────────────

const I0 = 18, K_I = 2.4;               // mesmo modelo de corrente do mock/CLP
const KQ = 2.6;                          // kg/h por RPM de rosca (estimativa, ver physics do backend)
const KW_POR_A = Math.sqrt(3) * 0.38 * 0.85;

/** Inverte I = I0 + k·R·r·(0.85+0.15r) para estimar a rotação quando o CLP não publica RPM. */
function rpmDeCorrente(a) {
  if (!(a > 1)) return 0;
  const x = Math.max(0, (a - I0) / (K_I * LIM.RPM_NOM));
  const r = (-0.85 + Math.sqrt(0.7225 + 0.6 * x)) / 0.3;
  return Math.max(0, r * LIM.RPM_NOM);
}

/** `data` do WebSocket de detalhe da máquina → frame normalizado (arrays de tamanho fixo). */
export function toFrame(data) {
  const b = data?.bausano;
  if (!b?.atual) return null;
  const a = b.atual;
  const nMotores = a.num_motores || MAX_MOTORES;
  const motores = Array.from({ length: MAX_MOTORES }, (_, i) => {
    const cur = i < nMotores ? b.motores?.[i] ?? 0 : 0;
    const rpm = i < nMotores ? a.rpms?.[i] ?? rpmDeCorrente(cur) : 0;
    return { a: cur, rpm };
  });
  const zonas = Array.from({ length: NZ }, (_, i) => ({
    pv: b.zonas?.[i]?.pv ?? 25,
    sp: b.zonas?.[i]?.sp ?? 25,
  }));
  const rpmTotal = motores.reduce((s, m) => s + m.rpm, 0);
  const corrTotal = motores.reduce((s, m) => s + m.a, 0);
  return {
    etapa: a.etapa ?? 0,
    produzindo: !!a.produzindo,
    aviso: !!a.aviso,
    parada: !!a.parada,
    nMotores,
    nZonas: a.num_zonas || NZ,
    pressao: a.pressao_bar ?? 0,
    forca: a.forca_kn ?? 0,
    ton: a.tonelada_atual ?? 0,
    tempo: a.tempo_s ?? 0,
    motores,
    zonas,
    tMedia: zonas.reduce((s, z) => s + z.pv, 0) / NZ,
    vazao: a.vazao_kg_h ?? KQ * rpmTotal,
    kw: a.potencia_kw ?? KW_POR_A * corrTotal,
  };
}

// ── derivação de estado por peça ───────────────────────────────────────────────

const f0 = (v) => (v == null || Number.isNaN(v) ? "—" : Math.round(v).toLocaleString("pt-BR"));
const f1 = (v) => (v == null || Number.isNaN(v) ? "—" : v.toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));

function deriveMotor(f, i) {
  const m = f.motores[i];
  const ativos = f.motores.slice(0, f.nMotores).filter((x) => x.a > 1);
  const media = ativos.length ? ativos.reduce((s, x) => s + x.a, 0) / ativos.length : 0;
  const desvio = media > 0 && m.a > 1 ? (m.a - media) / media : 0;
  let status = "ok";
  if (m.a > 1) {
    if (m.a > LIM.I_NOM * 1.15 || Math.abs(desvio) > 0.25) status = "fault";
    else if (m.a > LIM.I_NOM * 1.05 || Math.abs(desvio) > 0.12) status = "warn";
  }
  const saude = m.a > 1
    ? Math.round(100 - clamp(Math.abs(desvio) * 250, 0, 60) - clamp((m.a / LIM.I_NOM - 0.9) * 200, 0, 40))
    : 100;
  return {
    status, saude, visible: i < f.nMotores,
    metrics: [
      { rotulo: "Corrente", valor: f1(m.a), un: "A" },
      { rotulo: "Rotação", valor: f1(m.rpm), un: "RPM" },
      { rotulo: "Carga", valor: f0((m.a / LIM.I_NOM) * 100), un: "% da nominal" },
      { rotulo: "Desvio vs. média", valor: `${desvio >= 0 ? "+" : ""}${f1(desvio * 100)}`, un: "%" },
    ],
  };
}

function deriveZona(f, i) {
  const z = f.zonas[i];
  const d = z.pv - z.sp;
  let status = "ok";
  if (f.etapa >= 2) {
    if (d > LIM.ZONA_FALHA) status = "fault";
    else if (d > LIM.ZONA_AVISO || (f.etapa === 3 && d < -10)) status = "warn";
  }
  return {
    status, saude: Math.round(100 - clamp(Math.abs(d) * 4, 0, 100)),
    metrics: [
      { rotulo: "Temperatura (PV)", valor: f1(z.pv), un: "°C" },
      { rotulo: "Setpoint (SP)", valor: f1(z.sp), un: "°C" },
      { rotulo: "Desvio", valor: `${d >= 0 ? "+" : ""}${f1(d)}`, un: "°C" },
    ],
  };
}

export function deriveAll(f) {
  const out = {};
  const mot = [];
  for (let i = 0; i < MAX_MOTORES; i++) {
    out[`motor-${i + 1}`] = deriveMotor(f, i);
    if (i < f.nMotores) mot.push(out[`motor-${i + 1}`].status);
  }
  const zon = [];
  for (let i = 0; i < NZ; i++) {
    out[`zona-${i + 1}`] = deriveZona(f, i);
    zon.push(out[`zona-${i + 1}`].status);
  }
  const noSp = f.zonas.filter((z) => Math.abs(z.pv - z.sp) <= 3).length;

  const pMax = Math.max(0, ...f.motores.map((m) => m.a));
  out.reducao = {
    status: piorStatus(mot) === "fault" ? "warn" : piorStatus(mot),
    metrics: [
      { rotulo: "Potência", valor: f0(f.kw), un: "kW" },
      { rotulo: "Corrente total", valor: f1(f.motores.reduce((s, m) => s + m.a, 0)), un: "A" },
      { rotulo: "Maior corrente", valor: f1(pMax), un: "A" },
    ],
  };
  out.canhao = {
    status: piorStatus(zon) === "fault" ? "warn" : piorStatus(zon),
    metrics: [
      { rotulo: "Temp. média", valor: f1(f.tMedia), un: "°C" },
      { rotulo: "Zonas no setpoint", valor: `${noSp}/${NZ}` },
    ],
  };
  const pressStatus = f.parada || f.pressao >= LIM.PRESSAO_PARADA ? "fault"
    : f.pressao >= LIM.PRESSAO_ATENCAO ? "warn" : "ok";
  out.cabeca = {
    status: pressStatus,
    metrics: [
      { rotulo: "Pressão", valor: f0(f.pressao), un: "bar" },
      { rotulo: "Força", valor: f0(f.forca), un: "kN" },
      { rotulo: "Tonelada", valor: f1(f.ton), un: "t" },
      { rotulo: "Margem até parada", valor: f0(Math.max(0, LIM.PRESSAO_PARADA - f.pressao)), un: "bar" },
    ],
  };
  out.alimentacao = { status: "ok", metrics: [{ rotulo: "Vazão estimada", valor: f0(f.vazao), un: "kg/h" }] };
  out.perfil = {
    status: "ok",
    metrics: [
      { rotulo: "Vazão estimada", valor: f0(f.vazao), un: "kg/h" },
      { rotulo: "Situação", valor: f.produzindo ? "Extrudando" : "Parado" },
    ],
  };
  out.bancada = { status: "ok", metrics: [] };
  return out;
}

// ── peças ──────────────────────────────────────────────────────────────────────

const motores = Array.from({ length: MAX_MOTORES }, (_, i) => ({
  id: `motor-${i + 1}`, index: i, label: `Motor ${i + 1}`, group: "Acionamento",
  Model: Motor, explode: [-1.6, 0.35, motorZ(i) * 0.7], focusScale: 1.7, focusLift: 0.4,
  desc: "Motor de acionamento da rosca, com inversor de frequência. Selecione para abrir a carcaça e ver estator, enrolamentos e rotor.",
  specs: [{ k: "Corrente nominal", v: `${LIM.I_NOM} A` }, { k: "Rotação nominal", v: `${LIM.RPM_NOM} RPM` }],
  spark: { rotulo: "Corrente", un: "A", pick: (f) => f.motores[i].a, warn: LIM.I_NOM * 1.05, fault: LIM.I_NOM * 1.15 },
}));

const zonas = Array.from({ length: NZ }, (_, i) => ({
  id: `zona-${i + 1}`, index: i, label: `Zona ${i + 1}`, chip: `${i + 1}`, group: "Canhão",
  Model: Zone, explode: [0, 1.15 + (i % 2) * 0.55, 0],
  desc: i === 0
    ? "Garganta de alimentação — normalmente a zona mais fria (refrigerada)."
    : `Zona de aquecimento ${i + 1} de ${NZ}, da alimentação até a cabeça.`,
  spark: { rotulo: "Temperatura", un: "°C", pick: (f) => f.zonas[i].pv, ref: (f) => f.zonas[i].sp },
}));

export const parts = [
  { id: "bancada", label: "Bancada", group: "Estrutura", Model: Bancada, selectable: false, explode: [0, -0.5, 0] },
  ...motores,
  {
    id: "reducao", label: "Caixa de engrenagens", group: "Acionamento", Model: Gearbox, explode: [-0.5, 0, 0], focusScale: 1.3, focusLift: 0.5,
    desc: "Recebe os motores e transmite o torque à rosca. Selecione para abrir a tampa e ver os pinhões.",
    spark: { rotulo: "Potência", un: "kW", pick: (f) => f.kw },
  },
  {
    id: "canhao", label: "Canhão (barril)", group: "Canhão", Model: Barrel, explode: [0, -0.35, 0],
    desc: "Barril com 18 zonas de aquecimento, da alimentação à cabeça.",
    spark: { rotulo: "Temp. média", un: "°C", pick: (f) => f.tMedia },
  },
  ...zonas,
  {
    id: "alimentacao", label: "Alimentação", group: "Processo", Model: Hopper, explode: [0, 1.6, 0],
    desc: "Funil e garganta de alimentação do material.",
    spark: { rotulo: "Vazão estimada", un: "kg/h", pick: (f) => f.vazao },
  },
  {
    id: "cabeca", label: "Cabeça / matriz", group: "Processo", Model: Die, explode: [1.5, 0, 0],
    desc: "Molda o perfil. Pressão acima do limite trava a máquina (alarme de parada).",
    specs: [{ k: "Pressão de parada", v: `${LIM.PRESSAO_PARADA} bar` }, { k: "Atenção a partir de", v: `${LIM.PRESSAO_ATENCAO} bar` }],
    spark: { rotulo: "Pressão", un: "bar", pick: (f) => f.pressao, warn: LIM.PRESSAO_ATENCAO, fault: LIM.PRESSAO_PARADA },
  },
  {
    id: "perfil", label: "Perfil extrudado", group: "Processo", Model: Perfil, explode: [3.2, 0, 0],
    desc: "Saída do processo: o perfil cresce a partir da matriz quando a máquina entra em produção.",
    spark: { rotulo: "Vazão estimada", un: "kg/h", pick: (f) => f.vazao },
  },
];

// ── estado geral e KPIs ────────────────────────────────────────────────────────

const ETAPAS = { 0: "Parada", 1: "Aquecendo o canhão", 2: "Perfil pronto", 3: "Em produção", 4: "Alarme de parada" };

export function estado(f) {
  if (f.parada) return { label: "Alarme de parada", tone: "fault" };
  if (f.aviso) return { label: "Alarme de aviso", tone: "warn" };
  const tone = f.etapa === 3 ? "ok" : f.etapa === 0 ? "idle" : "info";
  return { label: ETAPAS[f.etapa] || "—", tone };
}

export function kpis(f, derived) {
  return [
    { rotulo: "Vazão estimada", valor: f0(f.vazao), un: "kg/h" },
    { rotulo: "Pressão da cabeça", valor: f0(f.pressao), un: "bar", status: derived.cabeca?.status },
    { rotulo: "Temp. média do canhão", valor: f0(f.tMedia), un: "°C", status: derived.canhao?.status },
    { rotulo: "Potência", valor: f0(f.kw), un: "kW" },
  ];
}

// ── simulação (what-if): alavancas, corpo da requisição e métricas do gráfico ──────

export const simulacao = {
  levers: [
    { id: "rpmPct", rotulo: "Rotação das roscas", min: 60, max: 130, step: 1, un: "%",
      detalhe: (v) => `${(LIM.RPM_NOM * v / 100).toFixed(1).replace(".", ",")} RPM por motor` },
    { id: "offsetC", rotulo: "Temperatura das zonas", min: -10, max: 15, step: 1, un: "°C", sinal: true,
      detalhe: (v) => (v === 0 ? "setpoints atuais" : `${v > 0 ? "+" : ""}${v} °C em todas as zonas`) },
    { id: "offsetFerC", rotulo: "Temperatura da ferramenta (extra)", min: -10, max: 15, step: 1, un: "°C", sinal: true,
      detalhe: (v) => (v === 0 ? "sem ajuste extra" : `${v > 0 ? "+" : ""}${v} °C a mais só nas zonas 11–18`) },
    { id: "alimPct", rotulo: "Alimentação do dosador", min: 40, max: 100, step: 1, un: "%",
      detalhe: (v) => (v >= 100 ? "a rosca enche por completo" : `rosca ${100 - v}% vazia: vazão e pressão caem`) },
    { id: "viscPct", rotulo: "Viscosidade do material", min: 85, max: 115, step: 1, un: "%", soSimulacao: true,
      detalhe: (v) => (v === 100 ? "material de projeto" : v > 100 ? "lote mais viscoso: a pressão sobe" : "lote mais fluido: a pressão cai") },
  ],
  motores: { rotulo: "Motores ativos" },
  toBody: (c) => ({ rpm_pct: c.rpmPct, offset_c: c.offsetC, motores_ativos: c.motoresAtivos,
                    horizonte_min: c.horizonteMin, partida: c.partida, offset_ferramenta_c: c.offsetFerC,
                    alimentacao_pct: c.alimPct, viscosidade_pct: c.viscPct }),
  metricas: [
    { id: "vazao", rotulo: "Vazão", un: "kg/h", pick: (f) => f.vazao },
    { id: "kg", rotulo: "Produção acumulada", un: "kg", pick: (f) => f.kg ?? 0 },
    { id: "pressao", rotulo: "Pressão", un: "bar", pick: (f) => f.pressao, limite: LIM.PRESSAO_PARADA },
    { id: "temp", rotulo: "Temperatura", un: "°C", pick: (f) => f.tMedia },
    { id: "kw", rotulo: "Potência", un: "kW", pick: (f) => f.kw },
  ],
  endpoints: { simular: (id) => `/api/twin/${id}/simular`, otimizar: (id) => `/api/twin/${id}/otimizar` },
};

// Ações de demonstração (só em máquina virtual): o backend traduz para códigos do CLP simulado.
export const demo = [
  { acao: "falha_motor", rotulo: "Falha gradual em um motor", escolha: { n: (f) => f?.nMotores || 4 } },
  { acao: "superaquecer_zona", rotulo: "Superaquecer uma zona", escolha: { n: () => NZ } },
  { acao: "aviso", rotulo: "Alarme de aviso" },
  { acao: "parada", rotulo: "Alarme de parada" },
  { acao: "limpar_falhas", rotulo: "Limpar falhas dos motores" },
  { acao: "reset", rotulo: "Reset de alarmes" },
  { acao: "partida", rotulo: "Dar partida" },
  { acao: "parar", rotulo: "Parar a máquina" },
];

export default {
  id: "bausano",
  tipo: "Extrusora Bausano",
  nome: "Extrusora Bausano",
  origin: ORIGEM,
  home: { pos: [8.8, 5.6, 12.8], target: [0.2, 1.7, 0] },
  parts, toFrame, deriveAll, estado, kpis, simulacao, demo,
};
