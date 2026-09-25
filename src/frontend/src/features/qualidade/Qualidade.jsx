import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Kpi, Modal, Page, StatusBadge, Tabs, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

function Painel({ pode, podeLiberar }) {
  const { data: ind } = useApi("/api/qualidade/indicadores");
  const { data: ncs, reload } = useApi("/api/qualidade/nao-conformidades");
  const [tratar, setTratar] = useState(null);
  const { rodar, ocupado } = useAcao();
  const sub = (k, v) => setTratar({ ...tratar, [k]: v });
  async function salvar() {
    const corpo = { status: tratar.status, disposicao: tratar.disposicao || null, causa: tratar.causa || null, acao_corretiva: tratar.acao_corretiva || null };
    if (await rodar(() => api(`/api/qualidade/nao-conformidades/${tratar.id}/tratar`, { method: "POST", body: corpo }), "NC atualizada")) { setTratar(null); reload(); }
  }
  async function liberar(lote_id) {
    const justificativa = window.prompt("Justificativa da liberação do lote (mín. 10 caracteres):");
    if (justificativa) await rodar(() => api(`/api/qualidade/lotes/${lote_id}/liberar`, { method: "POST", body: { justificativa } }), "Lote liberado").then(() => reload());
  }
  return (
    <>
      {ind && <div className="kpis">
        <Kpi rotulo="Inspeções" valor={ind.inspecoes} /><Kpi rotulo="Taxa de aprovação" valor={ind.taxa_aprovacao_pct === null ? "—" : `${ind.taxa_aprovacao_pct}%`} tom={ind.taxa_aprovacao_pct !== null && ind.taxa_aprovacao_pct < 95 ? "warn" : "ok"} />
        <Kpi rotulo="NCs abertas" valor={ind.ncs_abertas} tom={ind.ncs_abertas ? "bad" : "ok"} />
      </div>}
      {ind?.principais_causas?.length > 0 && <Card titulo="Características que mais reprovam" style={{ marginBottom: 14 }}>
        {ind.principais_causas.map((c) => <div key={c.caracteristica} className="row"><b>{c.caracteristica}</b><Badge tom="bad">{c.reprovacoes} reprovação(ões)</Badge></div>)}</Card>}
      <Card titulo="Não conformidades">
        {ncs?.length ? <table className="tbl"><thead><tr><th>#</th><th>Descrição</th><th>Status</th><th>Disposição</th><th>Lote</th><th /></tr></thead>
          <tbody>{ncs.map((n) => <tr key={n.id}><td>{n.id}</td><td>{n.descricao}{n.causa && <div className="muted">Causa: {n.causa}</div>}</td><td><StatusBadge status={n.status} /></td><td>{n.disposicao || "—"}</td><td>{n.lote_id ?? "—"}</td>
            <td className="right"><span className="row" style={{ justifyContent: "flex-end" }}>
              {pode && n.status !== "fechada" && <button className="btn btn-sm" onClick={() => setTratar({ ...n, status: "em_analise" })}>Tratar</button>}
              {podeLiberar && n.lote_id && n.status !== "fechada" && <button className="btn btn-sm" onClick={() => liberar(n.lote_id)}>Liberar lote</button>}</span></td></tr>)}</tbody></table>
          : <Vazio>Nenhuma não conformidade.</Vazio>}
      </Card>
      {tratar && (
        <Modal titulo={`Tratar NC #${tratar.id}`} onClose={() => setTratar(null)}
          rodape={<><button className="btn" onClick={() => setTratar(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado} onClick={salvar}>Salvar</button></>}>
          <div className="form-grid">
            <Field rotulo="Situação"><select value={tratar.status} onChange={(e) => sub("status", e.target.value)}><option value="em_analise">Em análise</option><option value="fechada">Fechada</option></select></Field>
            <Field rotulo="Disposição"><select value={tratar.disposicao || ""} onChange={(e) => sub("disposicao", e.target.value)}><option value="">—</option>{["sucata", "retrabalho", "uso_como_esta", "devolver"].map((d) => <option key={d} value={d}>{d.replace(/_/g, " ")}</option>)}</select></Field>
            <Field rotulo="Causa raiz"><input value={tratar.causa || ""} onChange={(e) => sub("causa", e.target.value)} /></Field>
            <Field rotulo="Ação corretiva"><input value={tratar.acao_corretiva || ""} onChange={(e) => sub("acao_corretiva", e.target.value)} /></Field>
          </div>
          <div className="note" style={{ marginTop: 10 }}>Para <b>fechar</b> é obrigatório informar disposição, causa e ação corretiva.</div>
        </Modal>)}
    </>
  );
}

function Inspecoes({ pode }) {
  const { data: planos } = useApi("/api/qualidade/planos");
  const { data: lista, reload } = useApi("/api/qualidade/inspecoes", { limit: 60 });
  const [f, setF] = useState(null);
  const { rodar, ocupado } = useAcao();
  const plano = planos?.find((p) => String(p.id) === String(f?.plano_id));
  async function salvar() {
    const medicoes = Object.fromEntries(plano.caracteristicas.map((c) => [c.id, Number(f.v?.[c.id])]));
    const corpo = { plano_id: plano.id, medicoes, lote_id: f.lote_id ? Number(f.lote_id) : null, observacao: f.observacao || null };
    let r;
    const ok = await rodar(async () => { r = await api("/api/qualidade/inspecoes", { method: "POST", body: corpo }); }, "Inspeção registrada");
    if (ok) { setF(null); reload(); if (r.resultado === "reprovado") window.alert("REPROVADA — o lote (se informado) foi bloqueado e uma não conformidade foi aberta."); }
  }
  return (
    <>
      <div className="searchbar"><span className="spacer" />{pode && <button className="btn btn-primary" disabled={!planos?.length} onClick={() => setF({ plano_id: planos[0].id, v: {}, lote_id: "", observacao: "" })}>+ Registrar inspeção</button>}</div>
      <Card>
        {lista?.length ? <table className="tbl"><thead><tr><th>#</th><th>Quando</th><th>Item</th><th>Lote</th><th>Inspetor</th><th>Resultado</th><th /></tr></thead>
          <tbody>{lista.map((i) => <tr key={i.id}><td>{i.id}</td><td>{fmt.dataHora(i.ocorrido_em)}</td><td>#{i.item_id}</td><td>{i.lote_id ?? "—"}</td><td>{i.inspetor || "—"}</td>
            <td><Badge tom={i.resultado === "aprovado" ? "ok" : "bad"}>{i.resultado}</Badge></td><td className="right"><a className="btn-link" href={`${import.meta.env.VITE_API_BASE || ""}/api/qualidade/inspecoes/${i.id}/laudo`} target="_blank" rel="noreferrer" onClick={(e) => { e.preventDefault(); api(`/api/qualidade/inspecoes/${i.id}/laudo`).then((l) => window.alert(JSON.stringify(l, null, 2))); }}>laudo</a></td></tr>)}</tbody></table>
          : <Vazio>{planos?.length ? "Nenhuma inspeção registrada." : "Crie um plano de inspeção primeiro (aba Planos)."}</Vazio>}
      </Card>
      {f && plano && (
        <Modal titulo="Registrar inspeção" onClose={() => setF(null)}
          rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || plano.caracteristicas.some((c) => f.v?.[c.id] === undefined || f.v?.[c.id] === "")} onClick={salvar}>Registrar</button></>}>
          <div className="form-grid" style={{ marginBottom: 12 }}>
            <Field rotulo="Plano"><select value={f.plano_id} onChange={(e) => setF({ ...f, plano_id: e.target.value, v: {} })}>{planos.map((p) => <option key={p.id} value={p.id}>{p.nome} (item #{p.item_id})</option>)}</select></Field>
            <Field rotulo="ID do lote (opcional — bloqueia se reprovar)"><input type="number" value={f.lote_id} onChange={(e) => setF({ ...f, lote_id: e.target.value })} /></Field>
          </div>
          {plano.caracteristicas.map((c) => (
            <Field key={c.id} rotulo={`${c.nome}${c.unidade ? ` (${c.unidade})` : ""} ${c.tipo === "atributo" ? "— 1 = conforme, 0 = não" : `— limites ${c.lie ?? "—"} a ${c.lse ?? "—"}`}`}>
              <input type="number" step="any" value={f.v?.[c.id] ?? ""} onChange={(e) => setF({ ...f, v: { ...f.v, [c.id]: e.target.value } })} /></Field>))}
        </Modal>)}
    </>
  );
}

function Planos({ pode }) {
  const { data: planos, reload } = useApi("/api/qualidade/planos");
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const [f, setF] = useState(null);
  const { rodar, ocupado } = useAcao();
  const upd = (i, k, v) => setF({ ...f, c: f.c.map((x, j) => (j === i ? { ...x, [k]: v } : x)) });
  async function salvar() {
    const c = f.c.map((x) => ({ nome: x.nome, tipo: x.tipo, unidade: x.unidade || null, lie: x.lie === "" ? null : Number(x.lie), lse: x.lse === "" ? null : Number(x.lse), alvo: x.alvo === "" ? null : Number(x.alvo) }));
    if (await rodar(() => api("/api/qualidade/planos", { method: "POST", body: { item_id: Number(f.item_id), nome: f.nome, caracteristicas: c } }), "Plano criado")) { setF(null); reload(); }
  }
  return (
    <>
      <div className="searchbar"><span className="spacer" />{pode && <button className="btn btn-primary" onClick={() => setF({ item_id: "", nome: "Inspeção final", c: [{ nome: "", tipo: "variavel", unidade: "", lie: "", lse: "", alvo: "" }] })}>+ Novo plano</button>}</div>
      {planos?.length ? planos.map((p) => (
        <Card key={p.id} titulo={`${p.nome} — item #${p.item_id}`}>
          <table className="tbl"><thead><tr><th>Característica</th><th>Tipo</th><th className="r">LIE</th><th className="r">Alvo</th><th className="r">LSE</th></tr></thead>
            <tbody>{p.caracteristicas.map((c) => <tr key={c.id}><td>{c.nome} <span className="muted">(id {c.id})</span></td><td>{c.tipo}</td><td className="r">{c.lie ?? "—"}</td><td className="r">{c.alvo ?? "—"}</td><td className="r">{c.lse ?? "—"}</td></tr>)}</tbody></table></Card>))
        : <Vazio>Nenhum plano de inspeção.</Vazio>}
      {f && (
        <Modal titulo="Novo plano de inspeção" onClose={() => setF(null)} largo
          rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.item_id || !f.c.every((x) => x.nome)} onClick={salvar}>Criar plano</button></>}>
          <div className="form-grid" style={{ marginBottom: 12 }}>
            <Field rotulo="Item"><select value={f.item_id} onChange={(e) => setF({ ...f, item_id: e.target.value })}><option value="">— escolha —</option>{(itens || []).map((i) => <option key={i.id} value={i.id}>{i.codigo} — {i.descricao}</option>)}</select></Field>
            <Field rotulo="Nome do plano"><input value={f.nome} onChange={(e) => setF({ ...f, nome: e.target.value })} /></Field>
          </div>
          <div className="lines">{f.c.map((x, i) => (
            <div key={i} className="line-item" style={{ gridTemplateColumns: "1fr 110px 80px 90px 90px 90px auto" }}>
              <Field rotulo={i === 0 ? "Característica" : ""}><input value={x.nome} onChange={(e) => upd(i, "nome", e.target.value)} /></Field>
              <Field rotulo={i === 0 ? "Tipo" : ""}><select value={x.tipo} onChange={(e) => upd(i, "tipo", e.target.value)}><option value="variavel">variável</option><option value="atributo">atributo</option></select></Field>
              <Field rotulo={i === 0 ? "Unid." : ""}><input value={x.unidade} onChange={(e) => upd(i, "unidade", e.target.value)} /></Field>
              <Field rotulo={i === 0 ? "LIE" : ""}><input type="number" step="any" value={x.lie} disabled={x.tipo === "atributo"} onChange={(e) => upd(i, "lie", e.target.value)} /></Field>
              <Field rotulo={i === 0 ? "Alvo" : ""}><input type="number" step="any" value={x.alvo} disabled={x.tipo === "atributo"} onChange={(e) => upd(i, "alvo", e.target.value)} /></Field>
              <Field rotulo={i === 0 ? "LSE" : ""}><input type="number" step="any" value={x.lse} disabled={x.tipo === "atributo"} onChange={(e) => upd(i, "lse", e.target.value)} /></Field>
              <button className="btn btn-sm btn-danger" disabled={f.c.length === 1} onClick={() => setF({ ...f, c: f.c.filter((_, j) => j !== i) })}>✕</button></div>))}</div>
          <button className="btn btn-sm" style={{ marginTop: 8 }} onClick={() => setF({ ...f, c: [...f.c, { nome: "", tipo: "variavel", unidade: "", lie: "", lse: "", alvo: "" }] })}>+ Característica</button>
        </Modal>)}
    </>
  );
}

