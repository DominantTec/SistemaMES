import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Modal, StatusBadge, useAcao, Vazio } from "../ui";

function NovaOrdem({ itens, onClose, onFeito }) {
  const [f, setF] = useState({ item_id: "", quantidade: "", necessario_em: "", prioridade: 0 });
  const { rodar, ocupado } = useAcao();
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  async function salvar() {
    const corpo = { item_id: Number(f.item_id), quantidade: Number(f.quantidade), necessario_em: f.necessario_em || null, prioridade: Number(f.prioridade || 0) };
    if (await rodar(() => api("/api/pcp/ordens", { method: "POST", body: corpo }), (o) => `OP ${o.numero} criada (planejada)`)) { onFeito(); onClose(); }
  }
  const produziveis = (itens || []).filter((i) => !["materia_prima", "servico"].includes(i.tipo));
  return (
    <Modal titulo="Nova ordem de produção" onClose={onClose}
      rodape={<><button className="btn" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || !f.item_id || !(Number(f.quantidade) > 0)} onClick={salvar}>Criar</button></>}>
      <div className="form-grid">
        <Field rotulo="Item a produzir"><select value={f.item_id} onChange={set("item_id")}><option value="">— escolha —</option>{produziveis.map((i) => <option key={i.id} value={i.id}>{i.codigo} — {i.descricao}</option>)}</select></Field>
        <Field rotulo="Quantidade"><input type="number" min="0" step="any" value={f.quantidade} onChange={set("quantidade")} /></Field>
        <Field rotulo="Necessário em"><input type="date" value={f.necessario_em} onChange={set("necessario_em")} /></Field>
        <Field rotulo="Prioridade (0–10)"><input type="number" min="0" max="10" value={f.prioridade} onChange={set("prioridade")} /></Field>
      </div>
      <div className="note" style={{ marginTop: 12 }}>A OP congela a BOM e o roteiro <b>vigentes</b> do item. Sem roteiro publicado não é possível abrir OP.</div>
    </Modal>
  );
}

