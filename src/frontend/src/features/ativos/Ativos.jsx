import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Kpi, Modal, Page, Tabs, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

const TOM = { ok: "ok", proxima: "warn", vencida: "bad", sem_base: "mute" };
const ROT = { ok: "em dia", proxima: "próxima", vencida: "VENCIDA", sem_base: "sem data base" };

function Preventivas({ pode }) {
  const { data, loading, error, reload } = useApi("/api/ativos/preventivas");
  const { data: centros } = useApi("/api/cadastros/centros");
  const [f, setF] = useState(null);
  const { rodar, ocupado } = useAcao();
  const venc = (data || []).filter((p) => p.status === "vencida").length;
  const prox = (data || []).filter((p) => p.status === "proxima").length;
  async function salvar() {
    const corpo = { centro_id: Number(f.centro_id), nome: f.nome, periodicidade_dias: f.dias ? Number(f.dias) : null, periodicidade_horas: f.horas ? Number(f.horas) : null, ultima_execucao: f.ultima || null, instrucoes: f.instrucoes || null };
    if (await rodar(() => api("/api/ativos/preventivas", { method: "POST", body: corpo }), "Plano criado")) { setF(null); reload(); }
  }
  const executar = (p) => rodar(() => api(`/api/ativos/preventivas/${p.plano_id}/executar`, { method: "POST", body: {} }), "Execução registrada — contagem zerada").then((ok) => ok && reload());
  return (
    <>
      <div className="kpis"><Kpi rotulo="Planos ativos" valor={data?.length ?? "—"} /><Kpi rotulo="Vencidas" valor={venc} tom={venc ? "bad" : "ok"} /><Kpi rotulo="Próximas de vencer" valor={prox} tom={prox ? "warn" : "ok"} sub="≥ 85% do intervalo" /></div>
      <div className="searchbar"><span className="spacer" />{pode && <button className="btn btn-primary" onClick={() => setF({ centro_id: "", nome: "", dias: "", horas: "", ultima: new Date().toISOString().slice(0, 10), instrucoes: "" })}>+ Novo plano</button>}</div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? <table className="tbl"><thead><tr><th>Máquina</th><th>Plano</th><th>Intervalo</th><th>Última</th><th style={{ width: 200 }}>Consumo do intervalo</th><th>Status</th><th /></tr></thead>
            <tbody>{data.map((p) => (
              <tr key={p.plano_id}><td>{p.centro}</td><td>{p.nome}{p.instrucoes && <div className="muted">{p.instrucoes}</div>}</td>
                <td>{[p.periodicidade_dias && `${p.periodicidade_dias} d`, p.periodicidade_horas && `${p.periodicidade_horas} h de uso`].filter(Boolean).join(" ou ")}</td>
                <td>{fmt.data(p.ultima_execucao)} <span className="muted">({p.dias_desde ?? "—"} d · {p.horas_desde} h)</span></td>
                <td><div style={{ background: "#eef2f7", borderRadius: 6, height: 10 }}><div style={{ width: `${Math.min(100, p.percentual)}%`, height: 10, borderRadius: 6, background: p.status === "vencida" ? "#ef4444" : p.status === "proxima" ? "#f59e0b" : "#22c55e" }} /></div><span className="muted">{fmt.pct(p.percentual)}</span></td>
                <td><Badge tom={TOM[p.status]}>{ROT[p.status]}</Badge></td>
                <td className="right">{pode && <button className="btn btn-sm btn-primary" disabled={ocupado} onClick={() => executar(p)}>Registrar execução</button>}</td></tr>))}</tbody></table>
            : <Vazio>Nenhum plano preventivo. Cadastre para nunca mais esquecer uma lubrificação ou troca.</Vazio>}
        </Carregando>
      </Card>
      {f && (
        <Modal titulo="Novo plano preventivo" onClose={() => setF(null)}
          rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.centro_id || !f.nome || (!f.dias && !f.horas)} onClick={salvar}>Criar</button></>}>
          <div className="form-grid">
            <Field rotulo="Centro de trabalho"><select value={f.centro_id} onChange={(e) => setF({ ...f, centro_id: e.target.value })}><option value="">— escolha —</option>{(centros || []).map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}</select></Field>
            <Field rotulo="Nome"><input value={f.nome} onChange={(e) => setF({ ...f, nome: e.target.value })} placeholder="ex.: Lubrificação geral" /></Field>
            <Field rotulo="A cada (dias)"><input type="number" min="1" value={f.dias} onChange={(e) => setF({ ...f, dias: e.target.value })} /></Field>
            <Field rotulo="ou a cada (horas de uso)"><input type="number" min="1" value={f.horas} onChange={(e) => setF({ ...f, horas: e.target.value })} /></Field>
            <Field rotulo="Última execução"><input type="date" value={f.ultima} onChange={(e) => setF({ ...f, ultima: e.target.value })} /></Field>
            <Field rotulo="Instruções"><input value={f.instrucoes} onChange={(e) => setF({ ...f, instrucoes: e.target.value })} /></Field>
          </div>
        </Modal>)}
    </>
  );
}

function Confiabilidade() {
  const { data: maquinas } = useApi("/api/config/machines");
  const [id, setId] = useState("");
  const [dias, setDias] = useState(90);
  const { data: r, loading, error } = useApi(`/api/ativos/confiabilidade/${id}`, { dias }, { enabled: !!id });
  return (
    <>
      <div className="note"><b>MTTR</b> = tempo médio de reparo · <b>MTBF</b> = tempo médio entre chamados. Calculados sobre as ordens de serviço abertas pelo chão de fábrica.</div>
      <div className="form-row" style={{ marginBottom: 12 }}>
        <Field rotulo="Máquina"><select value={id} onChange={(e) => setId(e.target.value)}><option value="">— escolha —</option>{(maquinas || []).map((m) => <option key={m.id} value={m.id}>{m.nome || m.tx_name || `Máquina ${m.id}`}</option>)}</select></Field>
        <Field rotulo="Janela (dias)"><input type="number" min="7" max="730" value={dias} onChange={(e) => setDias(e.target.value)} style={{ width: 100 }} /></Field>
      </div>
      {id && <Carregando loading={loading && !r} error={error}>{r && (
        <div className="kpis"><Kpi rotulo="Chamados" valor={r.chamados} sub={`${r.chamados_por_30_dias} por mês`} /><Kpi rotulo="MTTR" valor={r.mttr_min === null ? "—" : `${r.mttr_min} min`} /><Kpi rotulo="MTBF" valor={r.mtbf_dias === null ? "—" : `${r.mtbf_dias} dias`} sub={r.leitura} /></div>)}</Carregando>}
    </>
  );
}

export default function Ativos() {
  const { temPermissao } = useAuth();
  const [aba, setAba] = useState("prev");
  return (
    <Page titulo="Ativos e Manutenção Preventiva" sub="Planos por calendário ou horas de uso e indicadores de confiabilidade das máquinas.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "prev", rotulo: "Preventivas" }, { id: "conf", rotulo: "Confiabilidade" }]} />
      {aba === "prev" ? <Preventivas pode={temPermissao("ativos:gerenciar")} /> : <Confiabilidade />}
    </Page>
  );
}
