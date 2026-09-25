import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, Modal, Page, Tabs, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

const NIVEL = ["", "aprendiz", "autônomo", "avançado", "instrutor"];
const COR = ["#f1f5f9", "#fde68a", "#bbf7d0", "#86efac", "#4ade80"];

function Matriz({ pode }) {
  const { data, loading, error, reload } = useApi("/api/pessoas/matriz");
  const { data: certs } = useApi("/api/pessoas/certificacoes", { dias: 90 });
  const [f, setF] = useState(null);
  const [novo, setNovo] = useState(null);
  const { rodar, ocupado } = useAcao();
  async function atribuir() {
    if (await rodar(() => api("/api/pessoas/atribuir", { method: "POST", body: { colaborador_id: f.col, habilidade_id: f.hab, nivel: Number(f.nivel), validade: f.validade || null } }), "Habilidade registrada")) { setF(null); reload(); }
  }
  async function criar() {
    const url = novo.tipo === "col" ? "/api/pessoas/colaboradores" : "/api/pessoas/habilidades";
    const corpo = novo.tipo === "col" ? { nome: novo.nome, matricula: novo.matricula || null, cargo: novo.cargo || null } : { nome: novo.nome };
    if (await rodar(() => api(url, { method: "POST", body: corpo }), "Cadastrado")) { setNovo(null); reload(); }
  }
  return (
    <>
      <div className="searchbar"><span className="spacer" />{pode && <><button className="btn" onClick={() => setNovo({ tipo: "hab", nome: "" })}>+ Habilidade</button><button className="btn btn-primary" onClick={() => setNovo({ tipo: "col", nome: "", matricula: "", cargo: "" })}>+ Colaborador</button></>}</div>
      {certs?.length > 0 && <div className="warnbox"><b>Certificações a vencer/vencidas (90 dias):</b> {certs.slice(0, 6).map((c) => `${c.colaborador} — ${c.habilidade} (${c.vencida ? "VENCIDA" : `${c.dias} d`})`).join(" · ")}</div>}
      <Card>
        <Carregando loading={loading && !data} error={error}>
          {data?.colaboradores?.length && data.habilidades.length ? (
            <div className="tbl-wrap"><table className="tbl">
              <thead><tr><th>Colaborador</th>{data.habilidades.map((h) => <th key={h.id} style={{ textAlign: "center" }}>{h.nome}</th>)}</tr></thead>
              <tbody>{data.colaboradores.map((c) => (
                <tr key={c.id}><td>{c.nome}<div className="muted">{c.cargo || ""}</div></td>
                  {data.habilidades.map((h) => { const x = c.habilidades[String(h.id)]; return (
                    <td key={h.id} style={{ textAlign: "center", background: x ? (x.vencida ? "#fecaca" : COR[x.nivel]) : "transparent", cursor: pode ? "pointer" : undefined }}
                      title={x ? `${NIVEL[x.nivel]}${x.validade ? ` · validade ${fmt.data(x.validade)}` : ""}` : "não possui"} onClick={() => pode && setF({ col: c.id, hab: h.id, nivel: x?.nivel || 2, validade: x?.validade || "" })}>
                      {x ? x.nivel : "·"}</td>); })}</tr>))}</tbody>
            </table></div>
          ) : <Vazio>Cadastre colaboradores e habilidades para montar a matriz de competências.</Vazio>}
        </Carregando>
      </Card>
      <div className="muted" style={{ marginTop: 8 }}>Níveis: 1 aprendiz · 2 autônomo · 3 avançado · 4 instrutor. Vermelho = certificação vencida. {pode && "Clique numa célula para definir o nível."}</div>
      {f && (
        <Modal titulo="Nível de habilidade" onClose={() => setF(null)} rodape={<><button className="btn" onClick={() => setF(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado} onClick={atribuir}>Salvar</button></>}>
          <div className="form-grid"><Field rotulo="Nível"><select value={f.nivel} onChange={(e) => setF({ ...f, nivel: e.target.value })}>{[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n} — {NIVEL[n]}</option>)}</select></Field>
            <Field rotulo="Validade da certificação"><input type="date" value={f.validade || ""} onChange={(e) => setF({ ...f, validade: e.target.value })} /></Field></div>
        </Modal>)}
      {novo && (
        <Modal titulo={novo.tipo === "col" ? "Novo colaborador" : "Nova habilidade"} onClose={() => setNovo(null)} rodape={<><button className="btn" onClick={() => setNovo(null)}>Cancelar</button><button className="btn btn-primary" disabled={ocupado || novo.nome.length < 2} onClick={criar}>Criar</button></>}>
          <div className="form-grid"><Field rotulo="Nome"><input value={novo.nome} onChange={(e) => setNovo({ ...novo, nome: e.target.value })} autoFocus /></Field>
            {novo.tipo === "col" && <><Field rotulo="Matrícula"><input value={novo.matricula} onChange={(e) => setNovo({ ...novo, matricula: e.target.value })} /></Field><Field rotulo="Cargo"><input value={novo.cargo} onChange={(e) => setNovo({ ...novo, cargo: e.target.value })} /></Field></>}</div>
        </Modal>)}
    </>
  );
}

