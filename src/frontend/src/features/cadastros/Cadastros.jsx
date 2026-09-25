import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Modal, Page, Tabs, useAcao, useDebounced, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";
import ItemDetalhe from "./ItemDetalhe";

const TIPOS_ITEM = [
  ["acabado", "Produto acabado"], ["semiacabado", "Semiacabado"], ["materia_prima", "Matéria-prima"],
  ["insumo", "Insumo"], ["embalagem", "Embalagem"], ["servico", "Serviço"],
];
const ITEM_VAZIO = { codigo: "", descricao: "", tipo: "acabado", unidade: "UN", ncm: "", custo_padrao: 0, preco_venda: 0, estoque_minimo: 0,
  estoque_seguranca: 0, lead_time_dias: 0, lote_minimo: 0, lote_multiplo: 0, politica: "mrp", controla_lote: false, ativo: true };
const PESSOA_VAZIA = { razao_social: "", nome_fantasia: "", documento: "", email: "", telefone: "", cidade: "", uf: "", eh_cliente: true, eh_fornecedor: false,
  condicao_pagamento_dias: 30, prazo_entrega_dias: 7, ativo: true };
const CENTRO_VAZIO = { codigo: "", nome: "", tipo: "maquina", id_ihm: "", capacidade_horas_dia: 8, eficiencia_pct: 85, custo_hora: 0, ativo: true,
  unidade_saida: "UN", fator_contador: 1 };

const num = (v) => (v === "" || v === null || v === undefined ? 0 : Number(v));

function FormItem({ inicial, onSalvo, onClose }) {
  const [f, setF] = useState(inicial);
  const { rodar, ocupado } = useAcao();
  const { data: unidades } = useApi("/api/cadastros/unidades");
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  async function salvar() {
    const corpo = { ...f, ncm: f.ncm || null, custo_padrao: num(f.custo_padrao), preco_venda: num(f.preco_venda), estoque_minimo: num(f.estoque_minimo),
      estoque_seguranca: num(f.estoque_seguranca), lead_time_dias: parseInt(f.lead_time_dias || 0, 10), lote_minimo: num(f.lote_minimo), lote_multiplo: num(f.lote_multiplo) };
    const ok = await rodar(() => (f.id ? api(`/api/cadastros/itens/${f.id}`, { method: "PUT", body: corpo }) : api("/api/cadastros/itens", { method: "POST", body: corpo })), "Item salvo");
    if (ok) { onSalvo(); onClose(); }
  }
  return (
    <Modal titulo={f.id ? `Item ${f.codigo}` : "Novo item"} onClose={onClose}
      rodape={<><button className="btn" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.codigo || !f.descricao} onClick={salvar}>Salvar</button></>}>
      <div className="form-grid">
        <Field rotulo="Código"><input value={f.codigo} onChange={set("codigo")} autoFocus /></Field>
        <Field rotulo="Descrição"><input value={f.descricao} onChange={set("descricao")} /></Field>
        <Field rotulo="Tipo"><select value={f.tipo} onChange={set("tipo")}>{TIPOS_ITEM.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        <Field rotulo="Unidade"><select value={f.unidade} onChange={set("unidade")}>{(unidades || [{ codigo: "UN" }]).map((u) => <option key={u.codigo} value={u.codigo}>{u.codigo}{u.descricao ? ` — ${u.descricao}` : ""}</option>)}</select></Field>
        <Field rotulo="NCM"><input value={f.ncm || ""} onChange={set("ncm")} /></Field>
        <Field rotulo="Custo padrão (R$)"><input type="number" step="0.0001" min="0" value={f.custo_padrao} onChange={set("custo_padrao")} /></Field>
        <Field rotulo="Preço de venda (R$)"><input type="number" step="0.0001" min="0" value={f.preco_venda} onChange={set("preco_venda")} /></Field>
        <Field rotulo="Lead time (dias)"><input type="number" min="0" value={f.lead_time_dias} onChange={set("lead_time_dias")} /></Field>
        <Field rotulo="Estoque mínimo"><input type="number" step="0.01" min="0" value={f.estoque_minimo} onChange={set("estoque_minimo")} /></Field>
        <Field rotulo="Estoque de segurança"><input type="number" step="0.01" min="0" value={f.estoque_seguranca} onChange={set("estoque_seguranca")} /></Field>
        <Field rotulo="Lote mínimo"><input type="number" step="0.01" min="0" value={f.lote_minimo} onChange={set("lote_minimo")} /></Field>
        <Field rotulo="Lote múltiplo"><input type="number" step="0.01" min="0" value={f.lote_multiplo} onChange={set("lote_multiplo")} /></Field>
        <Field rotulo="Política de reposição">
          <select value={f.politica} onChange={set("politica")}>
            <option value="mrp">MRP (planejado)</option><option value="min_max">Mín/Máx</option><option value="sob_encomenda">Sob encomenda (lote a lote)</option>
          </select>
        </Field>
      </div>
      <div className="row" style={{ marginTop: 12 }}>
        <label className="check"><input type="checkbox" checked={f.controla_lote} onChange={set("controla_lote")} /> Controla lote (rastreabilidade / FEFO)</label>
        <label className="check"><input type="checkbox" checked={f.ativo} onChange={set("ativo")} /> Ativo</label>
      </div>
    </Modal>
  );
}