function Cep() {
  const { data: planos } = useApi("/api/qualidade/planos");
  const [id, setId] = useState("");
  const { data: r, loading, error } = useApi(`/api/qualidade/cep/${id}`, undefined, { enabled: !!id });
  const opcoes = (planos || []).flatMap((p) => p.caracteristicas.filter((c) => c.tipo === "variavel").map((c) => ({ id: c.id, rotulo: `${p.nome} · ${c.nome}` })));
  return (
    <>
      <div className="form-row" style={{ marginBottom: 12 }}><Field rotulo="Característica"><select value={id} onChange={(e) => setId(e.target.value)}><option value="">— escolha —</option>{opcoes.map((o) => <option key={o.id} value={o.id}>{o.rotulo}</option>)}</select></Field></div>
      {id && <Carregando loading={loading && !r} error={error}>{r && <>
        {r.mensagem && <div className="warnbox">{r.mensagem}</div>}
        <div className="kpis">
          <Kpi rotulo="Pontos" valor={r.n} /><Kpi rotulo="Média" valor={fmt.num(r.media, 4)} sub={`σ ${fmt.num(r.sigma, 4)}`} />
          <Kpi rotulo="Cpk" valor={r.cpk ?? "—"} tom={r.capacidade === "capaz" ? "ok" : r.capacidade === "marginal" ? "warn" : r.capacidade === "incapaz" ? "bad" : ""} sub={r.capacidade ? `${r.capacidade} · Cp ${r.cp ?? "—"}` : ""} />
          <Kpi rotulo="Em controle" valor={r.em_controle ? "Sim" : "NÃO"} tom={r.em_controle ? "ok" : "bad"} sub={`${r.fora_de_especificacao} fora da especificação`} />
        </div>
        <Card titulo="Carta de controle (indivíduos)">
          <div style={{ height: 300 }}><ResponsiveContainer><LineChart data={r.pontos}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="i" /><YAxis domain={["auto", "auto"]} /><Tooltip />
            {r.ucl !== null && <ReferenceLine y={r.ucl} stroke="#ef4444" strokeDasharray="5 3" label="LSC" />}{r.lcl !== null && <ReferenceLine y={r.lcl} stroke="#ef4444" strokeDasharray="5 3" label="LIC" />}
            {r.media !== null && <ReferenceLine y={r.media} stroke="#16a34a" label="média" />}{r.lse !== null && r.lse !== undefined && <ReferenceLine y={r.lse} stroke="#f59e0b" label="LSE" />}{r.lie !== null && r.lie !== undefined && <ReferenceLine y={r.lie} stroke="#f59e0b" label="LIE" />}
            <Line type="monotone" dataKey="valor" stroke="#1f6feb" dot /></LineChart></ResponsiveContainer></div>
        </Card>
        {r.alertas?.length > 0 && <Card titulo="Sinais de instabilidade" style={{ marginTop: 14 }}>{r.alertas.slice(0, 8).map((a, i) => <div key={i}><Badge tom="warn">regra {a.regra}</Badge> ponto {a.indice}: {a.descricao}</div>)}</Card>}
      </>}</Carregando>}
    </>
  );
}

export default function Qualidade() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("qualidade:gerenciar");
  const [aba, setAba] = useState("painel");
  return (
    <Page titulo="Qualidade" sub="Planos de inspeção, medições, controle estatístico (CEP), não conformidades e bloqueio automático de lote.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "painel", rotulo: "Painel e NCs" }, { id: "inspecoes", rotulo: "Inspeções" }, { id: "cep", rotulo: "CEP" }, { id: "planos", rotulo: "Planos" }]} />
      {aba === "painel" && <Painel pode={pode} podeLiberar={temPermissao("qualidade:liberar")} />}
      {aba === "inspecoes" && <Inspecoes pode={pode} />}
      {aba === "cep" && <Cep />}
      {aba === "planos" && <Planos pode={pode} />}
    </Page>
  );
}
