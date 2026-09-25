import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Kpi, Modal, Page, StatusBadge, Tabs, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

const FORMAS = ["pix", "boleto", "transferencia", "cartao", "dinheiro", "cheque", "compensacao"];
const hoje = () => new Date().toISOString().slice(0, 10);

function Visao() {
  const { data: r, loading, error } = useApi("/api/financeiro/resumo");
  const { data: fluxo } = useApi("/api/financeiro/fluxo-caixa", { dias: 84, passo: 7 });
  const dados = (fluxo || []).map((j) => ({ ...j, janela: `${j.de.slice(8)}/${j.de.slice(5, 7)}`, saidas: -j.saidas }));
  const aging = r ? [["A vencer", r.receber.aging.a_vencer, r.pagar.aging.a_vencer], ["1–30 d", r.receber.aging["1_30"], r.pagar.aging["1_30"]], ["31–60 d", r.receber.aging["31_60"], r.pagar.aging["31_60"]], ["61+ d", r.receber.aging["61_mais"], r.pagar.aging["61_mais"]]] : [];
  return (
    <Carregando loading={loading && !r} error={error}>
      {r && <>
        <div className="kpis">
          <Kpi rotulo="A receber" valor={fmt.moeda(r.receber.em_aberto)} sub={`${r.receber.titulos} título(s)`} tom="ok" />
          <Kpi rotulo="Vencido a receber" valor={fmt.moeda(r.receber.vencido)} tom={r.receber.vencido ? "bad" : ""} />
          <Kpi rotulo="A pagar" valor={fmt.moeda(r.pagar.em_aberto)} sub={`${r.pagar.titulos} título(s)`} tom="warn" />
          <Kpi rotulo="Vencido a pagar" valor={fmt.moeda(r.pagar.vencido)} tom={r.pagar.vencido ? "bad" : ""} />
          <Kpi rotulo="Saldo líquido" valor={fmt.moeda(r.saldo_liquido)} tom={r.saldo_liquido >= 0 ? "ok" : "bad"} sub="receber − pagar" />
        </div>
        <div className="grid-2">
          <Card titulo="Fluxo de caixa projetado (12 semanas)">
            <div style={{ height: 280 }}><ResponsiveContainer>
              <ComposedChart data={dados}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="janela" /><YAxis tickFormatter={(v) => `${Math.round(v / 1000)}k`} />
                <Tooltip formatter={(v) => fmt.moeda(v)} /><Legend />
                <Bar dataKey="entradas" name="Entradas" fill="#22c55e" /><Bar dataKey="saidas" name="Saídas" fill="#ef4444" />
                <Line type="monotone" dataKey="saldo_acumulado" name="Saldo acumulado" stroke="#1f6feb" strokeWidth={2} dot={false} /></ComposedChart></ResponsiveContainer></div>
          </Card>
          <Card titulo="Aging — vencimentos">
            <div style={{ height: 280 }}><ResponsiveContainer>
              <BarChart data={aging.map(([faixa, rec, pag]) => ({ faixa, receber: rec, pagar: pag }))}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="faixa" /><YAxis tickFormatter={(v) => `${Math.round(v / 1000)}k`} />
                <Tooltip formatter={(v) => fmt.moeda(v)} /><Legend /><Bar dataKey="receber" name="A receber" fill="#22c55e" /><Bar dataKey="pagar" name="A pagar" fill="#f59e0b" /></BarChart></ResponsiveContainer></div>
          </Card>
        </div>
      </>}
    </Carregando>
  );
}