function AbaItens({ pode }) {
  const [q, setQ] = useState("");
  const [tipo, setTipo] = useState("");
  const dq = useDebounced(q);
  const { data, loading, error, reload } = useApi("/api/cadastros/itens", { q: dq, tipo, limit: 200 });
  const [editando, setEditando] = useState(null);
  const [detalhe, setDetalhe] = useState(null);
  return (
    <>
      <div className="searchbar">
        <input placeholder="Buscar por código ou descrição…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={tipo} onChange={(e) => setTipo(e.target.value)}><option value="">Todos os tipos</option>{TIPOS_ITEM.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        <span className="spacer" />
        {pode && <button className="btn btn-primary" onClick={() => setEditando(ITEM_VAZIO)}>+ Novo item</button>}
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Código</th><th>Descrição</th><th>Tipo</th><th>Un</th><th className="r">Custo</th><th className="r">Preço</th><th className="r">Lead time</th><th>Política</th><th /></tr></thead>
              <tbody>{data.map((i) => (
                <tr key={i.id} className="click" onClick={() => setDetalhe(i)}>
                  <td className="mono">{i.codigo}</td><td>{i.descricao}</td><td><Badge>{i.tipo.replace("_", " ")}</Badge></td><td>{i.unidade}</td>
                  <td className="r">{fmt.moeda(i.custo_padrao)}</td><td className="r">{fmt.moeda(i.preco_venda)}</td><td className="r">{i.lead_time_dias} d</td>
                  <td>{i.politica.replace("_", " ")}</td>
                  <td className="right">{pode && <button className="btn btn-sm" onClick={(e) => { e.stopPropagation(); setEditando(i); }}>Editar</button>}</td>
                </tr>))}</tbody>
            </table></div>
          ) : <Vazio>Nenhum item encontrado.</Vazio>}
        </Carregando>
      </Card>
      {editando && <FormItem inicial={editando} onSalvo={reload} onClose={() => setEditando(null)} />}
      {detalhe && <ItemDetalhe item={detalhe} pode={pode} onClose={() => setDetalhe(null)} />}
    </>
  );
}

