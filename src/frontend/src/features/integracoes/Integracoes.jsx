import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { API_BASE } from "../../services/api";
import { Badge, Card, Carregando, Field, Modal, Page, StatusBadge, Tabs, useAcao, Vazio } from "../ui";

function Chaves() {
  const { data, loading, error, reload } = useApi("/api/integracoes/chaves");
  const { data: escopos } = useApi("/api/integracoes/escopos");
  const [f, setF] = useState(null);
  const [criada, setCriada] = useState(null);
  const { rodar, ocupado } = useAcao();
  async function criar() {
    let r;
    if (await rodar(async () => { r = await api("/api/integracoes/chaves", { method: "POST", body: { nome: f.nome, escopos: f.escopos } }); })) { setF(null); setCriada(r); reload(); }
  }
  const revogar = (k) => window.confirm(`Revogar a chave “${k.nome}”? Quem a usa perde o acesso imediatamente.`) && rodar(() => api(`/api/integracoes/chaves/${k.id}`, { method: "DELETE" }), "Chave revogada").then((ok) => ok && reload());
  return (
    <>
      <div className="note">A <b>API pública</b> (<span className="mono">{API_BASE}/api/publica/v1</span>) deixa ERP, e-commerce ou BI de terceiros lerem itens, estoque, pedidos, OPs e títulos — e criar pedidos em rascunho. Cada chave tem <b>escopos</b> limitados; envie no header <span className="mono">X-API-Key</span>.</div>
      <div className="searchbar"><span className="spacer" /><button className="btn btn-primary" onClick={() => setF({ nome: "", escopos: ["itens:ler"] })}>+ Nova chave</button></div>
      <Card><Carregando loading={loading && !data} error={error}>
        {data?.length ? <table className="tbl"><thead><tr><th>Nome</th><th>Prefixo</th><th>Escopos</th><th>Último uso</th><th>Status</th><th /></tr></thead>
          <tbody>{data.map((k) => <tr key={k.id}><td>{k.nome}</td><td className="mono">pcp_{k.prefixo}_…</td><td>{k.escopos.map((e) => <Badge key={e}>{e}</Badge>)}</td><td>{fmt.dataHora(k.ultimo_uso)}</td><td><Badge tom={k.ativo ? "ok" : "mute"}>{k.ativo ? "ativa" : "revogada"}</Badge></td>
            <td className="right">{k.ativo && <button className="btn btn-sm btn-danger" onClick={() => revogar(k)}>Revogar</button>}</td></tr>)}</tbody></table>
          : <Vazio>Nenhuma chave criada.</Vazio>}</Carregando></Card>
      {f && (
        <Modal titulo="Nova chave de API" onClose={() => setF(null)} rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || f.nome.length < 2 || !f.escopos.length} onClick={criar}>Criar</button></>}>
          <Field rotulo="Nome (quem vai usar)"><input value={f.nome} onChange={(e) => setF({ ...f, nome: e.target.value })} autoFocus /></Field>
          <div className="lines" style={{ marginTop: 10 }}>{(escopos || []).map((e) => <label key={e} className="check"><input type="checkbox" checked={f.escopos.includes(e)} onChange={(ev) => setF({ ...f, escopos: ev.target.checked ? [...f.escopos, e] : f.escopos.filter((x) => x !== e) })} /> <span className="mono">{e}</span></label>)}</div>
        </Modal>)}
      {criada && (
        <Modal titulo="Chave criada" onClose={() => setCriada(null)} rodape={<button className="btn btn-primary" onClick={() => setCriada(null)}>Já guardei</button>}>
          <div className="warnbox">{criada.aviso}</div>
          <input readOnly value={criada.chave} className="mono" style={{ width: "100%", padding: 10, fontSize: 13 }} onFocus={(e) => e.target.select()} />
        </Modal>)}
    </>
  );
}

