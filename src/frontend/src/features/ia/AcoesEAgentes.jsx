import { useState } from "react";
import { api, fmt, useApi } from "../../services/http";
import { Badge, Card, Carregando, Field, StatusBadge, useAcao, Vazio } from "../ui";
import { useAuth } from "../../context/AuthContext";

export function Acoes() {
  const { temPermissao } = useAuth();
  const [status, setStatus] = useState("proposta");
  const { data, loading, error, reload } = useApi("/api/ia/acoes", { status, limit: 200 });
  const { rodar, ocupado } = useAcao();
  const decidir = (a, rota, msg) => rodar(() => api(`/api/ia/acoes/${a.id}/${rota}`, { method: "POST" }), msg).then((ok) => ok && reload());
  return (
    <>
      <div className="note">Toda mudança sugerida por um agente passa por aqui: <b>o que</b> ele quer fazer, <b>por quê</b>, a <b>prévia da simulação</b> e o <b>risco</b>. Você aprova, o sistema executa e tudo fica auditado. Ajustes de máquina <b>nunca</b> são automáticos.</div>
      <div className="searchbar">
        <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Todas</option>{["proposta", "executada", "rejeitada", "falhou", "expirada"].map((s) => <option key={s} value={s}>{s}</option>)}</select>
        <button className="btn" onClick={reload}>Atualizar</button>
      </div>
      <Carregando loading={loading && !data} error={error}>
        {data?.length ? data.map((a) => (
          <Card key={a.id} titulo={`#${a.id} · ${a.descricao_tipo || a.tipo}`} acoes={<span className="row"><StatusBadge status={a.status} /><Badge tom={a.risco === "alto" ? "bad" : a.risco === "medio" ? "warn" : "ok"}>risco {a.risco}</Badge>{a.automatica && <Badge tom="info">automática</Badge>}</span>}>
            <div className="muted" style={{ marginBottom: 6 }}>{a.agente} · {fmt.dataHora(a.proposta_em)}</div>
            <div style={{ marginBottom: 8 }}>{a.justificativa}</div>
            <details><summary className="muted" style={{ cursor: "pointer" }}>Parâmetros, prévia e resultado</summary>
              <pre className="mono" style={{ fontSize: 11, whiteSpace: "pre-wrap" }}>{JSON.stringify({ parametros: a.parametros, previa: a.previa, resultado: a.resultado }, null, 2)}</pre></details>
            {a.status === "proposta" && (
              <div className="row" style={{ marginTop: 8 }}>
                {temPermissao(a.permissao_para_aprovar) ? <>
                  <button className="btn btn-primary" disabled={ocupado} onClick={() => decidir(a, "aprovar", "Ação aprovada e executada")}>Aprovar e executar</button>
                  <button className="btn" disabled={ocupado} onClick={() => decidir(a, "rejeitar", "Ação rejeitada")}>Rejeitar</button></>
                  : <span className="muted">Aprovar exige <span className="mono">{a.permissao_para_aprovar}</span>.</span>}
              </div>)}
            {a.status !== "proposta" && a.decidida_por && <div className="muted" style={{ marginTop: 6 }}>Decidida por <b>{a.decidida_por}</b> em {fmt.dataHora(a.decidida_em)}</div>}
          </Card>
        )) : <Vazio>Nenhuma ação {status ? `“${status}”` : ""}.</Vazio>}
      </Carregando>
    </>
  );
}

const DESC_NIVEL = ["Desligado — o agente não responde.", "Sugere — só recomenda no texto, não cria ações.", "Aprova-e-executa — cria ações; um humano aprova e o sistema executa.", "Autônomo em faixa segura — executa sozinho só ações de baixo risco permitidas; o resto continua exigindo aprovação."];

