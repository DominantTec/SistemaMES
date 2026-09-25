import { useState, useEffect, useCallback } from "react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine,
} from "recharts";
import ExcelJS from "exceljs";
import { apiFetch } from "../../services/api";
import "./ExtrusoraBausanoView.css";

// Etapas publicadas pelo CLP em D0. Mesma cor no badge e nos cards.
const ETAPAS = {
  0: { label: "Parado",              cor: "#6b7280" },
  1: { label: "Aquecendo o canhão",  cor: "#ea580c" },
  2: { label: "Perfil pronto",       cor: "#d97706" },
  3: { label: "Produzindo",          cor: "#16a34a" },
  4: { label: "Alarme de parada",    cor: "#dc2626" },
};

// ── helpers ───────────────────────────────────────────────────────────────────

function fmt(v, dec = 1) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("pt-BR", {
    minimumFractionDigits: dec, maximumFractionDigits: dec,
  });
}

function fmtDT(iso) {
  if (!iso) return "—";
  try { return new Date(iso).toLocaleString("pt-BR"); } catch { return iso; }
}

function fmtDur(s) {
  if (s === null || s === undefined || isNaN(s)) return "em andamento";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60), r = Math.round(s % 60);
  return `${m}min ${r}s`;
}

function toLocalDT(date) {
  const p = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}T${p(date.getHours())}:${p(date.getMinutes())}`;
}

function estadoBausano(atual) {
  if (!atual) return { label: "SEM DADOS", color: "#6b7280", bg: "#f3f4f6", pulse: false };
  if (atual.parada) return { label: "ALARME DE PARADA", color: "#dc2626", bg: "#fee2e2", pulse: true };
  if (atual.aviso)  return { label: "ALARME DE AVISO",   color: "#d97706", bg: "#fef3c7", pulse: true };
  const e = ETAPAS[atual.etapa] || ETAPAS[0];
  const bg = { 0: "#f3f4f6", 1: "#ffedd5", 2: "#fef3c7", 3: "#dcfce7", 4: "#fee2e2" }[atual.etapa] || "#f3f4f6";
  return { label: e.label.toUpperCase(), color: e.cor, bg, pulse: atual.etapa === 1 || atual.etapa === 3 };
}

// ── cards ─────────────────────────────────────────────────────────────────────

function Card({ label, value, unit, color, dec = 1, destaque }) {
  return (
    <div className={`eb-card${destaque ? " eb-card-destaque" : ""}`} style={{ borderTop: `3px solid ${color}` }}>
      <div className="eb-card-label">{label}</div>
      <div className="eb-card-value" style={{ color }}>
        {fmt(value, dec)}
        {unit && <span className="eb-card-unit"> {unit}</span>}
      </div>
    </div>
  );
}

// ── zonas do canhão (até 18) ───────────────────────────────────────────────────

const TOL_ZONA = 3;

// Cor por status: compara o PV ao setpoint/aviso/parada configurados (ou aos
// defaults vindos do backend). Puramente visual — não é o alarme real da máquina.
function corZona(pv, cfg) {
  if (pv === null || pv === undefined || isNaN(pv) || !cfg) {
    return { cor: "#9ca3af", bg: "#f3f4f6", pulse: false };
  }
  const { setpoint: sp, aviso, parada } = cfg;
  if (parada != null && pv >= parada) return { cor: "#dc2626", bg: "#fee2e2", pulse: true };
  if (aviso  != null && pv >= aviso)  return { cor: "#ea580c", bg: "#ffedd5", pulse: false };
  if (sp != null && Math.abs(pv - sp) <= TOL_ZONA) return { cor: "#16a34a", bg: "#f0fdf4", pulse: false };
  if (sp != null && pv > sp + TOL_ZONA) return { cor: "#d97706", bg: "#fef3c7", pulse: false };
  return { cor: "#3b82f6", bg: "#eff6ff", pulse: false };
}

function ZonasCanhao({ zonas, config, selecionada, onSelect }) {
  if (!zonas?.length) return null;
  const cfgPorZona = Object.fromEntries((config || []).map((c) => [c.zona, c]));
  return (
    <div className="md-card">
      <div className="md-card-title">
        Zonas do canhão
        <span className="md-card-title-sub">alimentação → cabeça · clique numa zona para configurar e ver o gráfico</span>
      </div>
      <div className="eb-zonas">
        {zonas.map((z) => {
          const cfg = cfgPorZona[z.n];
          const cor = corZona(z.pv, cfg);
          const sel = selecionada === z.n;
          const alvo = cfg?.parada ?? (cfg?.setpoint != null ? cfg.setpoint + 20 : null);
          const fracao = alvo ? Math.max(0.03, Math.min(1, (z.pv - 25) / (alvo - 25))) : 0.03;
          return (
            <button
              key={z.n}
              type="button"
              className={`eb-zona${sel ? " eb-zona-sel" : ""}${cor.pulse ? " eb-zona-pulse" : ""}`}
              style={{ borderColor: cor.cor, background: cor.bg }}
              onClick={() => onSelect?.(z.n)}
            >
              <div className="eb-zona-n">Z{z.n}</div>
              <div className="eb-zona-gauge">
                <div className="eb-zona-gauge-fill" style={{ height: `${fracao * 100}%`, background: cor.cor }} />
              </div>
              <div className="eb-zona-pv" style={{ color: cor.cor }}>{fmt(z.pv, 0)}</div>
              <div className="eb-zona-sp">SP {fmt(z.sp, 0)}</div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── gráfico + configuração da zona selecionada ──────────────────────────────────

function ZonaChart({ machineId, zona, cfg }) {
  const [curva, setCurva] = useState([]);
  const [carregando, setCarregando] = useState(true);

  useEffect(() => {
    let vivo = true;
    setCarregando(true);
    async function carregar() {
      try {
        const r = await apiFetch(`/api/machines/${machineId}/bausano/zona/${zona}/curva?minutos=15`);
        const d = await r.json();
        if (vivo) setCurva(Array.isArray(d) ? d : []);
      } catch {
        // mantém a última curva boa em caso de falha pontual de rede
      } finally {
        if (vivo) setCarregando(false);
      }
    }
    carregar();
    const id = setInterval(carregar, 8000);
    return () => { vivo = false; clearInterval(id); };
  }, [machineId, zona]);

  if (carregando && curva.length === 0) return <div className="eb-vazio">Carregando…</div>;
  if (curva.length === 0) return <div className="eb-vazio">Sem telemetria recente para esta zona.</div>;

  const agora = Date.now();
  const inicio = agora - 15 * 60 * 1000;
  // Eixo X em minutos decorridos dentro da janela (0 = início da janela · 15 = agora),
  // não em horário de relógio — o pedido foi "sempre os últimos 15 min, começando do 0".
  // O ponto-âncora (o mais recente ANTES da janela — ver get_bausano_zona_curva) pode
  // ser de muito antes (ex.: a zona ficou fria e parada desde a véspera): sem grampear,
  // o Recharts expande o domínio do eixo pra caber ele, esmagando a janela real de 15
  // min. Grampear no início da janela mantém a leitura "linha reta até aqui, depois o
  // real" sem distorcer a escala de tempo.
  const dados = curva.map((p) => ({
    m: (Math.max(new Date(p.t).getTime(), inicio) - inicio) / 60000,
    pv: p.pv,
  }));

  return (
    <div>
      <div className="eb-zona-chart-legenda">
        {cfg?.setpoint != null && <span><i style={{ background: "#6b7280" }} />SP {fmt(cfg.setpoint, 0)} °C</span>}
        {cfg?.aviso != null && <span><i style={{ background: "#d97706" }} />Aviso {fmt(cfg.aviso, 0)} °C</span>}
        {cfg?.parada != null && <span><i style={{ background: "#dc2626" }} />Parada {fmt(cfg.parada, 0)} °C</span>}
      </div>
      <ResponsiveContainer width="100%" height={250}>
        <LineChart data={dados} margin={{ top: 10, right: 12, left: 0, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis
            dataKey="m" type="number" domain={[0, 15]} allowDataOverflow
            ticks={[0, 5, 10, 15]} tickFormatter={(v) => `${v} min`}
            tick={{ fontSize: 11 }}
          />
          <YAxis
            domain={[20, 200]} allowDataOverflow ticks={[20, 50, 80, 110, 140, 170, 200]}
            tick={{ fontSize: 11 }} unit="°C" width={48}
          />
          <Tooltip
            labelFormatter={(v) => `há ${fmt(15 - v, 1)} min`}
            formatter={(v) => [`${fmt(v, 1)} °C`, "PV"]}
          />
          {cfg?.setpoint != null && (
            <ReferenceLine y={cfg.setpoint} stroke="#6b7280" strokeDasharray="2 2" strokeWidth={1.3} />
          )}
          {cfg?.aviso != null && (
            <ReferenceLine y={cfg.aviso} stroke="#d97706" strokeDasharray="4 3" strokeWidth={1.3} />
          )}
          {cfg?.parada != null && (
            <ReferenceLine y={cfg.parada} stroke="#dc2626" strokeDasharray="4 3" strokeWidth={1.3} />
          )}
          <Line type="monotone" dataKey="pv" stroke="#ea580c" strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function ZonaConfigPanel({ machineId, zona, cfg, onSaved }) {
  const [setpoint, setSetpoint] = useState("");
  const [aviso, setAviso] = useState("");
  const [parada, setParada] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState(null);

  useEffect(() => {
    setSetpoint(cfg?.setpoint ?? "");
    setAviso(cfg?.aviso ?? "");
    setParada(cfg?.parada ?? "");
    setErro(null);
  }, [zona, cfg]);

  async function salvar() {
    setSalvando(true); setErro(null);
    try {
      const r = await apiFetch(`/api/machines/${machineId}/bausano/zonas-config/${zona}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          setpoint: setpoint === "" ? null : Number(setpoint),
          aviso:    aviso    === "" ? null : Number(aviso),
          parada:   parada   === "" ? null : Number(parada),
        }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      onSaved?.();
    } catch (e) {
      setErro(String(e));
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="md-card eb-zona-config">
      <div className="md-card-title">Zona {zona} — configuração</div>
      <div className="eb-zona-config-fields">
        <label>
          Setpoint (°C)
          <input type="number" step="0.1" value={setpoint} onChange={(e) => setSetpoint(e.target.value)} />
        </label>
        <label>
          Aviso (°C)
          <input type="number" step="0.1" value={aviso} onChange={(e) => setAviso(e.target.value)} />
        </label>
        <label>
          Parada (°C)
          <input type="number" step="0.1" value={parada} onChange={(e) => setParada(e.target.value)} />
        </label>
      </div>
      <button className="eb-btn eb-btn-primary" onClick={salvar} disabled={salvando}>
        {salvando ? "Salvando…" : "Salvar"}
      </button>
      {erro && <div className="eb-erro">Erro ao salvar: {erro}</div>}
      <div className="eb-zona-config-hint">
        Linhas de referência no gráfico ao lado — não alteram os alarmes reais da máquina.
      </div>
    </div>
  );
}

