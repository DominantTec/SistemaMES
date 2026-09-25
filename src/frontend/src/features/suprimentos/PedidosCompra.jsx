import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Card, Carregando, Field, Kpi, Modal, Page, StatusBadge, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

function EditorCompra({ inicial, fornecedores, itens, onClose, onFeito }) {
  const [f, setF] = useState(inicial || { fornecedor_id: "", previsao_entrega: "", observacoes: "", itens: [{ item_id: "", quantidade: 1, preco_unitario: "" }] });
  const { rodar, ocupado } = useAcao();
  const upd = (i, k, v) => setF({ ...f, itens: f.itens.map((l, j) => (j === i ? { ...l, [k]: v } : l)) });
  const item = (id) => (itens || []).find((x) => String(x.id) === String(id));
  const total = f.itens.reduce((s, l) => s + (Number(l.quantidade) || 0) * (l.preco_unitario === "" ? Number(item(l.item_id)?.custo_padrao || 0) : Number(l.preco_unitario)), 0);
  const valido = f.fornecedor_id && f.itens.every((l) => l.item_id && Number(l.quantidade) > 0);
  async function salvar() {
    const itensCorpo = f.itens.map((l) => ({ item_id: Number(l.item_id), quantidade: Number(l.quantidade), preco_unitario: l.preco_unitario === "" ? null : Number(l.preco_unitario) }));
    const ok = await rodar(() => (f.id ? api(`/api/suprimentos/pedidos/${f.id}`, { method: "PUT", body: { itens: itensCorpo, previsao_entrega: f.previsao_entrega || null, observacoes: f.observacoes || null } })
      : api("/api/suprimentos/pedidos", { method: "POST", body: { fornecedor_id: Number(f.fornecedor_id), itens: itensCorpo, previsao_entrega: f.previsao_entrega || null, observacoes: f.observacoes || null } })), "Pedido de compra salvo (rascunho)");
    if (ok) { onFeito(); onClose(); }
  }
  return (
    <Modal titulo={f.id ? `Editar ${f.numero}` : "Novo pedido de compra"} onClose={onClose} largo
      rodape={<><span className="muted" style={{ marginRight: "auto" }}>Total: <b>{fmt.moeda(total)}</b></span><button className="btn" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={!valido || ocupado} onClick={salvar}>Salvar rascunho</button></>}>
      <div className="form-grid" style={{ marginBottom: 12 }}>
        <Field rotulo="Fornecedor"><select value={f.fornecedor_id} onChange={(e) => setF({ ...f, fornecedor_id: e.target.value })} disabled={!!f.id}><option value="">— escolha —</option>{(fornecedores || []).map((c) => <option key={c.id} value={c.id}>{c.razao_social}</option>)}</select></Field>
        <Field rotulo="Previsão de entrega"><input type="date" value={f.previsao_entrega || ""} onChange={(e) => setF({ ...f, previsao_entrega: e.target.value })} /></Field>
        <Field rotulo="Observações"><input value={f.observacoes || ""} onChange={(e) => setF({ ...f, observacoes: e.target.value })} /></Field>
      </div>
      <div className="lines">
        {f.itens.map((l, i) => (
          <div key={i} className="line-item" style={{ gridTemplateColumns: "1fr 110px 130px auto" }}>
            <Field rotulo={i === 0 ? "Item" : ""}><select value={l.item_id} onChange={(e) => upd(i, "item_id", e.target.value)}><option value="">— escolha —</option>{(itens || []).map((x) => <option key={x.id} value={x.id}>{x.codigo} — {x.descricao}</option>)}</select></Field>
            <Field rotulo={i === 0 ? "Quantidade" : ""}><input type="number" min="0" step="any" value={l.quantidade} onChange={(e) => upd(i, "quantidade", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Preço unit." : ""}><input type="number" min="0" step="any" value={l.preco_unitario} placeholder={item(l.item_id) ? String(item(l.item_id).custo_padrao) : ""} onChange={(e) => upd(i, "preco_unitario", e.target.value)} /></Field>
            <button className="btn btn-sm btn-danger" onClick={() => setF({ ...f, itens: f.itens.filter((_, j) => j !== i) })} disabled={f.itens.length === 1}>✕</button>
          </div>
        ))}
      </div>
      <button className="btn btn-sm" style={{ marginTop: 10 }} onClick={() => setF({ ...f, itens: [...f.itens, { item_id: "", quantidade: 1, preco_unitario: "" }] })}>+ Item</button>
    </Modal>
  );
}

function DetalheCompra({ pedido, fornecedores, itens, pode, onClose, onFeito, onEditar }) {
  const { rodar, ocupado } = useAcao();
  const [rec, setRec] = useState(null);
  const [nf, setNf] = useState("");
  const nomeItem = (id) => { const i = (itens || []).find((x) => x.id === id); return i ? `${i.codigo} — ${i.descricao}` : `#${id}`; };
  const controla = (id) => (itens || []).find((x) => x.id === id)?.controla_lote;
  const forn = (fornecedores || []).find((c) => c.id === pedido.fornecedor_id);
  const acao = (rota, msg) => async () => { if (await rodar(() => api(`/api/suprimentos/pedidos/${pedido.id}/${rota}`, { method: "POST" }), msg)) { onFeito(); onClose(); } };
  async function receber() {
    const linhas = Object.entries(rec).filter(([, v]) => Number(v.q) > 0).map(([linha, v]) => ({ linha: Number(linha), quantidade: Number(v.q), lote_codigo: v.lote || null, validade: v.validade || null }));
    if (await rodar(() => api(`/api/suprimentos/pedidos/${pedido.id}/receber`, { method: "POST", body: { linhas, nota_fiscal: nf || null } }), "Recebimento registrado — estoque atualizado")) { onFeito(); onClose(); }
  }
  return (
    <Modal titulo={`${pedido.numero} — ${forn?.razao_social || "fornecedor #" + pedido.fornecedor_id}`} onClose={onClose} largo
      rodape={<>
        <button className="btn" onClick={onClose}>Fechar</button>
        {pode && pedido.status === "rascunho" && <button className="btn" onClick={() => { onClose(); onEditar(pedido); }}>Editar</button>}
        {pode && pedido.status === "rascunho" && <button className="btn btn-primary" disabled={ocupado} onClick={acao("enviar", "Pedido enviado ao fornecedor")}>Enviar</button>}
        {pode && ["enviado", "parcial"].includes(pedido.status) && !rec && <button className="btn btn-primary" onClick={() => setRec(Object.fromEntries(pedido.itens.map((i) => [i.linha, { q: "", lote: "", validade: "" }])))}>Receber…</button>}
        {rec && <button className="btn btn-primary" disabled={ocupado} onClick={receber}>Confirmar recebimento</button>}
        {pode && !["recebido", "cancelado"].includes(pedido.status) && !pedido.itens.some((i) => i.quantidade_recebida > 0) && <button className="btn btn-danger" disabled={ocupado} onClick={acao("cancelar", "Pedido cancelado")}>Cancelar pedido</button>}
      </>}>
      <div className="row" style={{ marginBottom: 10 }}><StatusBadge status={pedido.status} /><span className="muted">Emissão {fmt.data(pedido.emissao)} · Previsão {fmt.data(pedido.previsao_entrega)}</span></div>
      {rec && <div className="form-row" style={{ marginBottom: 10 }}><Field rotulo="Nota fiscal"><input value={nf} onChange={(e) => setNf(e.target.value)} /></Field></div>}
      <table className="tbl"><thead><tr><th>#</th><th>Item</th><th className="r">Pedido</th><th className="r">Recebido</th><th className="r">Preço</th><th className="r">Subtotal</th>{rec && <><th className="r">Receber agora</th><th>Lote</th><th>Validade</th></>}</tr></thead>
        <tbody>{pedido.itens.map((i) => (
          <tr key={i.linha}><td>{i.linha}</td><td>{nomeItem(i.item_id)}</td><td className="r">{fmt.num(i.quantidade)}</td><td className="r">{fmt.num(i.quantidade_recebida)}</td><td className="r">{fmt.moeda(i.preco_unitario)}</td><td className="r">{fmt.moeda(i.subtotal)}</td>
            {rec && <>
              <td className="r"><input type="number" min="0" step="any" value={rec[i.linha].q} placeholder={String(i.pendente)} onChange={(e) => setRec({ ...rec, [i.linha]: { ...rec[i.linha], q: e.target.value } })} style={{ width: 90 }} /></td>
              <td><input value={rec[i.linha].lote} disabled={!controla(i.item_id)} placeholder={controla(i.item_id) ? "obrigatório" : "—"} onChange={(e) => setRec({ ...rec, [i.linha]: { ...rec[i.linha], lote: e.target.value } })} style={{ width: 110 }} /></td>
              <td><input type="date" value={rec[i.linha].validade} disabled={!controla(i.item_id)} onChange={(e) => setRec({ ...rec, [i.linha]: { ...rec[i.linha], validade: e.target.value } })} /></td></>}</tr>))}</tbody></table>
      <div className="right" style={{ marginTop: 10, fontSize: 16 }}>Total <b>{fmt.moeda(pedido.total)}</b></div>
    </Modal>
  );
}

export default function PedidosCompra() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("suprimentos:gerenciar");
  const [status, setStatus] = useState("");
  const { data, loading, error, reload } = useApi("/api/suprimentos/pedidos", { status, limit: 200 });
  const { data: fornecedores } = useApi("/api/cadastros/pessoas", { papel: "fornecedor", limit: 500 });
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const [edit, setEdit] = useState(null);
  const [det, setDet] = useState(null);
  const abertos = (data || []).filter((p) => ["enviado", "parcial"].includes(p.status));
  return (
    <Page titulo="Compras" sub="Pedidos de compra e recebimento. Cada recebimento vira entrada no estoque, com lote e custo."
      acoes={pode && <button className="btn btn-primary" onClick={() => setEdit({})}>+ Novo pedido</button>}>
      <div className="kpis">
        <Kpi rotulo="Pedidos listados" valor={data?.length ?? "—"} />
        <Kpi rotulo="A receber" valor={abertos.length} sub="enviados / parciais" />
        <Kpi rotulo="Valor a receber" valor={fmt.moeda(abertos.reduce((s, p) => s + Number(p.total), 0))} />
      </div>
      <div className="searchbar">
        <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Todos os status</option>{["rascunho", "enviado", "parcial", "recebido", "cancelado"].map((s) => <option key={s} value={s}>{s}</option>)}</select>
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Número</th><th>Fornecedor</th><th>Status</th><th>Emissão</th><th>Previsão</th><th className="r">Itens</th><th className="r">Total</th></tr></thead>
              <tbody>{data.map((p) => { const f = (fornecedores || []).find((x) => x.id === p.fornecedor_id); return (
                <tr key={p.id} className="click" onClick={() => setDet(p)}>
                  <td className="mono">{p.numero}</td><td>{f?.razao_social || `#${p.fornecedor_id}`}</td><td><StatusBadge status={p.status} /></td><td>{fmt.data(p.emissao)}</td><td>{fmt.data(p.previsao_entrega)}</td><td className="r">{p.itens.length}</td><td className="r">{fmt.moeda(p.total)}</td></tr>); })}</tbody>
            </table></div>
          ) : <Vazio>Nenhum pedido de compra. O MRP sugere compras em Planejamento → MRP.</Vazio>}
        </Carregando>
      </Card>
      {edit && <EditorCompra inicial={edit.id ? { ...edit, itens: edit.itens.map((i) => ({ item_id: i.item_id, quantidade: i.quantidade, preco_unitario: i.preco_unitario })) } : null}
        fornecedores={fornecedores} itens={itens} onClose={() => setEdit(null)} onFeito={reload} />}
      {det && <DetalheCompra pedido={det} fornecedores={fornecedores} itens={itens} pode={pode} onClose={() => setDet(null)} onFeito={reload} onEditar={setEdit} />}
    </Page>
  );
}
