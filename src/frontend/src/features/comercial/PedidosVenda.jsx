import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Card, Carregando, Field, Kpi, Modal, Page, StatusBadge, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

function EditorPedido({ inicial, clientes, itens, onClose, onFeito }) {
  const [f, setF] = useState(inicial || { cliente_id: "", entrega_prometida: "", observacoes: "", itens: [{ item_id: "", quantidade: 1, preco_unitario: "", desconto_pct: 0 }] });
  const { rodar, ocupado } = useAcao();
  const upd = (i, k, v) => setF({ ...f, itens: f.itens.map((l, j) => (j === i ? { ...l, [k]: v } : l)) });
  const item = (id) => (itens || []).find((x) => String(x.id) === String(id));
  const total = f.itens.reduce((s, l) => s + (Number(l.quantidade) || 0) * (l.preco_unitario === "" ? Number(item(l.item_id)?.preco_venda || 0) : Number(l.preco_unitario)) * (1 - (Number(l.desconto_pct) || 0) / 100), 0);
  const valido = f.cliente_id && f.itens.length && f.itens.every((l) => l.item_id && Number(l.quantidade) > 0);
  async function salvar() {
    const corpo = { cliente_id: Number(f.cliente_id), entrega_prometida: f.entrega_prometida || null, observacoes: f.observacoes || null,
      itens: f.itens.map((l) => ({ item_id: Number(l.item_id), quantidade: Number(l.quantidade), preco_unitario: l.preco_unitario === "" ? null : Number(l.preco_unitario), desconto_pct: Number(l.desconto_pct || 0) })) };
    const ok = await rodar(() => (f.id ? api(`/api/comercial/pedidos/${f.id}`, { method: "PUT", body: { itens: corpo.itens, entrega_prometida: corpo.entrega_prometida, observacoes: corpo.observacoes } })
      : api("/api/comercial/pedidos", { method: "POST", body: corpo })), "Pedido salvo como rascunho");
    if (ok) { onFeito(); onClose(); }
  }
  return (
    <Modal titulo={f.id ? `Editar ${f.numero}` : "Novo pedido de venda"} onClose={onClose} largo
      rodape={<><span className="muted" style={{ marginRight: "auto" }}>Total: <b>{fmt.moeda(total)}</b></span><button className="btn" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={!valido || ocupado} onClick={salvar}>Salvar rascunho</button></>}>
      <div className="form-grid" style={{ marginBottom: 12 }}>
        <Field rotulo="Cliente"><select value={f.cliente_id} onChange={(e) => setF({ ...f, cliente_id: e.target.value })} disabled={!!f.id}><option value="">— escolha —</option>{(clientes || []).map((c) => <option key={c.id} value={c.id}>{c.razao_social}</option>)}</select></Field>
        <Field rotulo="Entrega prometida"><input type="date" value={f.entrega_prometida || ""} onChange={(e) => setF({ ...f, entrega_prometida: e.target.value })} /></Field>
        <Field rotulo="Observações"><input value={f.observacoes || ""} onChange={(e) => setF({ ...f, observacoes: e.target.value })} /></Field>
      </div>
      <div className="lines">
        {f.itens.map((l, i) => (
          <div key={i} className="line-item" style={{ gridTemplateColumns: "1fr 100px 120px 90px auto" }}>
            <Field rotulo={i === 0 ? "Item" : ""}><select value={l.item_id} onChange={(e) => upd(i, "item_id", e.target.value)}><option value="">— escolha —</option>{(itens || []).map((x) => <option key={x.id} value={x.id}>{x.codigo} — {x.descricao}</option>)}</select></Field>
            <Field rotulo={i === 0 ? "Quantidade" : ""}><input type="number" min="0" step="any" value={l.quantidade} onChange={(e) => upd(i, "quantidade", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Preço unit." : ""}><input type="number" min="0" step="any" value={l.preco_unitario} placeholder={item(l.item_id) ? String(item(l.item_id).preco_venda) : ""} onChange={(e) => upd(i, "preco_unitario", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Desc. %" : ""}><input type="number" min="0" max="100" step="any" value={l.desconto_pct} onChange={(e) => upd(i, "desconto_pct", e.target.value)} /></Field>
            <button className="btn btn-sm btn-danger" onClick={() => setF({ ...f, itens: f.itens.filter((_, j) => j !== i) })} disabled={f.itens.length === 1}>✕</button>
          </div>
        ))}
      </div>
      <button className="btn btn-sm" style={{ marginTop: 10 }} onClick={() => setF({ ...f, itens: [...f.itens, { item_id: "", quantidade: 1, preco_unitario: "", desconto_pct: 0 }] })}>+ Item</button>
    </Modal>
  );
}

function DetalhePedido({ pedido, clientes, itens, pode, onClose, onFeito, onEditar }) {
  const { rodar, ocupado } = useAcao();
  const [exp, setExp] = useState(null);
  const nomeItem = (id) => { const i = (itens || []).find((x) => x.id === id); return i ? `${i.codigo} — ${i.descricao}` : `#${id}`; };
  const cli = (clientes || []).find((c) => c.id === pedido.cliente_id);
  const acao = (rota, msg) => async () => { if (await rodar(() => api(`/api/comercial/pedidos/${pedido.id}/${rota}`, { method: "POST" }), msg)) { onFeito(); onClose(); } };
  async function expedir() {
    const linhas = Object.entries(exp).filter(([, q]) => Number(q) > 0).map(([linha, q]) => ({ linha: Number(linha), quantidade: Number(q) }));
    if (await rodar(() => api(`/api/comercial/pedidos/${pedido.id}/expedir`, { method: "POST", body: { linhas } }), "Expedição registrada — estoque baixado")) { onFeito(); onClose(); }
  }
  return (
    <Modal titulo={`${pedido.numero} — ${cli?.razao_social || "cliente #" + pedido.cliente_id}`} onClose={onClose} largo
      rodape={<>
        <button className="btn" onClick={onClose}>Fechar</button>
        {pode && pedido.status === "rascunho" && <button className="btn" onClick={() => { onClose(); onEditar(pedido); }}>Editar</button>}
        {pode && pedido.status === "rascunho" && <button className="btn btn-primary" disabled={ocupado} onClick={acao("aprovar", "Pedido aprovado — estoque reservado e demanda enviada ao MRP")}>Aprovar</button>}
        {pode && ["aprovado", "em_producao", "parcial"].includes(pedido.status) && !exp && <button className="btn btn-primary" onClick={() => setExp(Object.fromEntries(pedido.itens.map((i) => [i.linha, ""])))}>Expedir…</button>}
        {exp && <button className="btn btn-primary" disabled={ocupado} onClick={expedir}>Confirmar expedição</button>}
        {pode && !["atendido", "cancelado"].includes(pedido.status) && !pedido.itens.some((i) => i.quantidade_atendida > 0) && <button className="btn btn-danger" disabled={ocupado} onClick={acao("cancelar", "Pedido cancelado")}>Cancelar pedido</button>}
      </>}>
      <div className="row" style={{ marginBottom: 10 }}><StatusBadge status={pedido.status} /><span className="muted">Emissão {fmt.data(pedido.emissao)} · Entrega prometida {fmt.data(pedido.entrega_prometida)} · Pagamento {pedido.condicao_pagamento_dias} dias</span></div>
      <table className="tbl"><thead><tr><th>#</th><th>Item</th><th className="r">Qtd</th><th className="r">Preço</th><th className="r">Desc.</th><th className="r">Subtotal</th><th className="r">Atendido</th>{exp && <th className="r">Expedir agora</th>}</tr></thead>
        <tbody>{pedido.itens.map((i) => (
          <tr key={i.linha}><td>{i.linha}</td><td>{nomeItem(i.item_id)}</td><td className="r">{fmt.num(i.quantidade)}</td><td className="r">{fmt.moeda(i.preco_unitario)}</td><td className="r">{fmt.pct(i.desconto_pct)}</td>
            <td className="r">{fmt.moeda(i.subtotal)}</td><td className="r">{fmt.num(i.quantidade_atendida)}</td>
            {exp && <td className="r"><input type="number" min="0" max={i.pendente} step="any" value={exp[i.linha]} onChange={(e) => setExp({ ...exp, [i.linha]: e.target.value })} style={{ width: 90 }} placeholder={String(i.pendente)} /></td>}</tr>))}</tbody></table>
      <div className="right" style={{ marginTop: 10, fontSize: 16 }}>Total <b>{fmt.moeda(pedido.total)}</b></div>
      {pedido.observacoes && <div className="muted">Obs.: {pedido.observacoes}</div>}
    </Modal>
  );
}

export default function PedidosVenda() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("comercial:gerenciar");
  const [status, setStatus] = useState("");
  const { data, loading, error, reload } = useApi("/api/comercial/pedidos", { status, limit: 200 });
  const { data: clientes } = useApi("/api/cadastros/pessoas", { papel: "cliente", limit: 500 });
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const [edit, setEdit] = useState(null);
  const [det, setDet] = useState(null);
  const abertos = (data || []).filter((p) => ["aprovado", "em_producao", "parcial"].includes(p.status));
  return (
    <Page titulo="Pedidos de venda" sub="Do orçamento à expedição. Ao aprovar, o estoque é reservado e a demanda alimenta o MRP."
      acoes={pode && <button className="btn btn-primary" onClick={() => setEdit({})}>+ Novo pedido</button>}>
      <div className="kpis">
        <Kpi rotulo="Pedidos listados" valor={data?.length ?? "—"} />
        <Kpi rotulo="Em carteira" valor={abertos.length} sub="aprovados / em produção / parciais" />
        <Kpi rotulo="Valor em carteira" valor={fmt.moeda(abertos.reduce((s, p) => s + Number(p.total), 0))} />
      </div>
      <div className="searchbar">
        <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Todos os status</option>{["rascunho", "aprovado", "em_producao", "parcial", "atendido", "cancelado"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select>
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Número</th><th>Cliente</th><th>Status</th><th>Emissão</th><th>Entrega</th><th className="r">Itens</th><th className="r">Total</th></tr></thead>
              <tbody>{data.map((p) => { const c = (clientes || []).find((x) => x.id === p.cliente_id); return (
                <tr key={p.id} className="click" onClick={() => setDet(p)}>
                  <td className="mono">{p.numero}</td><td>{c?.razao_social || `#${p.cliente_id}`}</td><td><StatusBadge status={p.status} /></td><td>{fmt.data(p.emissao)}</td><td>{fmt.data(p.entrega_prometida)}</td><td className="r">{p.itens.length}</td><td className="r">{fmt.moeda(p.total)}</td></tr>); })}</tbody>
            </table></div>
          ) : <Vazio>Nenhum pedido ainda.</Vazio>}
        </Carregando>
      </Card>
      {edit && <EditorPedido inicial={edit.id ? { ...edit, itens: edit.itens.map((i) => ({ item_id: i.item_id, quantidade: i.quantidade, preco_unitario: i.preco_unitario, desconto_pct: i.desconto_pct })) } : null}
        clientes={clientes} itens={itens} onClose={() => setEdit(null)} onFeito={reload} />}
      {det && <DetalhePedido pedido={det} clientes={clientes} itens={itens} pode={pode} onClose={() => setDet(null)} onFeito={reload} onEditar={setEdit} />}
    </Page>
  );
}