function Titulos({ tipo, pode }) {
  const [status, setStatus] = useState("");
  const [venc, setVenc] = useState(false);
  const { data, loading, error, reload } = useApi("/api/financeiro/titulos", { tipo, status, vencidos: venc ? "true" : "", limit: 300 });
  const { data: pessoas } = useApi("/api/cadastros/pessoas", { papel: tipo === "receber" ? "cliente" : "fornecedor", limit: 500 });
  const [baixa, setBaixa] = useState(null);
  const [novo, setNovo] = useState(null);
  const { rodar, ocupado } = useAcao();
  const nome = (id) => pessoas?.find((p) => p.id === id)?.razao_social || (id ? `#${id}` : "—");
  const hj = hoje();
  async function confirmarBaixa() {
    const corpo = { valor: baixa.valor === "" ? null : Number(baixa.valor), data: baixa.data || null, forma: baixa.forma || null };
    if (await rodar(() => api(`/api/financeiro/titulos/${baixa.id}/baixar`, { method: "POST", body: corpo }), tipo === "receber" ? "Recebimento registrado" : "Pagamento registrado")) { setBaixa(null); reload(); }
  }
  async function salvarNovo() {
    const corpo = { tipo, valor: Number(novo.valor), vencimento: novo.vencimento, descricao: novo.descricao, pessoa_id: novo.pessoa_id ? Number(novo.pessoa_id) : null, categoria: novo.categoria || null };
    if (await rodar(() => api("/api/financeiro/titulos", { method: "POST", body: corpo }), "Título criado")) { setNovo(null); reload(); }
  }
  return (
    <>
      <div className="searchbar">
        <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Todos</option><option value="aberto">Abertos</option><option value="parcial">Parciais</option><option value="pago">Pagos</option><option value="cancelado">Cancelados</option></select>
        <label className="check"><input type="checkbox" checked={venc} onChange={(e) => setVenc(e.target.checked)} /> Só vencidos</label>
        <span className="spacer" />
        {pode && <button className="btn btn-primary" onClick={() => setNovo({ valor: "", vencimento: hj, descricao: "", pessoa_id: "", categoria: "" })}>+ Novo título</button>}
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Vencimento</th><th>{tipo === "receber" ? "Cliente" : "Fornecedor"}</th><th>Descrição</th><th>Categoria</th><th>Status</th><th className="r">Valor</th><th className="r">Saldo</th><th /></tr></thead>
              <tbody>{data.map((t) => (
                <tr key={t.id}><td>{fmt.data(t.vencimento)} {["aberto", "parcial"].includes(t.status) && t.vencimento < hj && <Badge tom="bad">vencido</Badge>}</td><td>{nome(t.pessoa_id)}</td><td>{t.descricao}</td><td>{t.categoria || "—"}</td>
                  <td><StatusBadge status={t.status} /></td><td className="r">{fmt.moeda(t.valor)}</td><td className="r">{fmt.moeda(t.saldo)}</td>
                  <td className="right">{pode && ["aberto", "parcial"].includes(t.status) && <button className="btn btn-sm btn-primary" onClick={() => setBaixa({ id: t.id, valor: "", data: hj, forma: "", saldo: t.saldo })}>{tipo === "receber" ? "Receber" : "Pagar"}</button>}</td></tr>))}</tbody>
            </table></div>
          ) : <Vazio>Nenhum título. Eles nascem sozinhos ao expedir vendas e receber compras — ou crie um avulso.</Vazio>}
        </Carregando>
      </Card>
      {baixa && (
        <Modal titulo={tipo === "receber" ? "Registrar recebimento" : "Registrar pagamento"} onClose={() => setBaixa(null)}
          rodape={<><button className="btn" onClick={() => setBaixa(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado} onClick={confirmarBaixa}>Confirmar</button></>}>
          <div className="form-grid">
            <Field rotulo={`Valor (saldo ${fmt.moeda(baixa.saldo)}) — vazio = total`}><input type="number" min="0" step="0.01" value={baixa.valor} onChange={(e) => setBaixa({ ...baixa, valor: e.target.value })} /></Field>
            <Field rotulo="Data"><input type="date" value={baixa.data} onChange={(e) => setBaixa({ ...baixa, data: e.target.value })} /></Field>
            <Field rotulo="Forma"><select value={baixa.forma} onChange={(e) => setBaixa({ ...baixa, forma: e.target.value })}><option value="">—</option>{FORMAS.map((f) => <option key={f}>{f}</option>)}</select></Field>
          </div>
        </Modal>)}
      {novo && (
        <Modal titulo={`Novo título a ${tipo === "receber" ? "receber" : "pagar"}`} onClose={() => setNovo(null)}
          rodape={<><button className="btn" onClick={() => setNovo(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !(Number(novo.valor) > 0) || novo.descricao.length < 2} onClick={salvarNovo}>Salvar</button></>}>
          <div className="form-grid">
            <Field rotulo="Descrição"><input value={novo.descricao} onChange={(e) => setNovo({ ...novo, descricao: e.target.value })} autoFocus /></Field>
            <Field rotulo="Valor (R$)"><input type="number" min="0" step="0.01" value={novo.valor} onChange={(e) => setNovo({ ...novo, valor: e.target.value })} /></Field>
            <Field rotulo="Vencimento"><input type="date" value={novo.vencimento} onChange={(e) => setNovo({ ...novo, vencimento: e.target.value })} /></Field>
            <Field rotulo={tipo === "receber" ? "Cliente" : "Fornecedor"}><select value={novo.pessoa_id} onChange={(e) => setNovo({ ...novo, pessoa_id: e.target.value })}><option value="">—</option>{(pessoas || []).map((p) => <option key={p.id} value={p.id}>{p.razao_social}</option>)}</select></Field>
            <Field rotulo="Categoria"><input value={novo.categoria} onChange={(e) => setNovo({ ...novo, categoria: e.target.value })} placeholder="ex.: energia, aluguel" /></Field>
          </div>
        </Modal>)}
    </>
  );
}

