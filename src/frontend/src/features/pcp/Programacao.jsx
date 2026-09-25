import { useMemo, useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Kpi, useAcao, Vazio } from "../ui";

const CORES = ["#3b82f6", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#14b8a6", "#f97316", "#6366f1"];
const DIA = 86400000;
const dia0 = (d) => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
const iso = (d) => { const x = new Date(d); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };

function Gantt({ linhas, centros }) {
  const [pxH, setPxH] = useState(8);
  const g = useMemo(() => {
    if (!linhas?.length) return null;
    const ini = dia0(Math.min(...linhas.map((l) => +new Date(l.inicio))));
    const fim = new Date(Math.max(...linhas.map((l) => +new Date(l.fim))) + DIA);
    const dias = Math.ceil((+dia0(fim) - +ini) / DIA) + 1;
    const porCentro = {};
    linhas.forEach((l) => { (porCentro[l.centro_id] ||= []).push(l); });
    return { ini, dias, porCentro };
  }, [linhas]);
  if (!g) return <Vazio>Nenhuma OP programada. Firme/libere OPs e clique em “Reprogramar”.</Vazio>;
  const largura = g.dias * 24 * pxH;
  const nome = (id) => centros?.find((c) => c.id === id)?.nome || `Centro ${id}`;
  const hoje = (+new Date() - +g.ini) / 3600000 * pxH;
  return (
    <div>
      <div className="row" style={{ marginBottom: 8 }}><span className="muted">Zoom</span><input type="range" min="2" max="14" value={pxH} onChange={(e) => setPxH(Number(e.target.value))} /></div>
      <div style={{ overflowX: "auto", border: "1px solid var(--line)", borderRadius: 10 }}>
        <div style={{ width: largura + 150, position: "relative" }}>
          <div style={{ display: "flex", marginLeft: 150, borderBottom: "1px solid var(--line)", background: "#f8fafc" }}>
            {Array.from({ length: g.dias }, (_, i) => { const d = new Date(+g.ini + i * DIA); const fim = [0, 6].includes(d.getDay()); return (
              <div key={i} style={{ width: 24 * pxH, flex: "none", fontSize: 11, padding: "4px 6px", color: fim ? "#94a3b8" : "#475569", borderLeft: "1px solid #eef2f7", background: fim ? "#f1f5f9" : undefined }}>
                {d.toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit" })}</div>); })}
          </div>
          {Object.entries(g.porCentro).map(([cid, ops]) => (
            <div key={cid} style={{ display: "flex", borderBottom: "1px solid #f1f3f5", minHeight: 38 }}>
              <div style={{ width: 150, flex: "none", padding: "8px 10px", fontSize: 13, fontWeight: 600, background: "#fff", position: "sticky", left: 0, zIndex: 2, borderRight: "1px solid var(--line)" }}>{nome(Number(cid))}</div>
              <div style={{ position: "relative", width: largura, height: 38 }}>
                {ops.map((o) => {
                  const l = (+new Date(o.inicio) - +g.ini) / 3600000 * pxH, w = Math.max(3, (+new Date(o.fim) - +new Date(o.inicio)) / 3600000 * pxH);
                  const atrasada = o.necessario_em && iso(o.fim) > o.necessario_em;
                  return (
                    <div key={`${o.ordem_id}-${o.sequencia}`} title={`${o.numero} · op ${o.sequencia}\n${fmt.dataHora(o.inicio)} → ${fmt.dataHora(o.fim)}\nPrazo: ${fmt.data(o.necessario_em)}${atrasada ? " (ATRASA)" : ""}`}
                      style={{ position: "absolute", left: l, width: w, top: 6, height: 26, background: CORES[o.ordem_id % CORES.length], borderRadius: 5, color: "#fff", fontSize: 11, padding: "5px 6px", overflow: "hidden", whiteSpace: "nowrap",
                        outline: atrasada ? "2px solid #dc2626" : "none", opacity: o.status === "planejada" ? 0.6 : 1 }}>{o.numero}</div>);
                })}
              </div>
            </div>))}
          {hoje > 0 && hoje < largura && <div style={{ position: "absolute", left: 150 + hoje, top: 0, bottom: 0, width: 2, background: "#ef4444", opacity: 0.6, pointerEvents: "none" }} title="agora" />}
        </div>
      </div>
      <div className="muted" style={{ marginTop: 6 }}>Barras esmaecidas = OP planejada (ainda não firme) · contorno vermelho = termina depois do prazo.</div>
    </div>
  );
}

function Carga({ centros }) {
  const [t0] = useState(() => Date.now());
  const desde = iso(new Date(t0)), ate = iso(new Date(t0 + 13 * DIA));
  const { data, loading, error } = useApi("/api/pcp/agenda/carga", { desde, ate });
  const dias = Array.from({ length: 14 }, (_, i) => iso(new Date(t0 + i * DIA)));
  const mapa = {};
  (data || []).forEach((l) => { mapa[`${l.centro_id}|${l.dia}`] = l; });
  const cor = (p) => (p >= 100 ? "#fecaca" : p >= 85 ? "#fde68a" : p > 0 ? "#bbf7d0" : "transparent");
  return (
    <Carregando loading={loading && !data} error={error}>
      {centros?.length ? (
        <div className="tbl-wrap"><table className="tbl">
          <thead><tr><th>Centro</th>{dias.map((d) => <th key={d} className="r" style={{ fontSize: 11 }}>{d.slice(8)}/{d.slice(5, 7)}</th>)}</tr></thead>
          <tbody>{centros.map((c) => (
            <tr key={c.id}><td>{c.nome}</td>{dias.map((d) => { const l = mapa[`${c.id}|${d}`]; return <td key={d} className="r" style={{ background: cor(l?.utilizacao_pct || 0), fontSize: 12 }} title={l ? `${fmt.num(l.horas)} h de ${fmt.num(l.capacidade)} h` : ""}>{l ? fmt.pct(l.utilizacao_pct) : ""}</td>; })}</tr>))}</tbody>
        </table></div>
      ) : <Vazio>Sem centros de trabalho.</Vazio>}
    </Carregando>
  );
}

function WhatIf({ centros, ordens }) {
  const [regra, setRegra] = useState("edd");
  const [parar, setParar] = useState({ centro: "", dias: 1 });
  const [prio, setPrio] = useState({ ordem: "", valor: 10 });
  const [res, setRes] = useState(null);
  const { rodar, ocupado } = useAcao();
  async function simular() {
    const parados = {};
    if (parar.centro) parados[parar.centro] = Array.from({ length: Number(parar.dias) }, (_, i) => iso(new Date(Date.now() + i * DIA)));
    const over = prio.ordem ? { [prio.ordem]: Number(prio.valor) } : {};
    await rodar(async () => {
      const base = await api("/api/pcp/agenda/simular", { method: "POST", body: { regra: "edd" } });
      const cen = await api("/api/pcp/agenda/simular", { method: "POST", body: { regra, centros_parados: parados, prioridade_override: over } });
      setRes({ base, cen });
    });
  }
  const num = (id) => ordens?.find((o) => o.id === id)?.numero || `#${id}`;
  return (
    <>
      <div className="note">Simule <b>sem gravar nada</b>: e se uma máquina parar? e se eu priorizar esta OP? O plano é recalculado com capacidade finita e você compara os atrasos.</div>
      <div className="form-row" style={{ marginBottom: 12 }}>
        <Field rotulo="Regra de sequenciamento"><select value={regra} onChange={(e) => setRegra(e.target.value)}><option value="edd">Menor prazo primeiro (EDD)</option><option value="prioridade">Prioridade</option><option value="spt">Menor tempo primeiro (SPT)</option></select></Field>
        <Field rotulo="Máquina parada"><select value={parar.centro} onChange={(e) => setParar({ ...parar, centro: e.target.value })}><option value="">nenhuma</option>{(centros || []).map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}</select></Field>
        <Field rotulo="por (dias)"><input type="number" min="1" max="30" value={parar.dias} onChange={(e) => setParar({ ...parar, dias: e.target.value })} style={{ width: 80 }} /></Field>
        <Field rotulo="Priorizar OP"><select value={prio.ordem} onChange={(e) => setPrio({ ...prio, ordem: e.target.value })}><option value="">nenhuma</option>{(ordens || []).filter((o) => ["planejada", "firme", "liberada", "em_execucao"].includes(o.status)).map((o) => <option key={o.id} value={o.id}>{o.numero}</option>)}</select></Field>
        <Field rotulo="prioridade"><input type="number" min="0" max="10" value={prio.valor} onChange={(e) => setPrio({ ...prio, valor: e.target.value })} style={{ width: 80 }} /></Field>
        <button className="btn btn-primary" disabled={ocupado} onClick={simular}>Simular</button>
      </div>
      {res && (
        <div className="grid-2">
          <Card titulo={`Plano atual — ${res.base.atrasos.length} atraso(s)`}>{res.base.atrasos.length ? res.base.atrasos.map((a) => <div key={a.ordem_id}>{num(a.ordem_id)}: <Badge tom="bad">{a.dias_atraso} dia(s)</Badge></div>) : <span className="muted">Nenhum atraso.</span>}</Card>
          <Card titulo={`Cenário — ${res.cen.atrasos.length} atraso(s)`}>{res.cen.atrasos.length ? res.cen.atrasos.map((a) => <div key={a.ordem_id}>{num(a.ordem_id)}: <Badge tom="bad">{a.dias_atraso} dia(s)</Badge></div>) : <span className="muted">Nenhum atraso.</span>}</Card>
        </div>
      )}
    </>
  );
}

function Promessa({ itens }) {
  const [item, setItem] = useState("");
  const [qtd, setQtd] = useState(1);
  const [res, setRes] = useState(null);
  const { rodar, ocupado } = useAcao();
  return (
    <>
      <div className="note">Promessa de entrega (ATP/CTP): tira do <b>estoque disponível</b> ou simula uma produção nova <b>no fim da fila</b>, respeitando capacidade e espera de material.</div>
      <div className="form-row">
        <Field rotulo="Item"><select value={item} onChange={(e) => setItem(e.target.value)}><option value="">— escolha —</option>{(itens || []).filter((i) => !["materia_prima", "servico"].includes(i.tipo)).map((i) => <option key={i.id} value={i.id}>{i.codigo} — {i.descricao}</option>)}</select></Field>
        <Field rotulo="Quantidade"><input type="number" min="0" step="any" value={qtd} onChange={(e) => setQtd(e.target.value)} style={{ width: 120 }} /></Field>
        <button className="btn btn-primary" disabled={!item || ocupado} onClick={() => rodar(async () => setRes(await api("/api/pcp/promessa", { params: { item_id: item, quantidade: qtd } })))}>Calcular</button>
      </div>
      {res && (
        <Card style={{ marginTop: 12 }}>
          <div style={{ fontSize: 18 }}>Pode prometer para <b>{fmt.data(res.data_prometida)}</b> <Badge tom={res.origem === "estoque" ? "ok" : "info"}>{res.origem}</Badge></div>
          <div className="muted">{res.detalhe}</div>
          {res.faltas_material?.length > 0 && <div className="warnbox" style={{ marginTop: 8 }}>Espera de material: {res.espera_material_dias} dia(s). Faltam: {res.faltas_material.map((f) => `${f.item} (${fmt.num(f.falta)})`).join(", ")}</div>}
        </Card>
      )}
    </>
  );
}

export default function Programacao({ pode }) {
  const { data: gantt, loading, error, reload } = useApi("/api/pcp/agenda/gantt");
  const { data: centros } = useApi("/api/cadastros/centros");
  const { data: ordens } = useApi("/api/pcp/ordens", { abertas: "true", limit: 300 });
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const [regra, setRegra] = useState("edd");
  const [aba, setAba] = useState("gantt");
  const { rodar, ocupado } = useAcao();
  const atrasos = useMemo(() => (gantt || []).filter((o) => o.necessario_em && iso(o.fim) > o.necessario_em), [gantt]);
  async function reprogramar() {
    const ok = await rodar(() => api("/api/pcp/agenda/reprogramar", { method: "POST", body: { regra } }), (r) => `Reprogramado: ${r.ordens} OP(s), ${r.atrasos.length} atraso(s)`);
    if (ok) reload();
  }
  return (
    <>
      <div className="kpis">
        <Kpi rotulo="Operações programadas" valor={gantt?.length ?? "—"} /><Kpi rotulo="Centros com carga" valor={new Set((gantt || []).map((o) => o.centro_id)).size} />
        <Kpi rotulo="Operações que estouram o prazo" valor={atrasos.length} tom={atrasos.length ? "bad" : "ok"} />
      </div>
      <div className="searchbar">
        <div className="row">{[["gantt", "Gantt"], ["carga", "Carga dos centros"], ["whatif", "E se…?"], ["promessa", "Promessa de entrega"]].map(([id, r]) => <button key={id} className={"btn" + (aba === id ? " btn-primary" : "")} onClick={() => setAba(id)}>{r}</button>)}</div>
        <span className="spacer" />
        {pode && <><select value={regra} onChange={(e) => setRegra(e.target.value)}><option value="edd">Menor prazo primeiro</option><option value="prioridade">Prioridade</option><option value="spt">Menor tempo primeiro</option></select>
          <button className="btn btn-primary" disabled={ocupado} onClick={reprogramar}>Reprogramar fábrica</button></>}
      </div>
      <Card>
        {aba === "gantt" && <Carregando loading={loading && !gantt} error={error}><Gantt linhas={gantt} centros={centros} /></Carregando>}
        {aba === "carga" && <Carga centros={centros} />}
        {aba === "whatif" && <WhatIf centros={centros} ordens={ordens} />}
        {aba === "promessa" && <Promessa itens={itens} />}
      </Card>
    </>
  );
}