function AbaPessoas({ pode }) {
  const [papel, setPapel] = useState("");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const { data, loading, error, reload } = useApi("/api/cadastros/pessoas", { q: dq, papel, limit: 200 });
  const [f, setF] = useState(null);
  const { rodar, ocupado } = useAcao();
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  async function salvar() {
    const corpo = { ...f, condicao_pagamento_dias: parseInt(f.condicao_pagamento_dias || 0, 10), prazo_entrega_dias: parseInt(f.prazo_entrega_dias || 0, 10),
      documento: f.documento || null, uf: f.uf || null };
    const ok = await rodar(() => (f.id ? api(`/api/cadastros/pessoas/${f.id}`, { method: "PUT", body: corpo }) : api("/api/cadastros/pessoas", { method: "POST", body: corpo })), "Cadastro salvo");
    if (ok) { setF(null); reload(); }
  }
  return (
    <>
      <div className="searchbar">
        <input placeholder="Buscar por nome ou documento…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={papel} onChange={(e) => setPapel(e.target.value)}><option value="">Clientes e fornecedores</option><option value="cliente">Só clientes</option><option value="fornecedor">Só fornecedores</option></select>
        <span className="spacer" />
        {pode && <button className="btn btn-primary" onClick={() => setF(PESSOA_VAZIA)}>+ Nova pessoa</button>}
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Razão social</th><th>Documento</th><th>Papel</th><th>Cidade/UF</th><th className="r">Prazo pgto</th><th className="r">Prazo entrega</th><th /></tr></thead>
              <tbody>{data.map((p) => (
                <tr key={p.id}>
                  <td>{p.razao_social}{p.nome_fantasia && <div className="muted">{p.nome_fantasia}</div>}</td><td className="mono">{p.documento || "—"}</td>
                  <td>{p.eh_cliente && <Badge tom="info">cliente</Badge>} {p.eh_fornecedor && <Badge tom="warn">fornecedor</Badge>}</td>
                  <td>{[p.cidade, p.uf].filter(Boolean).join("/") || "—"}</td><td className="r">{p.condicao_pagamento_dias} d</td><td className="r">{p.prazo_entrega_dias} d</td>
                  <td className="right">{pode && <button className="btn btn-sm" onClick={() => setF(p)}>Editar</button>}</td>
                </tr>))}</tbody>
            </table></div>
          ) : <Vazio>Nenhuma pessoa cadastrada.</Vazio>}
        </Carregando>
      </Card>
      {f && (
        <Modal titulo={f.id ? "Editar pessoa" : "Nova pessoa"} onClose={() => setF(null)}
          rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.razao_social || !(f.eh_cliente || f.eh_fornecedor)} onClick={salvar}>Salvar</button></>}>
          <div className="form-grid">
            <Field rotulo="Razão social"><input value={f.razao_social} onChange={set("razao_social")} autoFocus /></Field>
            <Field rotulo="Nome fantasia"><input value={f.nome_fantasia || ""} onChange={set("nome_fantasia")} /></Field>
            <Field rotulo="CNPJ/CPF"><input value={f.documento || ""} onChange={set("documento")} /></Field>
            <Field rotulo="E-mail"><input value={f.email || ""} onChange={set("email")} /></Field>
            <Field rotulo="Telefone"><input value={f.telefone || ""} onChange={set("telefone")} /></Field>
            <Field rotulo="Cidade"><input value={f.cidade || ""} onChange={set("cidade")} /></Field>
            <Field rotulo="UF"><input maxLength={2} value={f.uf || ""} onChange={set("uf")} /></Field>
            <Field rotulo="Prazo de pagamento (dias)"><input type="number" min="0" value={f.condicao_pagamento_dias} onChange={set("condicao_pagamento_dias")} /></Field>
            <Field rotulo="Prazo de entrega (dias)"><input type="number" min="0" value={f.prazo_entrega_dias} onChange={set("prazo_entrega_dias")} /></Field>
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <label className="check"><input type="checkbox" checked={f.eh_cliente} onChange={set("eh_cliente")} /> Cliente</label>
            <label className="check"><input type="checkbox" checked={f.eh_fornecedor} onChange={set("eh_fornecedor")} /> Fornecedor</label>
            <label className="check"><input type="checkbox" checked={f.ativo} onChange={set("ativo")} /> Ativo</label>
          </div>
        </Modal>
      )}
    </>
  );
}

