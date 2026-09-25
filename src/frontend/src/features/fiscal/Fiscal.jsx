import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Modal, Page, StatusBadge, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

export default function Fiscal() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("fiscal:gerenciar");
  const { data, loading, error, reload } = useApi("/api/fiscal/notas");
  const { data: pedidos } = useApi("/api/comercial/pedidos", { limit: 200 });
  const [ped, setPed] = useState("");
  const [canc, setCanc] = useState(null);
  const { rodar, ocupado } = useAcao();
  const faturaveis = (pedidos || []).filter((p) => p.itens.some((i) => i.quantidade_atendida > 0));
  const acao = (id, rota, msg) => rodar(() => api(`/api/fiscal/notas/${id}/${rota}`, { method: "POST" }), msg).then((ok) => ok && reload());
  return (
    <Page titulo="Notas Fiscais" sub="Preparação da nota a partir do que foi expedido e emissão por um provedor fiscal.">
      <div className="warnbox"><b>Ambiente de homologação (emissor SIMULADO):</b> as notas abaixo <b>não têm valor fiscal</b>. A emissão real exige provedor contratado (ex.: Focus NFe), certificado digital e configuração tributária — o PCP prepara os dados e guarda número, chave e protocolo, mas não calcula tributos nem fala com a SEFAZ.</div>
      {pode && <div className="form-row" style={{ marginBottom: 12 }}>
        <Field rotulo="Pedido expedido"><select value={ped} onChange={(e) => setPed(e.target.value)}><option value="">— escolha —</option>{faturaveis.map((p) => <option key={p.id} value={p.id}>{p.numero} — {fmt.moeda(p.total)}</option>)}</select></Field>
        <button className="btn btn-primary" disabled={!ped || ocupado} onClick={() => rodar(() => api(`/api/fiscal/pedidos/${ped}/preparar`, { method: "POST" }), "Rascunho da nota criado").then((ok) => ok && (setPed(""), reload()))}>Preparar nota</button>
      </div>}
      <Card><Carregando loading={loading && !data} error={error}>
        {data?.length ? <table className="tbl"><thead><tr><th>#</th><th>Pedido</th><th>Status</th><th>Número/Série</th><th className="r">Valor</th><th>Chave de acesso</th><th>Mensagem</th><th /></tr></thead>
          <tbody>{data.map((n) => <tr key={n.id}><td>{n.id}</td><td>#{n.pedido_venda_id}</td><td><StatusBadge status={n.status === "autorizada" ? "atendido" : n.status} /> {n.ambiente === "homologacao" && <Badge tom="warn">homolog.</Badge>}</td>
            <td>{n.numero ? `${n.numero}/${n.serie}` : "—"}</td><td className="r">{fmt.moeda(n.valor_total)}</td><td className="mono" style={{ fontSize: 11 }}>{n.chave_acesso || "—"}</td><td className="muted">{n.mensagem || ""}</td>
            <td className="right">{pode && <span className="row" style={{ justifyContent: "flex-end" }}>
              {["rascunho", "rejeitada"].includes(n.status) && <button className="btn btn-sm btn-primary" disabled={ocupado} onClick={() => acao(n.id, "emitir", "Nota processada")}>Emitir</button>}
              {n.status === "autorizada" && <button className="btn btn-sm btn-danger" onClick={() => setCanc({ id: n.id, justificativa: "" })}>Cancelar</button>}</span>}</td></tr>)}</tbody></table>
          : <Vazio>Nenhuma nota. Prepare uma a partir de um pedido com expedição.</Vazio>}</Carregando></Card>
      {canc && (
        <Modal titulo="Cancelar nota" onClose={() => setCanc(null)} rodape={<><button className="btn" onClick={() => setCanc(null)}>Voltar</button>
          <button className="btn btn-danger" disabled={ocupado || canc.justificativa.trim().length < 15} onClick={() => rodar(() => api(`/api/fiscal/notas/${canc.id}/cancelar`, { method: "POST", body: { justificativa: canc.justificativa } }), "Nota cancelada").then((ok) => { if (ok) { setCanc(null); reload(); } })}>Cancelar nota</button></>}>
          <Field rotulo="Justificativa (mín. 15 caracteres — exigência da SEFAZ)"><input value={canc.justificativa} onChange={(e) => setCanc({ ...canc, justificativa: e.target.value })} autoFocus /></Field>
        </Modal>)}
    </Page>
  );
}
