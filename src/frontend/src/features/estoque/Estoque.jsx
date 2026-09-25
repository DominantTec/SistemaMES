import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Kpi, Modal, Page, Tabs, useAcao, useDebounced, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

const TIPOS_MOV = [
  ["entrada_compra", "Entrada (compra/avulsa)"], ["entrada_producao", "Entrada de produção"], ["saida_producao", "Saída p/ produção"],
  ["saida_venda", "Saída (venda)"], ["devolucao", "Devolução (entrada)"], ["ajuste", "Ajuste (± com sinal)"],
];

function ModalMovimento({ item, depositos, onClose, onFeito }) {
  const [f, setF] = useState({ tipo: "entrada_compra", quantidade: "", deposito_id: "", lote_codigo: "", validade: "", observacao: "" });
  const { rodar, ocupado } = useAcao();
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  async function salvar() {
    const corpo = { item_id: item.id, tipo: f.tipo, quantidade: Number(f.quantidade), deposito_id: f.deposito_id ? Number(f.deposito_id) : null,
      lote_codigo: f.lote_codigo || null, validade: f.validade || null, observacao: f.observacao || null };
    if (await rodar(() => api("/api/estoque/movimentos", { method: "POST", body: corpo }), "Movimento registrado")) { onFeito(); onClose(); }
  }
  return (
    <Modal titulo={`Movimentar ${item.codigo}`} onClose={onClose}
      rodape={<><button className="btn" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.quantidade} onClick={salvar}>Registrar</button></>}>
      <div className="form-grid">
        <Field rotulo="Tipo"><select value={f.tipo} onChange={set("tipo")}>{TIPOS_MOV.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        <Field rotulo={f.tipo === "ajuste" ? "Quantidade (negativa = baixa)" : "Quantidade"}><input type="number" step="any" value={f.quantidade} onChange={set("quantidade")} autoFocus /></Field>
        <Field rotulo="Depósito"><select value={f.deposito_id} onChange={set("deposito_id")}><option value="">Padrão</option>{(depositos || []).map((d) => <option key={d.id} value={d.id}>{d.nome}</option>)}</select></Field>
        <Field rotulo="Lote (se o item controla lote)"><input value={f.lote_codigo} onChange={set("lote_codigo")} /></Field>
        <Field rotulo="Validade do lote"><input type="date" value={f.validade} onChange={set("validade")} /></Field>
        <Field rotulo="Observação"><input value={f.observacao} onChange={set("observacao")} /></Field>
      </div>
      <div className="note" style={{ marginTop: 12 }}>O estoque é um <b>livro-razão</b>: movimentos não são editados nem apagados. Erros se corrigem com um ajuste ou inventário — tudo fica rastreável.</div>
    </Modal>
  );
}

function ModalInventario({ item, depositos, onClose, onFeito }) {
  const [dep, setDep] = useState("");
  const [contado, setContado] = useState("");
  const { rodar, ocupado } = useAcao();
  const depId = dep || depositos?.[0]?.id;
  async function salvar() {
    const r = await rodar(() => api("/api/estoque/inventario", { method: "POST", body: { item_id: item.id, deposito_id: Number(depId), contado: Number(contado) } }),
      (x) => (x.ajuste === null ? "Contagem confere com o sistema" : `Ajuste de ${fmt.num(x.ajuste)} registrado`));
    if (r) { onFeito(); onClose(); }
  }
  return (
    <Modal titulo={`Inventário — ${item.codigo}`} onClose={onClose}
      rodape={<><button className="btn" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || contado === ""} onClick={salvar}>Ajustar ao contado</button></>}>
      <div className="form-grid">
        <Field rotulo="Depósito"><select value={dep} onChange={(e) => setDep(e.target.value)}>{(depositos || []).map((d) => <option key={d.id} value={d.id}>{d.nome}</option>)}</select></Field>
        <Field rotulo="Quantidade contada"><input type="number" min="0" step="any" value={contado} onChange={(e) => setContado(e.target.value)} autoFocus /></Field>
      </div>
    </Modal>
  );
}