function AbaCentros({ pode }) {
  const { data, loading, error, reload } = useApi("/api/cadastros/centros", { ativo: "" });
  const { data: maquinas } = useApi("/api/lines");
  const { data: unidades } = useApi("/api/cadastros/unidades");
  const [f, setF] = useState(null);
  const { rodar, ocupado } = useAcao();
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  async function salvar() {
    const corpo = { ...f, id_ihm: f.id_ihm === "" || f.id_ihm === null ? null : parseInt(f.id_ihm, 10), capacidade_horas_dia: num(f.capacidade_horas_dia),
      eficiencia_pct: num(f.eficiencia_pct), custo_hora: num(f.custo_hora), unidade_saida: f.unidade_saida || "UN", fator_contador: num(f.fator_contador) || 1 };
    const ok = await rodar(() => (f.id ? api(`/api/cadastros/centros/${f.id}`, { method: "PUT", body: corpo }) : api("/api/cadastros/centros", { method: "POST", body: corpo })), "Centro salvo");
    if (ok) { setF(null); reload(); }
  }
  return (
    <>
      <div className="note">Um centro de trabalho é onde a capacidade é planejada. Ligue-o ao <b>ID da máquina (IHM)</b> para que a produção medida pelo Coletor vire apontamento automático da OP.</div>
      <div className="searchbar"><span className="spacer" />{pode && <button className="btn btn-primary" onClick={() => setF(CENTRO_VAZIO)}>+ Novo centro</button>}</div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Código</th><th>Nome</th><th>Tipo</th><th>Máquina (IHM)</th><th>Resultado da máquina</th><th className="r">Horas/dia</th><th className="r">Eficiência</th><th className="r">R$/hora</th><th /></tr></thead>
              <tbody>{data.map((c) => (
                <tr key={c.id}><td className="mono">{c.codigo}</td><td>{c.nome}</td><td>{c.tipo}</td><td>{c.id_ihm ?? "—"}</td>
                  <td>{c.unidade_saida}{Number(c.fator_contador) !== 1 && <span className="muted"> · 1 pulso = {fmt.num(c.fator_contador, 4)} {c.unidade_saida}</span>}</td>
                  <td className="r">{fmt.num(c.capacidade_horas_dia)}</td><td className="r">{fmt.pct(c.eficiencia_pct)}</td><td className="r">{fmt.moeda(c.custo_hora)}</td>
                  <td className="right">{pode && <button className="btn btn-sm" onClick={() => setF(c)}>Editar</button>}</td></tr>))}</tbody>
            </table></div>
          ) : <Vazio>Nenhum centro de trabalho. Crie ao menos um para poder montar roteiros.</Vazio>}
        </Carregando>
      </Card>
      {f && (
        <Modal titulo={f.id ? "Editar centro" : "Novo centro de trabalho"} onClose={() => setF(null)}
          rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.codigo || !f.nome} onClick={salvar}>Salvar</button></>}>
          <div className="form-grid">
            <Field rotulo="Código"><input value={f.codigo} onChange={set("codigo")} autoFocus /></Field>
            <Field rotulo="Nome"><input value={f.nome} onChange={set("nome")} /></Field>
            <Field rotulo="Tipo"><select value={f.tipo} onChange={set("tipo")}><option value="maquina">Máquina</option><option value="estacao">Estação</option><option value="equipe">Equipe</option></select></Field>
            <Field rotulo="ID da máquina no MES (IHM)"><input type="number" min="1" value={f.id_ihm ?? ""} onChange={set("id_ihm")} placeholder={maquinas ? "opcional" : ""} /></Field>
            <Field rotulo="Capacidade (horas/dia)"><input type="number" step="0.5" min="0.5" max="24" value={f.capacidade_horas_dia} onChange={set("capacidade_horas_dia")} /></Field>
            <Field rotulo="Eficiência de planejamento (%)"><input type="number" min="1" max="100" value={f.eficiencia_pct} onChange={set("eficiencia_pct")} /></Field>
            <Field rotulo="Custo por hora (R$)"><input type="number" step="0.01" min="0" value={f.custo_hora} onChange={set("custo_hora")} /></Field>
            <Field rotulo="Resultado da máquina em…">
              <select value={f.unidade_saida || "UN"} onChange={set("unidade_saida")}>{(unidades || [{ codigo: "UN", descricao: "Unidade" }]).map((u) => <option key={u.codigo} value={u.codigo}>{u.codigo} — {u.descricao}</option>)}</select>
            </Field>
            <Field rotulo={`Valor de 1 pulso do contador (em ${f.unidade_saida || "UN"})`}><input type="number" step="any" min="0" value={f.fator_contador} onChange={set("fator_contador")} /></Field>
          </div>
          <div className="note" style={{ marginTop: 12 }}>
            <b>Como a máquina mede o que produz.</b> Peça: unidade <b>UN</b>, pulso <b>1</b>. Metragem com encoder de 1 mm: unidade <b>M</b>, pulso <b>0,001</b>.
            Balança em gramas: unidade <b>KG</b>, pulso <b>0,001</b>. Se o item é estocado/vendido em outra unidade (ex.: barra de 6 m, m² de painel),
            informe o rendimento na <b>operação do roteiro</b> do item.
          </div>
          <label className="check" style={{ marginTop: 12 }}><input type="checkbox" checked={f.ativo} onChange={set("ativo")} /> Ativo</label>
        </Modal>
      )}
    </>
  );
}

export default function Cadastros() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("cadastros:gerenciar");
  const [aba, setAba] = useState("itens");
  return (
    <Page titulo="Cadastros" sub="Itens, estruturas (BOM), roteiros, clientes, fornecedores e centros de trabalho — a base de todo o planejamento.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "itens", rotulo: "Itens" }, { id: "pessoas", rotulo: "Clientes e fornecedores" }, { id: "centros", rotulo: "Centros de trabalho" }]} />
      {aba === "itens" && <AbaItens pode={pode} />}
      {aba === "pessoas" && <AbaPessoas pode={pode} />}
      {aba === "centros" && <AbaCentros pode={pode} />}
    </Page>
  );
}
