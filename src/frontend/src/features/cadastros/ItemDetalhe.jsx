import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Modal, StatusBadge, Tabs, useAcao, Vazio } from "../ui";

function EditorBom({ item, itens, onFeito }) {
  const [base, setBase] = useState(1);
  const [linhas, setLinhas] = useState([{ componente_id: "", quantidade: 1, perda_pct: 0 }]);
  const { rodar, ocupado } = useAcao();
  const upd = (i, k, v) => setLinhas(linhas.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const valido = linhas.length > 0 && linhas.every((l) => l.componente_id && Number(l.quantidade) > 0);
  async function salvar() {
    const corpo = { quantidade_base: Number(base), linhas: linhas.map((l) => ({ componente_id: Number(l.componente_id), quantidade: Number(l.quantidade), perda_pct: Number(l.perda_pct || 0) })) };
    if (await rodar(() => api(`/api/cadastros/itens/${item.id}/bom`, { method: "POST", body: corpo }), "Nova revisão de BOM criada (rascunho)")) onFeito();
  }
  return (
    <div className="card" style={{ background: "#fafbfc" }}>
      <div className="card-title"><span>Nova revisão da estrutura</span></div>
      <div className="row" style={{ marginBottom: 8 }}>
        <Field rotulo={`Esta estrutura produz (${item.unidade})`}><input type="number" min="0.0001" step="any" value={base} onChange={(e) => setBase(e.target.value)} style={{ width: 120 }} /></Field>
      </div>
      <div className="lines">
        {linhas.map((l, i) => (
          <div key={i} className="line-item" style={{ gridTemplateColumns: "1fr 110px 110px auto" }}>
            <Field rotulo={i === 0 ? "Componente" : ""}>
              <select value={l.componente_id} onChange={(e) => upd(i, "componente_id", e.target.value)}>
                <option value="">— escolha —</option>
                {itens.filter((x) => x.id !== item.id).map((x) => <option key={x.id} value={x.id}>{x.codigo} — {x.descricao}</option>)}
              </select>
            </Field>
            <Field rotulo={i === 0 ? "Quantidade" : ""}><input type="number" min="0" step="any" value={l.quantidade} onChange={(e) => upd(i, "quantidade", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Perda %" : ""}><input type="number" min="0" max="99" step="any" value={l.perda_pct} onChange={(e) => upd(i, "perda_pct", e.target.value)} /></Field>
            <button className="btn btn-sm btn-danger" onClick={() => setLinhas(linhas.filter((_, j) => j !== i))} disabled={linhas.length === 1}>✕</button>
          </div>
        ))}
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="btn btn-sm" onClick={() => setLinhas([...linhas, { componente_id: "", quantidade: 1, perda_pct: 0 }])}>+ Componente</button>
        <span className="spacer" />
        <button className="btn btn-primary" disabled={!valido || ocupado} onClick={salvar}>Criar revisão</button>
      </div>
    </div>
  );
}

function AbaEstrutura({ item, pode, itens }) {
  const { data, loading, error, reload } = useApi(`/api/cadastros/itens/${item.id}/bom`);
  const { rodar, ocupado } = useAcao();
  const nomes = Object.fromEntries((itens || []).map((i) => [i.id, i]));
  const semBom = ["materia_prima", "servico"].includes(item.tipo);
  if (semBom) return <Vazio>Itens do tipo “{item.tipo.replace("_", " ")}” são comprados: não têm estrutura.</Vazio>;
  return (
    <Carregando loading={loading && !data} error={error}>
      {data?.length ? data.map((b) => (
        <Card key={b.id} titulo={`Revisão ${b.revisao}`} acoes={<span className="row"><StatusBadge status={b.status} />{pode && b.status === "rascunho" && (
          <button className="btn btn-sm btn-primary" disabled={ocupado} onClick={async () => { if (await rodar(() => api(`/api/cadastros/bom/${b.id}/publicar`, { method: "POST" }), "Revisão publicada (vigente)")) reload(); }}>Publicar</button>)}</span>}>
          <div className="muted" style={{ marginBottom: 6 }}>Produz {fmt.num(b.quantidade_base, 4)} {item.unidade}</div>
          <table className="tbl"><thead><tr><th>Componente</th><th className="r">Quantidade</th><th className="r">Perda</th></tr></thead>
            <tbody>{b.linhas.map((l) => <tr key={l.id}><td>{nomes[l.componente_id] ? `${nomes[l.componente_id].codigo} — ${nomes[l.componente_id].descricao}` : `#${l.componente_id}`}</td><td className="r">{fmt.num(l.quantidade, 4)}</td><td className="r">{fmt.pct(l.perda_pct)}</td></tr>)}</tbody>
          </table>
        </Card>
      )) : <Vazio>Sem estrutura cadastrada.</Vazio>}
      {pode && <EditorBom item={item} itens={itens || []} onFeito={reload} />}
    </Carregando>
  );
}

function EditorRoteiro({ item, centros, onFeito }) {
  const [ops, setOps] = useState([{ sequencia: 10, centro_trabalho_id: "", descricao: "", setup_min: 0, ciclo_seg: 0, fator_item: 1 }]);
  const { rodar, ocupado } = useAcao();
  const uSaida = (id) => (centros || []).find((c) => c.id === Number(id))?.unidade_saida;
  const upd = (i, k, v) => setOps(ops.map((o, j) => (j === i ? { ...o, [k]: v } : o)));
  const valido = ops.every((o) => o.centro_trabalho_id && o.sequencia > 0);
  async function salvar() {
    const corpo = { operacoes: ops.map((o) => ({ sequencia: Number(o.sequencia), centro_trabalho_id: Number(o.centro_trabalho_id), descricao: o.descricao, setup_min: Number(o.setup_min || 0), ciclo_seg: Number(o.ciclo_seg || 0), fator_item: Number(o.fator_item) > 0 ? Number(o.fator_item) : 1 })) };
    if (await rodar(() => api(`/api/cadastros/itens/${item.id}/roteiro`, { method: "POST", body: corpo }), "Nova revisão do roteiro criada (rascunho)")) onFeito();
  }
  return (
    <div className="card" style={{ background: "#fafbfc" }}>
      <div className="card-title"><span>Nova revisão do roteiro</span></div>
      {!centros?.length && <div className="warnbox">Cadastre ao menos um centro de trabalho (aba “Centros de trabalho”).</div>}
      <div className="lines">
        {ops.map((o, i) => (
          <div key={i} className="line-item" style={{ gridTemplateColumns: "80px 1fr 1fr 110px 130px 190px auto" }}>
            <Field rotulo={i === 0 ? "Seq." : ""}><input type="number" min="1" value={o.sequencia} onChange={(e) => upd(i, "sequencia", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Centro de trabalho" : ""}>
              <select value={o.centro_trabalho_id} onChange={(e) => upd(i, "centro_trabalho_id", e.target.value)}><option value="">— escolha —</option>{(centros || []).map((c) => <option key={c.id} value={c.id}>{c.codigo} — {c.nome}</option>)}</select>
            </Field>
            <Field rotulo={i === 0 ? "Descrição" : ""}><input value={o.descricao} onChange={(e) => upd(i, "descricao", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Setup (min)" : ""}><input type="number" min="0" step="any" value={o.setup_min} onChange={(e) => upd(i, "setup_min", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? "Ciclo (s/un)" : ""}><input type="number" min="0" step="any" value={o.ciclo_seg} onChange={(e) => upd(i, "ciclo_seg", e.target.value)} /></Field>
            <Field rotulo={i === 0 ? `Rende (${item.unidade}) por 1 ${uSaida(o.centro_trabalho_id) || "un. da máquina"}` : ""}>
              <input type="number" min="0" step="any" value={o.fator_item} onChange={(e) => upd(i, "fator_item", e.target.value)} title="Quantas unidades do ITEM saem de 1 unidade de saída da máquina (ex.: 1 m de bobina de 1,25 m = 1,25 m²; 1 m de perfil = 1/6 de barra de 6 m)" />
            </Field>
            <button className="btn btn-sm btn-danger" onClick={() => setOps(ops.filter((_, j) => j !== i))} disabled={ops.length === 1}>✕</button>
          </div>
        ))}
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="btn btn-sm" onClick={() => setOps([...ops, { sequencia: (Math.max(...ops.map((o) => Number(o.sequencia) || 0)) || 0) + 10, centro_trabalho_id: "", descricao: "", setup_min: 0, ciclo_seg: 0, fator_item: 1 }])}>+ Operação</button>
        <span className="spacer" />
        <button className="btn btn-primary" disabled={!valido || ocupado} onClick={salvar}>Criar revisão</button>
      </div>
    </div>
  );
}

function AbaRoteiro({ item, pode }) {
  const { data, loading, error, reload } = useApi(`/api/cadastros/itens/${item.id}/roteiro`);
  const { data: centros } = useApi("/api/cadastros/centros");
  const { rodar, ocupado } = useAcao();
  const nomes = Object.fromEntries((centros || []).map((c) => [c.id, c]));
  if (["materia_prima", "servico"].includes(item.tipo)) return <Vazio>Itens comprados não têm roteiro de produção.</Vazio>;
  return (
    <Carregando loading={loading && !data} error={error}>
      {data?.length ? data.map((r) => (
        <Card key={r.id} titulo={`Revisão ${r.revisao}`} acoes={<span className="row"><StatusBadge status={r.status} />{pode && r.status === "rascunho" && (
          <button className="btn btn-sm btn-primary" disabled={ocupado} onClick={async () => { if (await rodar(() => api(`/api/cadastros/roteiro/${r.id}/publicar`, { method: "POST" }), "Roteiro publicado (vigente)")) reload(); }}>Publicar</button>)}</span>}>
          <table className="tbl"><thead><tr><th>Seq.</th><th>Centro</th><th>Descrição</th><th className="r">Setup</th><th className="r">Ciclo</th><th className="r">Rendimento</th></tr></thead>
            <tbody>{r.operacoes.map((o) => <tr key={o.id}><td>{o.sequencia}</td><td>{nomes[o.centro_trabalho_id]?.nome || `#${o.centro_trabalho_id}`}</td><td>{o.descricao || "—"}</td><td className="r">{fmt.num(o.setup_min)} min</td><td className="r">{fmt.num(o.ciclo_seg, 3)} s/un</td><td className="r">{Number(o.fator_item) !== 1 ? `1 ${nomes[o.centro_trabalho_id]?.unidade_saida || "un"} = ${fmt.num(o.fator_item, 4)} ${item.unidade}` : "—"}</td></tr>)}</tbody>
          </table>
        </Card>
      )) : <Vazio>Sem roteiro cadastrado.</Vazio>}
      {pode && <EditorRoteiro item={item} centros={centros} onFeito={reload} />}
    </Carregando>
  );
}

function AbaExplosao({ item }) {
  const [qtd, setQtd] = useState(1);
  const { data, loading, error } = useApi(`/api/cadastros/itens/${item.id}/explosao`, { quantidade: qtd || 1 });
  const { data: custo } = useApi(`/api/cadastros/itens/${item.id}/custo`);
  return (
    <>
      <div className="row" style={{ marginBottom: 10 }}>
        <Field rotulo="Quantidade a produzir"><input type="number" min="0.0001" step="any" value={qtd} onChange={(e) => setQtd(e.target.value)} style={{ width: 140 }} /></Field>
        {custo && <Badge tom="info">Custo de material: {fmt.moeda(custo.custo_material_unitario)} / {item.unidade}</Badge>}
      </div>
      <Carregando loading={loading && !data} error={error}>
        {data?.itens?.length ? (
          <table className="tbl"><thead><tr><th>Nível</th><th>Item</th><th className="r">Quantidade</th></tr></thead>
            <tbody>{data.itens.map((l, i) => <tr key={i}><td style={{ paddingLeft: 10 + l.nivel * 16 }}>{"└ ".repeat(l.nivel > 1 ? 1 : 0)}{l.nivel}</td><td>{l.codigo} — {l.descricao}</td><td className="r">{fmt.num(l.quantidade, 3)} {l.unidade}</td></tr>)}</tbody>
          </table>
        ) : <Vazio>Este item não tem estrutura vigente para explodir.</Vazio>}
      </Carregando>
    </>
  );
}

export default function ItemDetalhe({ item, pode, onClose }) {
  const [aba, setAba] = useState("estrutura");
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  return (
    <Modal titulo={`${item.codigo} — ${item.descricao}`} onClose={onClose} largo rodape={<button className="btn" onClick={onClose}>Fechar</button>}>
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "estrutura", rotulo: "Estrutura (BOM)" }, { id: "roteiro", rotulo: "Roteiro" }, { id: "explosao", rotulo: "Explosão e custo" }]} />
      {aba === "estrutura" && <AbaEstrutura item={item} pode={pode} itens={itens} />}
      {aba === "roteiro" && <AbaRoteiro item={item} pode={pode} />}
      {aba === "explosao" && <AbaExplosao item={item} />}
    </Modal>
  );
}