function DetalheItem({ linha, depositos, onClose }) {
  const it = linha.item;
  const { data } = useApi(`/api/estoque/itens/${it.id}`);
  const { data: lotes } = useApi("/api/estoque/lotes", { item_id: it.id }, { enabled: it.controla_lote });
  const { data: movs } = useApi("/api/estoque/movimentos", { item_id: it.id, limit: 30 });
  const dep = Object.fromEntries((depositos || []).map((d) => [d.id, d.nome]));
  return (
    <Modal titulo={`${it.codigo} — ${it.descricao}`} onClose={onClose} largo rodape={<button className="btn" onClick={onClose}>Fechar</button>}>
      <div className="kpis">
        <Kpi rotulo="Físico" valor={fmt.num(linha.fisico)} sub={it.unidade} />
        <Kpi rotulo="Reservado" valor={fmt.num(linha.reservado)} />
        <Kpi rotulo="Disponível" valor={fmt.num(linha.disponivel)} tom={linha.abaixo_minimo ? "bad" : "ok"} sub={`mínimo ${fmt.num(it.estoque_minimo)}`} />
      </div>
      {data?.locais?.length > 0 && <Card titulo="Saldo por depósito / lote"><table className="tbl"><thead><tr><th>Depósito</th><th>Lote</th><th className="r">Saldo</th></tr></thead>
        <tbody>{data.locais.map((l, i) => <tr key={i}><td>{dep[l.deposito_id]}</td><td>{l.lote_id ?? "—"}</td><td className="r">{fmt.num(l.saldo)}</td></tr>)}</tbody></table></Card>}
      {lotes?.length > 0 && <Card titulo="Lotes (FEFO: vence primeiro, sai primeiro)"><table className="tbl"><thead><tr><th>Lote</th><th>Validade</th><th>Status</th><th className="r">Saldo</th></tr></thead>
        <tbody>{lotes.map((l) => <tr key={l.id}><td className="mono">{l.codigo}</td><td>{fmt.data(l.validade)}</td><td><Badge tom={l.status === "liberado" ? "ok" : "warn"}>{l.status}</Badge></td><td className="r">{fmt.num(l.saldo)}</td></tr>)}</tbody></table></Card>}
      <Card titulo="Últimos movimentos">
        {movs?.length ? <table className="tbl"><thead><tr><th>Quando</th><th>Tipo</th><th className="r">Qtd</th><th>Documento</th><th>Usuário</th></tr></thead>
          <tbody>{movs.map((m) => <tr key={m.id}><td>{fmt.dataHora(m.ocorrido_em)}</td><td>{m.tipo.replace(/_/g, " ")}</td><td className="r" style={{ color: m.quantidade < 0 ? "#b91c1c" : "#15803d" }}>{m.quantidade > 0 ? "+" : ""}{fmt.num(m.quantidade)}</td><td>{m.doc_tipo ? `${m.doc_tipo} #${m.doc_id}` : "—"}</td><td>{m.usuario || "—"}</td></tr>)}</tbody></table> : <Vazio>Sem movimentos.</Vazio>}
      </Card>
    </Modal>
  );
}

export default function Estoque() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("estoque:gerenciar");
  const [q, setQ] = useState("");
  const [so, setSo] = useState(false);
  const dq = useDebounced(q);
  const { data, loading, error, reload } = useApi("/api/estoque/posicao", { q: dq, abaixo_minimo: so ? "true" : "", limit: 300 });
  const { data: depositos } = useApi("/api/estoque/depositos");
  const [mov, setMov] = useState(null);
  const [inv, setInv] = useState(null);
  const [det, setDet] = useState(null);
  const total = data?.length || 0;
  const abaixo = (data || []).filter((l) => l.abaixo_minimo).length;
  return (
    <Page titulo="Estoque" sub="Posição em tempo real: físico, reservado e disponível — com lotes, FEFO e rastreabilidade de cada movimento.">
      <div className="kpis">
        <Kpi rotulo="Itens listados" valor={total} />
        <Kpi rotulo="Abaixo do mínimo" valor={abaixo} tom={abaixo ? "bad" : "ok"} sub="risco de ruptura" />
        <Kpi rotulo="Depósitos" valor={depositos?.length ?? "—"} />
      </div>
      <div className="searchbar">
        <input placeholder="Buscar item…" value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="check"><input type="checkbox" checked={so} onChange={(e) => setSo(e.target.checked)} /> Só abaixo do mínimo</label>
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Código</th><th>Descrição</th><th>Tipo</th><th className="r">Físico</th><th className="r">Reservado</th><th className="r">Disponível</th><th className="r">Mínimo</th><th /></tr></thead>
              <tbody>{data.map((l) => (
                <tr key={l.item.id} className="click" onClick={() => setDet(l)}>
                  <td className="mono">{l.item.codigo}</td><td>{l.item.descricao}</td><td><Badge>{l.item.tipo.replace("_", " ")}</Badge></td>
                  <td className="r">{fmt.num(l.fisico)}</td><td className="r">{fmt.num(l.reservado)}</td>
                  <td className="r" style={{ fontWeight: 700, color: l.abaixo_minimo ? "#b91c1c" : undefined }}>{fmt.num(l.disponivel)}</td>
                  <td className="r">{fmt.num(l.item.estoque_minimo)}</td>
                  <td className="right">{pode && <span className="row" style={{ justifyContent: "flex-end" }} onClick={(e) => e.stopPropagation()}>
                    <button className="btn btn-sm" onClick={() => setMov(l.item)}>Movimentar</button><button className="btn btn-sm" onClick={() => setInv(l.item)}>Inventário</button></span>}</td>
                </tr>))}</tbody>
            </table></div>
          ) : <Vazio>Nenhum item encontrado. Cadastre itens em Cadastros.</Vazio>}
        </Carregando>
      </Card>
      {mov && <ModalMovimento item={mov} depositos={depositos} onClose={() => setMov(null)} onFeito={reload} />}
      {inv && <ModalInventario item={inv} depositos={depositos} onClose={() => setInv(null)} onFeito={reload} />}
      {det && <DetalheItem linha={det} depositos={depositos} onClose={() => setDet(null)} />}
    </Page>
  );
}
