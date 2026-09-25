import { useEffect, useRef, useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Kpi, StatusBadge, useAcao, useToast } from "../ui";
import { useAuth } from "../../context/AuthContext";

const SUGESTOES = {
  copiloto: ["Como está a fábrica hoje?", "Quais itens vão faltar e o que preciso comprar?", "Quais pedidos correm risco de atrasar e por quê?"],
  planejador: ["Rode o MRP e me diga o que é urgente", "O que acontece se a prensa parar 2 dias?", "Qual data posso prometer para 500 unidades do produto principal?"],
  processo: ["Como a pressão da extrusora reage à rotação? Vale operar em ciclos?", "Simule aumentar a rotação para 110% na extrusora", "Qual a previsão de parada da máquina 1?"],
  manutencao: ["Qual a saúde dos motores da extrusora?", "Alguma máquina com tendência de risco?"],
};

// Renderizador mínimo de markdown (negrito, listas, quebras) — sem dependência externa.
function Texto({ t }) {
  const inline = (s) => s.split(/(\*\*[^*]+\*\*)/g).map((p, i) => (p.startsWith("**") ? <b key={i}>{p.slice(2, -2)}</b> : p));
  const blocos = [];
  let lista = [];
  const fecha = () => { if (lista.length) { blocos.push(<ul key={blocos.length} style={{ margin: "4px 0", paddingLeft: 20 }}>{lista.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); lista = []; } };
  (t || "").split("\n").forEach((ln) => {
    const m = ln.match(/^\s*[-*•]\s+(.*)/);
    if (m) lista.push(m[1]);
    else { fecha(); if (ln.trim()) blocos.push(<p key={blocos.length} style={{ margin: "4px 0" }}>{inline(ln.replace(/^#+\s*/, ""))}</p>); }
  });
  fecha();
  return <>{blocos}</>;
}

function Rastro({ itens }) {
  const [aberto, setAberto] = useState(false);
  if (!itens?.length) return null;
  return (
    <div style={{ marginTop: 6 }}>
      <button className="btn-link" onClick={() => setAberto(!aberto)}>{aberto ? "▾" : "▸"} {itens.length} consulta(s) usadas nesta resposta</button>
      {aberto && <div style={{ marginTop: 6, fontSize: 12 }}>{itens.map((t, i) => (
        <div key={i} style={{ padding: "4px 8px", borderLeft: `3px solid ${t.erro ? "#ef4444" : "#3b82f6"}`, background: "#f8fafc", marginBottom: 4 }}>
          <b className="mono">{t.ferramenta}</b> <span className="muted">{t.ms} ms</span> {t.erro && <Badge tom="bad">erro</Badge>}
          <div className="muted mono" style={{ wordBreak: "break-all" }}>{JSON.stringify(t.entrada)}</div>
          <div style={{ wordBreak: "break-all" }}>{String(t.resumo || "").slice(0, 200)}</div></div>))}</div>}
    </div>
  );
}

function CartaoAcao({ id, podeDecidir, onMudou }) {
  const { data, reload } = useApi("/api/ia/acoes", { limit: 300 });
  const { rodar, ocupado } = useAcao();
  const a = (data || []).find((x) => x.id === id);
  if (!a) return null;
  const decidir = (rota, msg) => rodar(() => api(`/api/ia/acoes/${id}/${rota}`, { method: "POST" }), msg).then((ok) => { if (ok) { reload(); onMudou?.(); } });
  return (
    <div className="card" style={{ marginTop: 8, borderColor: "#bfdbfe", background: "#f8fbff" }}>
      <div className="row"><b>Ação proposta: {a.descricao_tipo || a.tipo}</b><StatusBadge status={a.status} /><Badge tom={a.risco === "alto" ? "bad" : a.risco === "medio" ? "warn" : "ok"}>risco {a.risco}</Badge>{a.automatica && <Badge tom="info">automática</Badge>}</div>
      <div style={{ margin: "6px 0" }}>{a.justificativa}</div>
      <details><summary className="muted" style={{ cursor: "pointer" }}>Parâmetros e prévia da simulação</summary>
        <pre className="mono" style={{ fontSize: 11, whiteSpace: "pre-wrap" }}>{JSON.stringify({ parametros: a.parametros, previa: a.previa }, null, 2)}</pre></details>
      {a.status === "proposta" && (podeDecidir ? (
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn btn-primary btn-sm" disabled={ocupado} onClick={() => decidir("aprovar", "Ação aprovada e executada")}>Aprovar e executar</button>
          <button className="btn btn-sm" disabled={ocupado} onClick={() => decidir("rejeitar", "Ação rejeitada")}>Rejeitar</button>
        </div>) : <div className="muted" style={{ marginTop: 6 }}>Exige a permissão <span className="mono">{a.permissao_para_aprovar}</span> para aprovar.</div>)}
      {a.status !== "proposta" && a.decidida_por && <div className="muted">por {a.decidida_por} em {fmt.dataHora(a.decidida_em)}{a.resultado?.erro ? ` — ${a.resultado.erro}` : ""}</div>}
    </div>
  );
}

function Briefing() {
  const { data } = useApi("/api/ia/briefing");
  const r = data?.dados?.resumo_fabrica;
  if (!r) return null;
  return (
    <div className="kpis" style={{ marginBottom: 12 }}>
      <Kpi rotulo="OPs abertas" valor={r.ordens_abertas} sub={Object.entries(r.ordens_por_status || {}).map(([k, v]) => `${v} ${k}`).join(" · ")} />
      <Kpi rotulo="OPs em atraso" valor={r.ordens_atrasadas?.length ?? 0} tom={r.ordens_atrasadas?.length ? "bad" : "ok"} />
      <Kpi rotulo="Itens abaixo do mínimo" valor={r.itens_abaixo_do_minimo} tom={r.itens_abaixo_do_minimo ? "warn" : "ok"} />
      <Kpi rotulo="Sugestões do MRP" valor={r.sugestoes_mrp_pendentes} />
      <Kpi rotulo="Ações de IA pendentes" valor={r.acoes_de_ia_pendentes} tom={r.acoes_de_ia_pendentes ? "warn" : ""} />
    </div>
  );
}

export default function Assistente() {
  const { temPermissao } = useAuth();
  const toast = useToast();
  const { data: status } = useApi("/api/ia/status");
  const { data: agentes } = useApi("/api/ia/agentes");
  const { data: conversas, reload: recarregaConversas } = useApi("/api/ia/conversas");
  const [agente, setAgente] = useState("copiloto");
  const [conv, setConv] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [texto, setTexto] = useState("");
  const [pensando, setPensando] = useState(false);
  const fim = useRef(null);
  useEffect(() => { fim.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, pensando]);

  async function abrir(c) {
    setConv(c);
    setAgente(c.agente);
    const m = await api(`/api/ia/conversas/${c.id}/mensagens`);
    setMsgs(m.map((x) => ({ papel: x.papel, texto: x.conteudo, ferramentas: x.ferramentas, acoes: [] })));
  }
  async function enviar(t) {
    const pergunta = (t ?? texto).trim();
    if (!pergunta || pensando) return;
    setTexto("");
    setMsgs((m) => [...m, { papel: "user", texto: pergunta }]);
    setPensando(true);
    try {
      let c = conv;
      if (!c) { c = await api("/api/ia/conversas", { method: "POST", body: { agente } }); setConv(c); }
      const r = await api(`/api/ia/conversas/${c.id}/mensagens`, { method: "POST", body: { texto: pergunta } });
      setMsgs((m) => [...m, { papel: "assistant", texto: r.resposta, ferramentas: r.ferramentas, acoes: r.acoes_propostas, uso: r.uso }]);
      recarregaConversas();
    } catch (e) {
      setMsgs((m) => [...m, { papel: "assistant", texto: `⚠ ${e.message}`, erro: true }]);
      toast(e.message, true);
    } finally { setPensando(false); }
  }
  const nova = () => { setConv(null); setMsgs([]); };
  const ag = (agentes || []).find((a) => a.agente === agente);
  const indisponivel = status && !status.llm_disponivel;

  return (
    <div style={{ display: "grid", gridTemplateColumns: "230px 1fr", gap: 14, alignItems: "start" }}>
      <Card titulo="Conversas" acoes={<button className="btn btn-sm" onClick={nova}>+ Nova</button>}>
        <div className="lines">
          {(conversas || []).map((c) => (
            <button key={c.id} className="btn" style={{ textAlign: "left", background: conv?.id === c.id ? "#eff6ff" : undefined }} onClick={() => abrir(c)}>
              <div style={{ fontWeight: 600, fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.titulo || "Sem título"}</div>
              <div className="muted" style={{ fontSize: 11 }}>{c.agente} · {fmt.dataHora(c.atualizado_em)}</div></button>))}
          {!conversas?.length && <div className="muted">Nenhuma conversa ainda.</div>}
        </div>
      </Card>
      <div>
        {indisponivel && <div className="warnbox"><b>IA não configurada neste servidor.</b> Defina <span className="mono">ANTHROPIC_API_KEY</span> no ambiente da API para conversar com os agentes. Os painéis e o briefing de dados continuam funcionando.</div>}
        {!conv && !msgs.length && <Briefing />}
        <Card>
          <div className="row" style={{ marginBottom: 8 }}>
            <Field2 r="Agente">
              <select value={agente} disabled={!!conv} onChange={(e) => setAgente(e.target.value)}>{(agentes || [{ agente: "copiloto", descricao: "" }]).map((a) => <option key={a.agente} value={a.agente}>{a.agente}</option>)}</select>
            </Field2>
            {ag && <span className="muted" style={{ flex: 1 }}>{ag.descricao}</span>}
            {ag && <Badge tom={ag.nivel === 0 ? "bad" : ag.nivel >= 3 ? "warn" : "info"}>nível {ag.nivel} · {ag.nivel_descricao}</Badge>}
          </div>
          <div style={{ minHeight: 360, maxHeight: "58vh", overflowY: "auto", padding: "4px 2px" }}>
            {!msgs.length && (
              <div style={{ padding: 20 }}>
                <div style={{ fontSize: 15, marginBottom: 10 }}>Pergunte sobre produção, estoque, pedidos, prazos ou máquinas. Toda resposta numérica vem de consultas reais ao sistema — e você pode ver quais.</div>
                <div className="row">{(SUGESTOES[agente] || []).map((s) => <button key={s} className="btn" onClick={() => enviar(s)} disabled={indisponivel}>{s}</button>)}</div>
              </div>)}
            {msgs.map((m, i) => (
              <div key={i} style={{ display: "flex", justifyContent: m.papel === "user" ? "flex-end" : "flex-start", margin: "8px 0" }}>
                <div style={{ maxWidth: "88%", background: m.papel === "user" ? "var(--brand)" : m.erro ? "#fef2f2" : "#f3f4f6", color: m.papel === "user" ? "#fff" : "var(--text)", borderRadius: 12, padding: "8px 12px" }}>
                  <Texto t={m.texto} />
                  {m.papel === "assistant" && <Rastro itens={m.ferramentas} />}
                  {(m.acoes || []).map((id) => <CartaoAcao key={id} id={id} podeDecidir={true} />)}
                  {m.uso && <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>{m.uso.modelo} · {m.uso.entrada + m.uso.saida} tokens{m.uso.cache_leitura ? ` (${m.uso.cache_leitura} do cache)` : ""}</div>}
                </div>
              </div>))}
            {pensando && <div className="muted" style={{ padding: 8 }}>Consultando o sistema e raciocinando…</div>}
            <div ref={fim} />
          </div>
          <div className="row" style={{ marginTop: 8, flexWrap: "nowrap" }}>
            <textarea value={texto} rows={2} placeholder="Pergunte ou peça uma análise… (Enter envia, Shift+Enter quebra linha)" style={{ flex: 1, border: "1px solid #d1d5db", borderRadius: 8, padding: 8, fontFamily: "inherit", fontSize: 14, resize: "vertical" }}
              onChange={(e) => setTexto(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); enviar(); } }} disabled={indisponivel} />
            <button className="btn btn-primary" onClick={() => enviar()} disabled={pensando || !texto.trim() || indisponivel}>Enviar</button>
          </div>
          {!temPermissao("ia:ver") && <div className="err">Sem permissão.</div>}
        </Card>
      </div>
    </div>
  );
}
function Field2({ r, children }) { return <label className="field"><span>{r}</span>{children}</label>; }