function DetalheOrdem({ ordem: o0, itens, centros, pode, onClose, onFeito }) {
  const { data: o, reload } = useApi(`/api/pcp/ordens/${o0.id}`);
  const ordem = o || o0;
  const { rodar, ocupado } = useAcao();
  const [faltas, setFaltas] = useState(null);
  const [ap, setAp] = useState({});
  const item = (itens || []).find((i) => i.id === ordem.item_id);
  const cn = (id) => (centros || []).find((c) => c.id === id)?.nome || `#${id}`;
  const uMaq = (id) => (centros || []).find((c) => c.id === id)?.unidade_saida || "UN";
  const uItem = item?.unidade || "UN";
  const temProducao = ordem.operacoes.some((op) => Number(op.quantidade_boa) > 0 || Number(op.quantidade_refugo) > 0);
  const depois = () => { reload(); onFeito(); };
  const chamar = (rota, msg) => async () => rodar(() => api(`/api/pcp/ordens/${ordem.id}/${rota}`, { method: "POST" }), msg).then((ok) => ok && depois());
  async function liberar() {
    let r;
    const ok = await rodar(async () => { r = await api(`/api/pcp/ordens/${ordem.id}/liberar`, { method: "POST" }); }, "OP liberada para o chão de fábrica");
    if (ok) { setFaltas(r.faltas_de_material); depois(); }
  }
  async function apontar(seq) {
    const v = ap[seq] || {};
    const ok = await rodar(() => api(`/api/pcp/ordens/${ordem.id}/apontar`, { method: "POST", body: { sequencia: seq, quantidade_boa: Number(v.boa || 0), quantidade_refugo: Number(v.refugo || 0), unidade: v.em || "maquina" } }), "Produção apontada");
    if (ok) { setAp({ ...ap, [seq]: {} }); depois(); }
  }
  const aberta = ["liberada", "em_execucao"].includes(ordem.status);
  const pct = ordem.quantidade ? Math.min(100, (ordem.quantidade_produzida / ordem.quantidade) * 100) : 0;
  return (
    <Modal titulo={`${ordem.numero} — ${item ? `${item.codigo} ${item.descricao}` : "item #" + ordem.item_id}`} onClose={onClose} largo
      rodape={<>
        <button className="btn" onClick={onClose}>Fechar</button>
        {pode && ordem.status === "planejada" && <button className="btn" disabled={ocupado} onClick={chamar("firmar", "OP firmada")}>Firmar</button>}
        {pode && ["planejada", "firme"].includes(ordem.status) && <button className="btn btn-primary" disabled={ocupado} onClick={liberar}>Liberar para produção</button>}
        {pode && aberta && temProducao && <button className="btn" disabled={ocupado} onClick={chamar("encerrar", "OP encerrada")}>Encerrar (parcial)</button>}
        {pode && !["encerrada", "cancelada"].includes(ordem.status) && !temProducao && <button className="btn btn-danger" disabled={ocupado} onClick={chamar("cancelar", "OP cancelada")}>Cancelar</button>}
      </>}>
      <div className="row" style={{ marginBottom: 10 }}>
        <StatusBadge status={ordem.status} /><Badge>{ordem.origem}</Badge><span className="muted">Prioridade {ordem.prioridade} · Necessário em {fmt.data(ordem.necessario_em)} · Plano {fmt.dataHora(ordem.inicio_planejado)} → {fmt.dataHora(ordem.fim_planejado)}</span>
        {ordem.id_ordem_legado && <Badge tom="info">espelhada no chão de fábrica #{ordem.id_ordem_legado}</Badge>}
      </div>
      {faltas?.length > 0 && <div className="warnbox"><b>Faltas de material na liberação:</b> {faltas.map((f) => `${f.codigo} (faltam ${fmt.num(f.falta)})`).join(", ")}. Gere compras pelo MRP.</div>}
      <div className="kpis">
        <Kpi2 r={`Planejado (${uItem})`} v={fmt.num(ordem.quantidade)} /><Kpi2 r="Produzido" v={fmt.num(ordem.quantidade_produzida)} s={`${fmt.num(pct, 0)}%`} /><Kpi2 r="Refugo" v={fmt.num(ordem.quantidade_refugo)} />
      </div>
      <Card titulo="Operações">
        <table className="tbl"><thead><tr><th>Seq.</th><th>Centro</th><th>Status</th><th className="r">Boas ({uItem})</th><th className="r">Refugo</th><th>Na máquina</th><th>Janela planejada</th>{aberta && pode && <th>Apontar</th>}</tr></thead>
          <tbody>{ordem.operacoes.map((op) => (
            <tr key={op.id}><td>{op.sequencia}</td><td>{cn(op.centro_trabalho_id)}</td><td><StatusBadge status={op.status} /></td><td className="r">{fmt.num(op.quantidade_boa)}</td><td className="r">{fmt.num(op.quantidade_refugo)}</td>
              <td className="muted">{Number(op.fator_item) !== 1 || uMaq(op.centro_trabalho_id) !== uItem ? `${fmt.num(op.medida_boa, 3)} ${uMaq(op.centro_trabalho_id)}` : "—"}</td>
              <td className="muted">{fmt.dataHora(op.inicio_planejado)} → {fmt.dataHora(op.fim_planejado)}</td>
              {aberta && pode && <td>{op.status !== "concluida" && <span className="row" style={{ flexWrap: "nowrap" }}>
                <input type="number" min="0" step="any" placeholder={`boas (${(ap[op.sequencia]?.em || "maquina") === "item" ? uItem : uMaq(op.centro_trabalho_id)})`} style={{ width: 90 }} value={ap[op.sequencia]?.boa ?? ""} onChange={(e) => setAp({ ...ap, [op.sequencia]: { ...ap[op.sequencia], boa: e.target.value } })} />
                <input type="number" min="0" step="any" placeholder="refugo" style={{ width: 80 }} value={ap[op.sequencia]?.refugo ?? ""} onChange={(e) => setAp({ ...ap, [op.sequencia]: { ...ap[op.sequencia], refugo: e.target.value } })} />
                {(Number(op.fator_item) !== 1 || uMaq(op.centro_trabalho_id) !== uItem) && <select value={ap[op.sequencia]?.em || "maquina"} onChange={(e) => setAp({ ...ap, [op.sequencia]: { ...ap[op.sequencia], em: e.target.value } })} title="Em que unidade você está lançando"><option value="maquina">{uMaq(op.centro_trabalho_id)} (máquina)</option><option value="item">{uItem} (item)</option></select>}
                <button className="btn btn-sm btn-primary" disabled={ocupado || !(Number(ap[op.sequencia]?.boa) > 0 || Number(ap[op.sequencia]?.refugo) > 0)} onClick={() => apontar(op.sequencia)}>OK</button></span>}</td>}</tr>))}</tbody></table>
      </Card>
    </Modal>
  );
}
function Kpi2({ r, v, s }) { return <div className="kpi"><div className="kpi-l">{r}</div><div className="kpi-v">{v}</div>{s && <div className="kpi-s">{s}</div>}</div>; }

export default function Ordens({ pode }) {
  const [status, setStatus] = useState("");
  const { data, loading, error, reload } = useApi("/api/pcp/ordens", { status, limit: 300 });
  const { data: itens } = useApi("/api/cadastros/itens", { limit: 500 });
  const { data: centros } = useApi("/api/cadastros/centros");
  const [novo, setNovo] = useState(false);
  const [det, setDet] = useState(null);
  const nome = (id) => { const i = (itens || []).find((x) => x.id === id); return i ? `${i.codigo} — ${i.descricao}` : `#${id}`; };
  const atrasada = (o) => o.necessario_em && !["encerrada", "cancelada"].includes(o.status) && ((o.fim_planejado && o.fim_planejado.slice(0, 10) > o.necessario_em) || o.necessario_em < new Date().toISOString().slice(0, 10));
  return (
    <>
      <div className="searchbar">
        <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Todos os status</option>{["planejada", "firme", "liberada", "em_execucao", "encerrada", "cancelada"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select>
        <span className="spacer" />
        {pode && <button className="btn btn-primary" onClick={() => setNovo(true)}>+ Nova OP</button>}
      </div>
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>OP</th><th>Item</th><th>Status</th><th className="r">Qtd</th><th className="r">Produzido</th><th>Necessário em</th><th>Fim planejado</th><th className="r">Prio.</th></tr></thead>
              <tbody>{data.map((o) => (
                <tr key={o.id} className="click" onClick={() => setDet(o)}>
                  <td className="mono">{o.numero}</td><td>{nome(o.item_id)}</td><td><StatusBadge status={o.status} /></td><td className="r">{fmt.num(o.quantidade)}</td>
                  <td className="r">{fmt.num(o.quantidade_produzida)}</td><td>{fmt.data(o.necessario_em)} {atrasada(o) && <Badge tom="bad">atraso</Badge>}</td><td>{fmt.dataHora(o.fim_planejado)}</td><td className="r">{o.prioridade}</td></tr>))}</tbody>
            </table></div>
          ) : <Vazio>Nenhuma ordem de produção. Crie uma manualmente ou converta sugestões do MRP.</Vazio>}
        </Carregando>
      </Card>
      {novo && <NovaOrdem itens={itens} onClose={() => setNovo(false)} onFeito={reload} />}
      {det && <DetalheOrdem ordem={det} itens={itens} centros={centros} pode={pode} onClose={() => setDet(null)} onFeito={reload} />}
    </>
  );
}