function Escala({ pode }) {
  const [dia, setDia] = useState(new Date().toISOString().slice(0, 10));
  const { data: cob, reload } = useApi("/api/pessoas/cobertura", { data: dia });
  const { data: cols } = useApi("/api/pessoas/colaboradores");
  const { data: centros } = useApi("/api/cadastros/centros");
  const { data: hab } = useApi("/api/pessoas/matriz");
  const [f, setF] = useState({ col: "", centro: "", hab: "", nivel: 2 });
  const { rodar, ocupado } = useAcao();
  const [erro, setErro] = useState(null);
  async function escalar() {
    setErro(null);
    try { await api("/api/pessoas/escala", { method: "POST", body: { colaborador_id: Number(f.col), centro_id: Number(f.centro), data: dia } }); reload(); }
    catch (e) { setErro([e.message, ...(e.detalhes?.faltas || [])].join(" · ")); }
  }
  return (
    <>
      <div className="form-row" style={{ marginBottom: 12 }}>
        <Field rotulo="Dia"><input type="date" value={dia} onChange={(e) => setDia(e.target.value)} /></Field>
        {pode && <><Field rotulo="Colaborador"><select value={f.col} onChange={(e) => setF({ ...f, col: e.target.value })}><option value="">—</option>{(cols || []).map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}</select></Field>
          <Field rotulo="Centro"><select value={f.centro} onChange={(e) => setF({ ...f, centro: e.target.value })}><option value="">—</option>{(centros || []).map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}</select></Field>
          <button className="btn btn-primary" disabled={!f.col || !f.centro} onClick={escalar}>Escalar</button></>}
      </div>
      {erro && <div className="err">{erro}</div>}
      <Card titulo="Cobertura de pessoas qualificadas por centro">
        {cob?.length ? <table className="tbl"><thead><tr><th>Centro</th><th>Exige</th><th>Escalados</th><th>Qualificados</th><th>Status</th></tr></thead>
          <tbody>{cob.map((c) => <tr key={c.centro_id}><td>{c.centro}</td><td>{c.exige.join(", ")}</td><td>{c.escalados.join(", ") || "—"}</td><td>{c.qualificados.join(", ") || "—"}</td><td><Badge tom={c.status === "ok" ? "ok" : "bad"}>{c.status === "ok" ? "coberto" : "SEM COBERTURA"}</Badge></td></tr>)}</tbody></table>
          : <Vazio>Nenhum centro com requisitos de habilidade. Defina requisitos para ativar a checagem de cobertura.</Vazio>}
      </Card>
      {pode && hab && <RequisitoForm centros={centros} habilidades={hab.habilidades} onFeito={reload} rodar={rodar} ocupado={ocupado} />}
    </>
  );
}

function RequisitoForm({ centros, habilidades, onFeito, rodar, ocupado }) {
  const [f, setF] = useState({ centro: "", hab: "", nivel: 2 });
  return (
    <Card titulo="Exigir habilidade num centro" style={{ marginTop: 14 }}>
      <div className="form-row">
        <Field rotulo="Centro"><select value={f.centro} onChange={(e) => setF({ ...f, centro: e.target.value })}><option value="">—</option>{(centros || []).map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}</select></Field>
        <Field rotulo="Habilidade"><select value={f.hab} onChange={(e) => setF({ ...f, hab: e.target.value })}><option value="">—</option>{habilidades.map((h) => <option key={h.id} value={h.id}>{h.nome}</option>)}</select></Field>
        <Field rotulo="Nível mínimo"><select value={f.nivel} onChange={(e) => setF({ ...f, nivel: e.target.value })}>{[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}</select></Field>
        <button className="btn" disabled={ocupado || !f.centro || !f.hab} onClick={() => rodar(() => api("/api/pessoas/requisitos", { method: "POST", body: { centro_id: Number(f.centro), habilidade_id: Number(f.hab), nivel_minimo: Number(f.nivel) } }), "Requisito salvo").then((ok) => ok && onFeito())}>Salvar requisito</button>
      </div>
    </Card>
  );
}

export default function Pessoas() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("pessoas:gerenciar");
  const [aba, setAba] = useState("matriz");
  return (
    <Page titulo="Pessoas e Equipes" sub="Matriz de competências, certificações e escala com checagem de qualificação por máquina.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "matriz", rotulo: "Matriz de competências" }, { id: "escala", rotulo: "Escala e cobertura" }]} />
      {aba === "matriz" ? <Matriz pode={pode} /> : <Escala pode={pode} />}
    </Page>
  );
}
