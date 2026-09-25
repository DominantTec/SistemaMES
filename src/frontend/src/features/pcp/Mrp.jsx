import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Kpi, Modal, StatusBadge, useAcao, Vazio } from "../ui";

export default function Mrp({ pode }) {
  const { data, loading, error, reload } = useApi("/api/pcp/mrp/sugestoes", { status: "sugerida" });
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const { data: fornecedores } = useApi("/api/cadastros/pessoas", { papel: "fornecedor", limit: 500 });
  const [horizonte, setHorizonte] = useState(90);
  const [resumo, setResumo] = useState(null);
  const [conv, setConv] = useState(null);
  const [forn, setForn] = useState("");
  const { rodar, ocupado } = useAcao();
  const nome = (id) => { const i = (itens || []).find((x) => x.id === id); return i ? `${i.codigo} — ${i.descricao}` : `#${id}`; };

  async function executar() {
    let r;
    const ok = await rodar(async () => { r = await api("/api/pcp/mrp/executar", { method: "POST", body: { horizonte_dias: Number(horizonte) } }); },
      "MRP executado — sugestões atualizadas");
    if (ok) { setResumo(r.resumo); reload(); }
  }
  async function converter(s, fornecedor) {
    const ok = await rodar(() => api(`/api/pcp/mrp/sugestoes/${s.id}/converter`, { method: "POST", body: { fornecedor_id: fornecedor ? Number(fornecedor) : null } }),
      (r) => `${r.tipo === "ordem_producao" ? "OP" : "Pedido de compra"} ${r.numero} criado`);
    if (ok) { setConv(null); reload(); }
  }
  const descartar = (s) => rodar(() => api(`/api/pcp/mrp/sugestoes/${s.id}/descartar`, { method: "POST" }), "Sugestão descartada").then((ok) => ok && reload());
  const prod = (data || []).filter((s) => s.tipo === "producao");
  const comp = (data || []).filter((s) => s.tipo === "compra");
  const atrasadas = (data || []).filter((s) => s.atrasada).length;

  return (
    <>
      <div className="note">O MRP cruza <b>pedidos aprovados</b>, <b>estoque</b>, <b>compras a receber</b> e <b>OPs abertas</b>, explode as estruturas (BOM) nível a nível e sugere o que produzir e comprar — e <b>quando liberar</b>, descontando os lead times.</div>
      <div className="kpis">
        <Kpi rotulo="Sugestões de produção" valor={prod.length} /><Kpi rotulo="Sugestões de compra" valor={comp.length} />
        <Kpi rotulo="Com prazo em risco" valor={atrasadas} tom={atrasadas ? "bad" : "ok"} sub="liberação já deveria ter ocorrido" />
      </div>
      {resumo?.alertas?.length > 0 && <div className="warnbox">{resumo.alertas.slice(0, 5).map((a, i) => <div key={i}>⚠ {a}</div>)}</div>}
      <div className="searchbar">
        <Field rotulo="Horizonte (dias)"><input type="number" min="1" max="730" value={horizonte} onChange={(e) => setHorizonte(e.target.value)} style={{ width: 100 }} /></Field>
        {pode && <button className="btn btn-primary" disabled={ocupado} onClick={executar} style={{ alignSelf: "flex-end" }}>{ocupado ? "Calculando…" : "Executar MRP"}</button>}
      </div>
      <Card titulo="Sugestões abertas">
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Ação</th><th>Item</th><th className="r">Quantidade</th><th>Liberar em</th><th>Necessário em</th><th>Origem da demanda</th><th /></tr></thead>
              <tbody>{data.map((s) => (
                <tr key={s.id}><td><Badge tom={s.tipo === "producao" ? "info" : "warn"}>{s.tipo === "producao" ? "produzir" : "comprar"}</Badge> {s.atrasada && <Badge tom="bad">atrasada</Badge>}</td>
                  <td>{nome(s.item_id)}</td><td className="r">{fmt.num(s.quantidade)}</td><td>{fmt.data(s.liberar_em)}</td><td>{fmt.data(s.necessario_em)}</td><td className="muted">{(s.origens || []).join(", ") || "—"}</td>
                  <td className="right">{pode && <span className="row" style={{ justifyContent: "flex-end", flexWrap: "nowrap" }}>
                    <button className="btn btn-sm btn-primary" disabled={ocupado} onClick={() => (s.tipo === "producao" ? converter(s) : setConv(s))}>{s.tipo === "producao" ? "Criar OP" : "Criar compra"}</button>
                    <button className="btn btn-sm" disabled={ocupado} onClick={() => descartar(s)}>Descartar</button></span>}</td></tr>))}</tbody>
            </table></div>
          ) : <Vazio>Sem sugestões abertas. Aprove pedidos de venda e execute o MRP.</Vazio>}
        </Carregando>
      </Card>
      {conv && (
        <Modal titulo={`Criar pedido de compra — ${nome(conv.item_id)}`} onClose={() => setConv(null)}
          rodape={<><button className="btn" onClick={() => setConv(null)}>Cancelar</button><button className="btn btn-primary" disabled={!forn || ocupado} onClick={() => converter(conv, forn)}>Criar rascunho</button></>}>
          <p>Quantidade sugerida: <b>{fmt.num(conv.quantidade)}</b> · necessário em {fmt.data(conv.necessario_em)}</p>
          <Field rotulo="Fornecedor"><select value={forn} onChange={(e) => setForn(e.target.value)}><option value="">— escolha —</option>{(fornecedores || []).map((f) => <option key={f.id} value={f.id}>{f.razao_social}</option>)}</select></Field>
        </Modal>
      )}
    </>
  );
}