// ── motores (2 ou 4) ───────────────────────────────────────────────────────────

function MotoresInversor({ motores }) {
  if (!motores?.length) return null;
  return (
    <div className="md-card">
      <div className="md-card-title">
        Motores — corrente no inversor
        <span className="md-card-title-sub">{motores.length} motor(es) nesta máquina</span>
      </div>
      <div className="eb-motores">
        {motores.map((a, i) => (
          <div key={i} className="eb-motor">
            <div className="eb-motor-n">MOTOR {i + 1}</div>
            <div className="eb-motor-a">{fmt(a, 1)}<small> A</small></div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── alarmes recentes ───────────────────────────────────────────────────────────

function AlarmesLista({ alarmes, vazio }) {
  if (!alarmes?.length) {
    return <div className="eb-vazio">{vazio || "Nenhum alarme disparado."}</div>;
  }
  return (
    <div className="eb-alarmes-tabela">
      <div className="eb-alarmes-head">
        <span>Tipo</span><span>Início</span><span>Fim</span><span>Duração</span>
      </div>
      {alarmes.map((a) => (
        <div key={`${a.tipo}-${a.inicio}`} className={`eb-alarmes-row eb-alarmes-${a.tipo}`}>
          <span className="eb-alarmes-tag">{a.tipo === "parada" ? "⛔ Parada" : "⚠ Aviso"}</span>
          <span>{fmtDT(a.inicio)}</span>
          <span>{a.fim ? fmtDT(a.fim) : "—"}</span>
          <span>{fmtDur(a.duracao_s)}</span>
        </div>
      ))}
    </div>
  );
}

// ── aba Tempo Real ─────────────────────────────────────────────────────────────

function AbaTempoReal({ data, machineId }) {
  const b = data.bausano;
  const atual = b?.atual;
  const est = estadoBausano(atual);
  const [zonaSelecionada, setZonaSelecionada] = useState(1);
  const [zonasConfig, setZonasConfig] = useState([]);

  const carregarConfig = useCallback(() => {
    apiFetch(`/api/machines/${machineId}/bausano/zonas-config`)
      .then((r) => r.json())
      .then((d) => setZonasConfig(Array.isArray(d) ? d : []))
      .catch(() => {});
  }, [machineId]);

  useEffect(() => { carregarConfig(); }, [carregarConfig]);

  const cfgSelecionada = zonasConfig.find((c) => c.zona === zonaSelecionada) || null;

  return (
    <div className="eb-tab-body">
      <div className="eb-status-strip">
        <div className="eb-status-main">
          <span className="eb-status-badge" style={{ color: est.color, background: est.bg }}>
            <span className={`eb-status-dot${est.pulse ? " eb-status-dot-pulse" : ""}`} style={{ background: est.color }} />
            {est.label}
          </span>
        </div>
        <div className="eb-macros">
          <div className="eb-macro">
            <span className="eb-macro-label">Motores</span>
            <span className="eb-macro-value">{atual?.num_motores ?? "—"}</span>
          </div>
          <div className="eb-macro">
            <span className="eb-macro-label">Zonas</span>
            <span className="eb-macro-value">{atual?.num_zonas ?? "—"}</span>
          </div>
        </div>
      </div>

      <div className="eb-cards">
        <Card label="PRESSÃO DA CABEÇA" value={atual?.pressao_bar}    unit="bar" color="#dc2626" dec={0} destaque />
        <Card label="FORÇA"             value={atual?.forca_kn}      unit="kN"  color="#7c3aed" dec={0} />
        <Card label="TONELADA ATUAL"    value={atual?.tonelada_atual} unit="t"  color="#0891b2" dec={2} />
        <Card label="TONELADA MÍN."     value={atual?.tonelada_min}   unit="t"  color="#6b7280" dec={2} />
        <Card label="TONELADA MÁX."     value={atual?.tonelada_max}   unit="t"  color="#6b7280" dec={2} />
      </div>

      <MotoresInversor motores={b?.motores} />
      <ZonasCanhao
        zonas={b?.zonas}
        config={zonasConfig}
        selecionada={zonaSelecionada}
        onSelect={setZonaSelecionada}
      />

      <div className="eb-zona-detalhe">
        <div className="md-card">
          <div className="md-card-title">
            Zona {zonaSelecionada} — temperatura × tempo
            <span className="md-card-title-sub">últimos 15 min · ao vivo</span>
          </div>
          <ZonaChart machineId={machineId} zona={zonaSelecionada} cfg={cfgSelecionada} />
        </div>
        <ZonaConfigPanel
          machineId={machineId}
          zona={zonaSelecionada}
          cfg={cfgSelecionada}
          onSaved={carregarConfig}
        />
      </div>

      <div className="md-card">
        <div className="md-card-title">
          Alarmes recentes
          <span className="md-card-title-sub">últimas 24h — aviso e parada</span>
        </div>
        <AlarmesLista alarmes={b?.alarmes_recentes} />
      </div>
    </div>
  );
}

// ── aba Relatório ──────────────────────────────────────────────────────────────

async function exportarExcel(relatorio, machineNome, inicio, fim) {
  const wb = new ExcelJS.Workbook();
  wb.creator = "PCP MES";
  wb.created = new Date();

  const hdrFill   = { type: "pattern", pattern: "solid", fgColor: { argb: "FF1E3A5F" } };
  const hdrFont   = { color: { argb: "FFFFFFFF" }, bold: true };
  const titleFill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF2563EB" } };
  const titleFont = { color: { argb: "FFFFFFFF" }, bold: true, size: 14 };
  const sub2Fill  = { type: "pattern", pattern: "solid", fgColor: { argb: "FFEFF6FF" } };
  const addBorder = (cell) => {
    cell.border = {
      top: { style: "thin", color: { argb: "FFE2E8F0" } }, left: { style: "thin", color: { argb: "FFE2E8F0" } },
      bottom: { style: "thin", color: { argb: "FFE2E8F0" } }, right: { style: "thin", color: { argb: "FFE2E8F0" } },
    };
  };
  const periodoLabel = `${new Date(inicio).toLocaleString("pt-BR")} → ${new Date(fim).toLocaleString("pt-BR")}`;

  const s1 = wb.addWorksheet("Resumo", { properties: { tabColor: { argb: "FF2563EB" } } });
  s1.columns = [{ width: 26 }, { width: 16 }, { width: 16 }, { width: 16 }];
  s1.mergeCells("A1:D1");
  const t1 = s1.getCell("A1");
  t1.value = `RELATÓRIO — ${machineNome}`;
  t1.fill = titleFill; t1.font = titleFont; t1.alignment = { horizontal: "center", vertical: "middle" };
  s1.getRow(1).height = 30;
  s1.mergeCells("A2:D2");
  const t2 = s1.getCell("A2");
  t2.value = periodoLabel;
  t2.fill = sub2Fill; t2.font = { bold: true, color: { argb: "FF1E3A5F" }, size: 11 };
  t2.alignment = { horizontal: "center", vertical: "middle" };
  s1.addRow([]);
  const hdrRow1 = s1.addRow(["Grandeza", "Mín.", "Máx.", "Média"]);
  hdrRow1.eachCell((c) => { c.fill = hdrFill; c.font = hdrFont; addBorder(c); });
  const proc = relatorio.processo || {};
  [["Pressão da cabeça (bar)", proc.pressao_bar], ["Força (kN)", proc.forca_kn], ["Tonelada (t)", proc.tonelada]]
    .forEach(([label, st]) => {
      const r = s1.addRow([label, st?.min ?? "—", st?.max ?? "—", st?.media ?? "—"]);
      r.eachCell(addBorder);
    });
  const alAviso = (relatorio.alarmes || []).filter((a) => a.tipo === "aviso").length;
  const alParada = (relatorio.alarmes || []).filter((a) => a.tipo === "parada").length;
  s1.addRow([]);
  const hdrRow2 = s1.addRow(["Alarmes no período", "Qtd.", "", ""]);
  hdrRow2.eachCell((c) => { c.fill = hdrFill; c.font = hdrFont; addBorder(c); });
  s1.addRow(["Aviso", alAviso]).eachCell(addBorder);
  s1.addRow(["Parada", alParada]).eachCell(addBorder);

  const s2 = wb.addWorksheet("Zonas");
  s2.columns = [{ width: 12 }, { width: 12 }, { width: 12 }, { width: 12 }];
  const h2 = s2.addRow(["Zona", "Mín. (°C)", "Máx. (°C)", "Média (°C)"]);
  h2.eachCell((c) => { c.fill = hdrFill; c.font = hdrFont; addBorder(c); });
  (relatorio.zonas || []).forEach((z) => {
    s2.addRow([`Z${z.n}`, z.min ?? "—", z.max ?? "—", z.media ?? "—"]).eachCell(addBorder);
  });

  const s3 = wb.addWorksheet("Motores");
  s3.columns = [{ width: 12 }, { width: 12 }, { width: 12 }, { width: 12 }];
  const h3 = s3.addRow(["Motor", "Mín. (A)", "Máx. (A)", "Média (A)"]);
  h3.eachCell((c) => { c.fill = hdrFill; c.font = hdrFont; addBorder(c); });
  (relatorio.motores || []).forEach((m) => {
    s3.addRow([`Motor ${m.n}`, m.min ?? "—", m.max ?? "—", m.media ?? "—"]).eachCell(addBorder);
  });

  const s4 = wb.addWorksheet("Alarmes");
  s4.columns = [{ width: 12 }, { width: 22 }, { width: 22 }, { width: 16 }];
  const h4 = s4.addRow(["Tipo", "Início", "Fim", "Duração (s)"]);
  h4.eachCell((c) => { c.fill = hdrFill; c.font = hdrFont; addBorder(c); });
  (relatorio.alarmes || []).forEach((a) => {
    s4.addRow([
      a.tipo === "parada" ? "Parada" : "Aviso",
      a.inicio ? new Date(a.inicio).toLocaleString("pt-BR") : "—",
      a.fim ? new Date(a.fim).toLocaleString("pt-BR") : "em andamento",
      a.duracao_s ?? "—",
    ]).eachCell(addBorder);
  });

  const buf = await wb.xlsx.writeBuffer();
  const blob = new Blob([buf], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = `relatorio_${machineNome.replace(/[^a-zA-Z0-9]/g, "_")}.xlsx`;
  document.body.appendChild(a); a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function AbaRelatorio({ data, machineId }) {
  const [inicio, setInicio] = useState(() => toLocalDT(new Date(Date.now() - 24 * 3600 * 1000)));
  const [fim, setFim] = useState(() => toLocalDT(new Date()));
  const [relatorio, setRelatorio] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [exporting, setExporting] = useState(false);

  async function gerar() {
    setLoading(true); setError(null);
    try {
      const qi = encodeURIComponent(new Date(inicio).toISOString());
      const qf = encodeURIComponent(new Date(fim).toISOString());
      const r = await apiFetch(`/api/machines/${machineId}/bausano/relatorio?data_inicio=${qi}&data_fim=${qf}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setRelatorio(await r.json());
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }

  async function exportar() {
    if (!relatorio) return;
    setExporting(true);
    try {
      await exportarExcel(relatorio, data.nome || "Extrusora Bausano", inicio, fim);
    } catch (e) {
      alert("Falha ao exportar: " + e);
    } finally {
      setExporting(false);
    }
  }

  const proc = relatorio?.processo || {};

  return (
    <div className="eb-tab-body">
      <div className="md-card">
        <div className="md-card-title">Selecionar período</div>
        <div className="eb-periodo">
          <label>
            Início
            <input type="datetime-local" value={inicio} onChange={(e) => setInicio(e.target.value)} />
          </label>
          <label>
            Fim
            <input type="datetime-local" value={fim} onChange={(e) => setFim(e.target.value)} />
          </label>
          <button className="eb-btn eb-btn-primary" onClick={gerar} disabled={loading}>
            {loading ? "Gerando…" : "Gerar relatório"}
          </button>
          {relatorio && (
            <button className="eb-btn" onClick={exportar} disabled={exporting}>
              {exporting ? "Exportando…" : "⬇ Exportar Excel"}
            </button>
          )}
        </div>
        {error && <div className="eb-erro">Erro ao gerar relatório: {error}</div>}
      </div>

      {relatorio && (
        <>
          <div className="eb-cards">
            <Card label="PRESSÃO — MÉDIA" value={proc.pressao_bar?.media} unit="bar" color="#dc2626" dec={0} destaque />
            <Card label="PRESSÃO — MÁX."  value={proc.pressao_bar?.max}   unit="bar" color="#dc2626" dec={0} />
            <Card label="FORÇA — MÉDIA"   value={proc.forca_kn?.media}    unit="kN"  color="#7c3aed" dec={0} />
            <Card label="TONELADA — MÁX." value={proc.tonelada?.max}      unit="t"   color="#0891b2" dec={2} />
            <Card label="PONTOS NO PERÍODO" value={relatorio.pontos} unit="" color="#6b7280" dec={0} />
          </div>

          <div className="md-card">
            <div className="md-card-title">Zonas — mín/máx/média no período</div>
            <div className="eb-stats-grid">
              {(relatorio.zonas || []).map((z) => (
                <div key={z.n} className="eb-stats-item">
                  <div className="eb-stats-n">Z{z.n}</div>
                  <div className="eb-stats-v">{fmt(z.media, 0)}<small> °C méd.</small></div>
                  <div className="eb-stats-mm">{fmt(z.min, 0)} — {fmt(z.max, 0)}</div>
                </div>
              ))}
            </div>
          </div>

          <div className="md-card">
            <div className="md-card-title">Motores — corrente mín/máx/média no período</div>
            <div className="eb-stats-grid">
              {(relatorio.motores || []).map((m) => (
                <div key={m.n} className="eb-stats-item">
                  <div className="eb-stats-n">Motor {m.n}</div>
                  <div className="eb-stats-v">{fmt(m.media, 1)}<small> A méd.</small></div>
                  <div className="eb-stats-mm">{fmt(m.min, 1)} — {fmt(m.max, 1)}</div>
                </div>
              ))}
            </div>
          </div>

          <div className="md-card">
            <div className="md-card-title">
              Histórico de alarmes no período
              <span className="md-card-title-sub">{(relatorio.alarmes || []).length} disparo(s)</span>
            </div>
            <AlarmesLista alarmes={relatorio.alarmes} vazio="Nenhum alarme disparou neste período." />
          </div>
        </>
      )}
    </div>
  );
}

// ── corpo da tela da Extrusora Bausano ────────────────────────────────────────

export default function ExtrusoraBausanoView({ data, machineId }) {
  const [aba, setAba] = useState("tempo_real");

  return (
    <div className="eb-root">
      <div className="eb-tabs">
        <button className={`eb-tab-btn${aba === "tempo_real" ? " eb-tab-btn-sel" : ""}`} onClick={() => setAba("tempo_real")}>
          Tempo Real
        </button>
        <button className={`eb-tab-btn${aba === "relatorio" ? " eb-tab-btn-sel" : ""}`} onClick={() => setAba("relatorio")}>
          Relatório
        </button>
      </div>

      {aba === "tempo_real" ? <AbaTempoReal data={data} machineId={machineId} /> : <AbaRelatorio data={data} machineId={machineId} />}
    </div>
  );
}
