// Configurações → Máquinas e Registradores: cadastra linha, máquina (IP/porta do CLP) e o
// mapa de registradores Modbus direto no banco (tb_ihm / tb_registrador). O adaptador
// repassa ao Coletor em até 60 s, sem reiniciar nada. Mesmo molde da tabela de
// registradores do projeto da máquina de tração: uma linha por registrador, salva tudo junto.
import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { apiFetch } from "../services/api";
import "./CadastroMaquinas.css";

const MAQUINA_VAZIA = { id: null, nome: "", id_linha: "", tipo: "", ip: "", porta: 502 };

// "D412" (CLP Delta) vira 4096 + 412; só dígitos = endereço Modbus direto.
function interpretarEndereco(texto) {
  const t = String(texto ?? "").trim().toUpperCase();
  const delta = /^D(\d+)$/.exec(t);
  if (delta) return 4096 + Number(delta[1]);
  if (/^\d+$/.test(t)) return Number(t);
  return null;
}

async function chamar(url, opts = {}) {
  const res = await apiFetch(url, {
    ...opts,
    headers: opts.body ? { "Content-Type": "application/json" } : undefined,
  });
  const dados = await res.json().catch(() => null);
  if (!res.ok) {
    let msg = dados?.detail ?? `Erro ${res.status}`;
    if (Array.isArray(msg)) msg = msg.map((e) => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`).join("; ");
    throw new Error(msg);
  }
  return dados;
}

function paraLinhaTabela(r) {
  return { id: r.id, enderecoTexto: String(r.endereco), nome: r.nome, words: r.words, divisor: r.divisor };
}

function TabelaRegistradores({ idMaquina, podeEditar }) {
  const [linhas, setLinhas]   = useState([]);
  const [msg, setMsg]         = useState(null);
  const [salvando, setSalvando] = useState(false);
  const [alterado, setAlterado] = useState(false);

  function carregar() {
    setMsg(null);
    chamar(`/api/config/cadastro/maquinas/${idMaquina}/registradores`)
      .then((regs) => { setLinhas(regs.map(paraLinhaTabela)); setAlterado(false); })
      .catch((e) => setMsg({ erro: true, texto: e.message }));
  }
  useEffect(carregar, [idMaquina]);

  function mudar(i, patch) {
    setLinhas((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
    setAlterado(true);
  }
  function adicionar() {
    setLinhas((ls) => [...ls, { id: null, enderecoTexto: "", nome: "", words: 1, divisor: 1 }]);
    setAlterado(true);
  }
  function remover(i) {
    setLinhas((ls) => ls.filter((_, j) => j !== i));
    setAlterado(true);
  }

  async function salvar() {
    setMsg(null);
    const registradores = [];
    for (const [i, l] of linhas.entries()) {
      const endereco = interpretarEndereco(l.enderecoTexto);
      if (endereco === null) {
        setMsg({ erro: true, texto: `Linha ${i + 1}: endereço "${l.enderecoTexto}" inválido. Use D412 ou um número.` });
        return;
      }
      registradores.push({ id: l.id, endereco, nome: l.nome.trim(), words: Number(l.words), divisor: Number(l.divisor) });
    }
    setSalvando(true);
    try {
      const r = await chamar(`/api/config/cadastro/maquinas/${idMaquina}/registradores`, {
        method: "PUT", body: JSON.stringify({ registradores }),
      });
      carregar();
      setMsg({ erro: false, texto: `Salvo: ${r.criados} criados, ${r.atualizados} atualizados, ${r.apagados} removidos. O coletor passa a ler em até 1 minuto.` });
    } catch (e) {
      setMsg({ erro: true, texto: e.message });
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="cm-regs">
      <div className="cm-regs-head">
        <h3>Registradores</h3>
        {podeEditar && (
          <div className="cm-btns">
            <button type="button" className="cm-btn" onClick={adicionar}>+ Adicionar registrador</button>
            <button type="button" className="cm-btn cm-btn--primario" onClick={salvar} disabled={salvando || !alterado}>
              {salvando ? "Salvando..." : "Salvar registradores"}
            </button>
          </div>
        )}
      </div>

      {msg && <div className={msg.erro ? "cm-erro" : "cm-ok"}>{msg.texto}</div>}

      {linhas.length === 0 ? (
        <div className="cm-vazio">Nenhum registrador. {podeEditar && "Clique em \"Adicionar registrador\" para mapear um endereço Modbus."}</div>
      ) : (
        <table className="cm-tabela">
          <thead>
            <tr>
              <th>Endereço</th><th>Nome</th><th>Tipo</th><th>Divisor</th>{podeEditar && <th></th>}
            </tr>
          </thead>
          <tbody>
            {linhas.map((l, i) => {
              const end = interpretarEndereco(l.enderecoTexto);
              const ehDelta = /^\s*d/i.test(l.enderecoTexto);
              return (
                <tr key={l.id ?? `novo-${i}`}>
                  <td>
                    <input className="cm-mono" value={l.enderecoTexto} placeholder="D412 ou 4508" disabled={!podeEditar}
                      onChange={(e) => mudar(i, { enderecoTexto: e.target.value })} />
                    {ehDelta && <span className={end === null ? "cm-dica cm-dica--erro" : "cm-dica"}>{end === null ? "inválido" : `Modbus ${end}`}</span>}
                  </td>
                  <td>
                    <input className="cm-mono" value={l.nome} placeholder="status_maquina" disabled={!podeEditar}
                      onChange={(e) => mudar(i, { nome: e.target.value })} />
                  </td>
                  <td>
                    <select value={l.words} disabled={!podeEditar} onChange={(e) => mudar(i, { words: Number(e.target.value) })}>
                      <option value={1}>WORD (16 bits)</option>
                      <option value={2}>REAL / 32 bits (2 words)</option>
                      {l.words > 2 && <option value={l.words}>Texto ({l.words} words)</option>}
                    </select>
                  </td>
                  <td>
                    <input type="number" min="0" step="any" value={l.divisor} disabled={!podeEditar}
                      onChange={(e) => mudar(i, { divisor: e.target.value })} />
                  </td>
                  {podeEditar && (
                    <td><button type="button" className="cm-remover" title="Remover" onClick={() => remover(i)}>×</button></td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      <div className="cm-notas">
        <p><b>Endereço:</b> no CLP Delta digite o registrador (ex.: <code>D3012</code>), que vira 4096 + 3012. Outros CLPs: o endereço Modbus do holding register (na notação 40001, subtraia 40001).</p>
        <p><b>Tipo:</b> REAL ocupa 2 registradores seguidos (N e N+1), word baixa primeiro. <b>Divisor:</b> valor mostrado = valor lido ÷ divisor (ex.: 10 quando o CLP manda 253 para 25,3).</p>
        <p><b>Tela padrão de produção:</b> use os nomes <code>status_maquina</code> (49 = produzindo), <code>produzido</code>, <code>reprovado</code> e <code>total_produzido</code>. Os demais nomes são livres, sem espaços.</p>
      </div>
    </div>
  );
}

export default function CadastroMaquinas() {
  const { temPermissao } = useAuth();
  const podeEditar = temPermissao("config:gerenciar");

  const [maquinas, setMaquinas] = useState([]);
  const [linhas, setLinhas]     = useState([]);
  const [tipos, setTipos]       = useState([]);
  const [form, setForm]         = useState(null);       // máquina em edição (null = nenhuma selecionada)
  const [novaLinha, setNovaLinha] = useState("");
  const [msg, setMsg]           = useState(null);
  const [salvando, setSalvando] = useState(false);

  function carregarListas() {
    return Promise.all([
      chamar("/api/config/cadastro/maquinas").then(setMaquinas),
      chamar("/api/config/cadastro/linhas").then(setLinhas),
      chamar("/api/config/tipos-maquina").then(setTipos),
    ]).catch((e) => setMsg({ erro: true, texto: e.message }));
  }
  useEffect(() => { carregarListas(); }, []);

  function selecionar(m) {
    setMsg(null);
    setNovaLinha("");
    setForm(m ? { ...m, tipo: m.tipo || "" } : { ...MAQUINA_VAZIA, id_linha: linhas[0]?.id ?? "" });
  }

  async function criarLinha() {
    if (!novaLinha.trim()) return;
    setMsg(null);
    try {
      const { id } = await chamar("/api/config/cadastro/linhas", { method: "POST", body: JSON.stringify({ nome: novaLinha.trim() }) });
      await chamar("/api/config/cadastro/linhas").then(setLinhas);
      setForm((f) => ({ ...f, id_linha: id }));
      setNovaLinha("");
    } catch (e) {
      setMsg({ erro: true, texto: e.message });
    }
  }

  async function salvarMaquina(e) {
    e.preventDefault();
    setMsg(null);
    setSalvando(true);
    const corpo = JSON.stringify({
      nome: form.nome, ip: form.ip, porta: Number(form.porta),
      id_linha: form.id_linha === "" ? null : Number(form.id_linha), tipo: form.tipo || null,
    });
    try {
      let id = form.id;
      if (id) await chamar(`/api/config/cadastro/maquinas/${id}`, { method: "PUT", body: corpo });
      else id = (await chamar("/api/config/cadastro/maquinas", { method: "POST", body: corpo })).id;
      await carregarListas();
      setForm((f) => ({ ...f, id }));
      setMsg({ erro: false, texto: form.id ? "Máquina salva." : "Máquina criada. Agora cadastre os registradores abaixo." });
    } catch (err) {
      setMsg({ erro: true, texto: err.message });
    } finally {
      setSalvando(false);
    }
  }

  const campo = (k) => ({ value: form[k] ?? "", disabled: !podeEditar, onChange: (e) => setForm((f) => ({ ...f, [k]: e.target.value })) });

  return (
    <div className="cm-root">
      <aside className="cm-lista">
        {podeEditar && <button type="button" className="cm-btn cm-btn--primario cm-nova" onClick={() => selecionar(null)}>+ Nova máquina</button>}
        {maquinas.length === 0 && <div className="cm-vazio">Nenhuma máquina cadastrada.</div>}
        {maquinas.map((m) => (
          <button type="button" key={m.id} onClick={() => selecionar(m)}
            className={`cm-item${form?.id === m.id ? " cm-item--ativo" : ""}`}>
            <span className="cm-item-nome">{m.nome}</span>
            <span className="cm-item-sub">{m.linha} · {m.ip}:{m.porta}</span>
            <span className="cm-item-sub">{m.tipo || "sem tipo"} · {m.n_registradores} registradores</span>
          </button>
        ))}
      </aside>

      <section className="cm-detalhe">
        {!form ? (
          <div className="cm-vazio">Escolha uma máquina na lista{podeEditar ? " ou clique em \"Nova máquina\"" : ""}.</div>
        ) : (
          <>
            <form className="cm-form" onSubmit={salvarMaquina}>
              <h3>{form.id ? `Máquina #${form.id}` : "Nova máquina"}</h3>
              <div className="cm-grid">
                <label>Nome<input {...campo("nome")} required placeholder="Extrusora 1" /></label>
                <label>Linha de produção
                  <select {...campo("id_linha")} required>
                    <option value="" disabled>Escolha…</option>
                    {linhas.map((l) => <option key={l.id} value={l.id}>{l.nome}</option>)}
                  </select>
                </label>
                <label>Tipo de máquina
                  <select {...campo("tipo")}>
                    <option value="">(tela padrão de produção)</option>
                    {tipos.map((t) => <option key={t.id} value={t.nome}>{t.nome}</option>)}
                  </select>
                </label>
                <label>IP do CLP<input {...campo("ip")} required placeholder="192.168.0.50" className="cm-mono" /></label>
                <label>Porta Modbus TCP<input {...campo("porta")} type="number" min="1" max="65535" required className="cm-mono" /></label>
              </div>
              {podeEditar && (
                <div className="cm-nova-linha">
                  <input value={novaLinha} onChange={(e) => setNovaLinha(e.target.value)} placeholder="Nome de uma linha nova" />
                  <button type="button" className="cm-btn" onClick={criarLinha} disabled={!novaLinha.trim()}>Criar linha</button>
                </div>
              )}
              {msg && <div className={msg.erro ? "cm-erro" : "cm-ok"}>{msg.texto}</div>}
              {podeEditar && (
                <div className="cm-btns">
                  <button type="submit" className="cm-btn cm-btn--primario" disabled={salvando}>
                    {salvando ? "Salvando..." : form.id ? "Salvar máquina" : "Criar máquina"}
                  </button>
                </div>
              )}
            </form>

            {form.id && <TabelaRegistradores idMaquina={form.id} podeEditar={podeEditar} />}
          </>
        )}
      </section>
    </div>
  );
}