function Custos() {
  const { data, loading, error } = useApi("/api/financeiro/custos/ordens");
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const nome = (id) => itens?.find((i) => i.id === id)?.codigo || `#${id}`;
  const cor = (p) => (p === null || p === undefined ? undefined : p > 5 ? "#b91c1c" : p < -5 ? "#15803d" : undefined);
  return (
    <>
      <div className="note">Custo <b>padrão</b> (BOM × custo cadastrado + tempos do roteiro) contra o <b>real</b> (material consumido a custo médio + horas-máquina). A variação mostra onde o processo está custando mais — ou menos — que o previsto.</div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>OP</th><th>Item</th><th className="r">Boas</th><th className="r">Refugo</th><th className="r">Padrão (un)</th><th className="r">Real (un)</th><th className="r">Variação</th><th className="r">Custo do refugo</th></tr></thead>
              <tbody>{data.map((c) => (
                <tr key={c.ordem_id}><td className="mono">{c.numero}</td><td>{nome(c.item_id)}</td><td className="r">{fmt.num(c.quantidade_boa)}</td><td className="r">{fmt.num(c.quantidade_refugo)}</td>
                  <td className="r">{fmt.moeda(c.padrao.unitario)}</td><td className="r">{fmt.moeda(c.real.unitario)}</td>
                  <td className="r" style={{ color: cor(c.variacao.pct), fontWeight: 600 }}>{fmt.moeda(c.variacao.valor)} ({fmt.pct(c.variacao.pct)})</td><td className="r">{fmt.moeda(c.custo_do_refugo)}</td></tr>))}</tbody>
            </table></div>
          ) : <Vazio>Sem OPs com produção apontada ainda.</Vazio>}
        </Carregando>
      </Card>
    </>
  );
}

function Margens() {
  const { data: pedidos } = useApi("/api/comercial/pedidos", { limit: 100 });
  const [id, setId] = useState("");
  const { data: m, loading, error } = useApi(`/api/financeiro/margem/pedidos/${id}`, undefined, { enabled: !!id });
  return (
    <>
      <div className="form-row" style={{ marginBottom: 12 }}>
        <Field rotulo="Pedido de venda"><select value={id} onChange={(e) => setId(e.target.value)}><option value="">— escolha —</option>{(pedidos || []).map((p) => <option key={p.id} value={p.id}>{p.numero} — {fmt.moeda(p.total)}</option>)}</select></Field>
      </div>
      {id && <Carregando loading={loading && !m} error={error}>{m && <>
        <div className="kpis"><Kpi rotulo="Receita" valor={fmt.moeda(m.receita)} /><Kpi rotulo="Custo" valor={fmt.moeda(m.custo)} /><Kpi rotulo="Margem" valor={fmt.moeda(m.margem)} tom={m.margem >= 0 ? "ok" : "bad"} sub={fmt.pct(m.margem_pct)} /></div>
        {m.estimado && <div className="warnbox">Pedido ainda não expedido: custo <b>estimado</b> pelo custo médio/padrão.</div>}
        <Card><table className="tbl"><thead><tr><th>Item</th><th className="r">Qtd</th><th className="r">Receita</th><th className="r">Custo</th><th className="r">Margem</th></tr></thead>
          <tbody>{m.linhas.map((l, i) => <tr key={i}><td>#{l.item_id}</td><td className="r">{fmt.num(l.quantidade)}</td><td className="r">{fmt.moeda(l.receita)}</td><td className="r">{fmt.moeda(l.custo)}</td><td className="r">{fmt.moeda(l.margem)} ({fmt.pct(l.margem_pct)})</td></tr>)}</tbody></table></Card></>}</Carregando>}
    </>
  );
}

export default function Financeiro() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("financeiro:gerenciar");
  const [aba, setAba] = useState("visao");
  return (
    <Page titulo="Financeiro e Custos" sub="Contas a receber e a pagar geradas pela operação, fluxo de caixa, custo real das OPs e margem dos pedidos.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "visao", rotulo: "Visão geral" }, { id: "receber", rotulo: "A receber" }, { id: "pagar", rotulo: "A pagar" }, { id: "custos", rotulo: "Custo das OPs" }, { id: "margem", rotulo: "Margem por pedido" }]} />
      {aba === "visao" && <Visao />}
      {aba === "receber" && <Titulos tipo="receber" pode={pode} />}
      {aba === "pagar" && <Titulos tipo="pagar" pode={pode} />}
      {aba === "custos" && <Custos />}
      {aba === "margem" && <Margens />}
    </Page>
  );
}