export function Agentes() {
  const { temPermissao } = useAuth();
  const gestor = temPermissao("ia:gerenciar");
  const { data, loading, error, reload } = useApi("/api/ia/agentes");
  const { data: licoes, reload: recLicoes } = useApi("/api/ia/licoes");
  const { rodar, ocupado } = useAcao();
  const [lim, setLim] = useState({});
  const mudar = (a, nivel, limites) => rodar(() => api(`/api/ia/agentes/${a.agente}`, { method: "PUT", body: { nivel, limites } }), `${a.agente}: nível ${nivel}`).then((ok) => ok && reload());
  const licao = (id, d) => rodar(() => api(`/api/ia/licoes/${id}/${d}`, { method: "POST" }), d === "aprovar" ? "Lição aprovada" : "Lição rejeitada").then((ok) => ok && recLicoes());
  return (
    <>
      <div className="note"><b>Nível de autonomia por agente.</b> Suba um nível de cada vez, só depois de acompanhar as propostas do agente por um tempo. Segurança de máquina não depende da IA: os limites duros ficam no CLP.</div>
      <Carregando loading={loading && !data} error={error}>
        <div className="grid-2">{(data || []).map((a) => (
          <Card key={a.agente} titulo={a.agente} acoes={<Badge tom={a.nivel === 0 ? "bad" : a.nivel >= 3 ? "warn" : "info"}>nível {a.nivel}</Badge>}>
            <div className="muted" style={{ marginBottom: 8 }}>{a.descricao}</div>
            <div className="lines">{[0, 1, 2, 3].map((n) => (
              <label key={n} className="check" style={{ alignItems: "flex-start" }}>
                <input type="radio" name={`n-${a.agente}`} checked={a.nivel === n} disabled={!gestor || ocupado} onChange={() => mudar(a, n, undefined)} />
                <span><b>{n}</b> — {DESC_NIVEL[n]}</span></label>))}</div>
            {a.agente === "processo" && (
              <div style={{ marginTop: 10 }}>
                <div className="card-title"><span>Limites para ajustes de máquina</span></div>
                <div className="form-row">
                  <Field rotulo="Rotação mín. (%)"><input type="number" style={{ width: 90 }} defaultValue={a.limites?.rpm_min ?? 70} onChange={(e) => setLim({ ...lim, rpm_min: Number(e.target.value) })} disabled={!gestor} /></Field>
                  <Field rotulo="Rotação máx. (%)"><input type="number" style={{ width: 90 }} defaultValue={a.limites?.rpm_max ?? 115} onChange={(e) => setLim({ ...lim, rpm_max: Number(e.target.value) })} disabled={!gestor} /></Field>
                  <Field rotulo="Setpoint máx. (± °C)"><input type="number" style={{ width: 90 }} defaultValue={a.limites?.offset_max ?? 10} onChange={(e) => setLim({ ...lim, offset_max: Number(e.target.value) })} disabled={!gestor} /></Field>
                  {gestor && <button className="btn" disabled={ocupado} onClick={() => mudar(a, undefined, { ...a.limites, ...lim })}>Salvar limites</button>}
                </div>
              </div>)}
          </Card>))}</div>
      </Carregando>
      <Card titulo="Lições aprendidas (memória dos agentes)" style={{ marginTop: 14 }}>
        <div className="muted" style={{ marginBottom: 8 }}>Padrões que um agente observou e propôs. Só as <b>aprovadas</b> entram no contexto dele.</div>
        {licoes?.length ? <table className="tbl"><thead><tr><th>Agente</th><th>Lição</th><th>Status</th><th /></tr></thead>
          <tbody>{licoes.map((l) => <tr key={l.id}><td>{l.agente}</td><td>{l.texto}</td><td><StatusBadge status={l.status} /></td>
            <td className="right">{gestor && l.status === "proposta" && <span className="row" style={{ justifyContent: "flex-end" }}><button className="btn btn-sm btn-primary" onClick={() => licao(l.id, "aprovar")}>Aprovar</button><button className="btn btn-sm" onClick={() => licao(l.id, "rejeitar")}>Rejeitar</button></span>}</td></tr>)}</tbody></table>
          : <Vazio>Nenhuma lição registrada.</Vazio>}
      </Card>
    </>
  );
}