function Webhooks() {
  const { data, loading, error, reload } = useApi("/api/integracoes/webhooks");
  const { data: entregas, reload: recEntregas } = useApi("/api/integracoes/entregas", { limite: 30 });
  const [f, setF] = useState(null);
  const [novo, setNovo] = useState(null);
  const { rodar, ocupado } = useAcao();
  async function criar() {
    let r;
    if (await rodar(async () => { r = await api("/api/integracoes/webhooks", { method: "POST", body: { nome: f.nome, url: f.url, eventos: f.eventos.trim() ? f.eventos.split(",").map((x) => x.trim()) : ["*"] } }); })) { setF(null); setNovo(r); reload(); }
  }
  return (
    <>
      <div className="note">Webhooks avisam sistemas externos <b>na hora</b> em que algo acontece (pedido aprovado, OP concluída, compra recebida…). Cada envio é <b>assinado</b> (HMAC-SHA256 no header <span className="mono">X-PCP-Signature</span>) e reenviado com espera crescente se falhar.</div>
      <div className="searchbar"><span className="spacer" /><button className="btn" onClick={() => rodar(() => api("/api/integracoes/entregas/processar", { method: "POST" }), (r) => `${r.enviados} enviado(s), ${r.falhas} falha(s)`).then(recEntregas)}>Processar fila agora</button>
        <button className="btn btn-primary" onClick={() => setF({ nome: "", url: "https://", eventos: "" })}>+ Novo webhook</button></div>
      <Card titulo="Webhooks"><Carregando loading={loading && !data} error={error}>
        {data?.length ? <table className="tbl"><thead><tr><th>Nome</th><th>URL</th><th>Eventos</th><th>Status</th><th /></tr></thead>
          <tbody>{data.map((w) => <tr key={w.id}><td>{w.nome}</td><td className="mono">{w.url}</td><td>{w.eventos.join(", ")}</td><td><Badge tom={w.ativo ? "ok" : "mute"}>{w.ativo ? "ativo" : "pausado"}</Badge></td>
            <td className="right"><button className="btn btn-sm" onClick={() => rodar(() => api(`/api/integracoes/webhooks/${w.id}/${w.ativo ? "desativar" : "ativar"}`, { method: "POST" })).then(reload)}>{w.ativo ? "Pausar" : "Ativar"}</button></td></tr>)}</tbody></table>
          : <Vazio>Nenhum webhook.</Vazio>}</Carregando></Card>
      <Card titulo="Últimas entregas" style={{ marginTop: 14 }}>
        {entregas?.length ? <table className="tbl"><thead><tr><th>#</th><th>Evento</th><th>Status</th><th className="r">Tentativas</th><th>Erro</th><th>Quando</th></tr></thead>
          <tbody>{entregas.map((e) => <tr key={e.id}><td>{e.id}</td><td className="mono">{e.evento}</td><td><StatusBadge status={e.status === "enviado" ? "executada" : e.status === "falhou" ? "falhou" : "proposta"} /></td><td className="r">{e.tentativas}</td><td>{e.erro || "—"}</td><td>{fmt.dataHora(e.criado_em)}</td></tr>)}</tbody></table> : <Vazio>Nenhuma entrega ainda.</Vazio>}
      </Card>
      {f && (
        <Modal titulo="Novo webhook" onClose={() => setF(null)} rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || f.nome.length < 2 || !/^https?:\/\//.test(f.url)} onClick={criar}>Criar</button></>}>
          <div className="form-grid"><Field rotulo="Nome"><input value={f.nome} onChange={(e) => setF({ ...f, nome: e.target.value })} autoFocus /></Field><Field rotulo="URL"><input value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} /></Field>
            <Field rotulo="Eventos (vírgula; vazio = todos)"><input value={f.eventos} onChange={(e) => setF({ ...f, eventos: e.target.value })} placeholder="eventos.PedidoVendaAprovado, eventos.OPConcluida" /></Field></div>
        </Modal>)}
      {novo && (
        <Modal titulo="Webhook criado" onClose={() => setNovo(null)} rodape={<button className="btn btn-primary" onClick={() => setNovo(null)}>Já guardei</button>}>
          <div className="warnbox">Segredo para validar a assinatura (exibido só agora):</div>
          <input readOnly value={novo.segredo} className="mono" style={{ width: "100%", padding: 10 }} onFocus={(e) => e.target.select()} />
        </Modal>)}
    </>
  );
}

export default function Integracoes() {
  const [aba, setAba] = useState("chaves");
  return (
    <Page titulo="Integrações" sub="API pública com chaves por escopo e webhooks assinados — conecte o PCP a ERPs, e-commerce e BI.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "chaves", rotulo: "Chaves de API" }, { id: "webhooks", rotulo: "Webhooks" }]} />
      {aba === "chaves" ? <Chaves /> : <Webhooks />}
    </Page>
  );
}
