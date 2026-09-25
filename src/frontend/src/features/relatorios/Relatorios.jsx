import { useState } from "react";
import { useApi } from "../../services/http";
import { apiFetch } from "../../services/api";
import { Card, Carregando, Page, useToast } from "../ui";

export default function Relatorios() {
  const { data, loading, error } = useApi("/api/relatorios");
  const toast = useToast();
  const [baixando, setBaixando] = useState(null);
  async function baixar(nome, formato) {
    setBaixando(`${nome}.${formato}`);
    try {
      const r = await apiFetch(`/api/relatorios/${nome}?formato=${formato}`);
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Erro ${r.status}`);
      const url = URL.createObjectURL(await r.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: `${nome}.${formato}` });
      document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
    } catch (e) { toast(e.message, true); } finally { setBaixando(null); }
  }
  return (
    <Page titulo="Relatórios" sub="Exporte os dados da operação para Excel (XLSX) ou CSV — sempre refletindo o momento atual.">
      <Carregando loading={loading && !data} error={error}>
        <div className="grid-2">{(data || []).map((r) => (
          <Card key={r.nome} titulo={r.titulo}>
            <div className="row">
              <button className="btn btn-primary" disabled={!r.disponivel || !!baixando} onClick={() => baixar(r.nome, "xlsx")}>{baixando === `${r.nome}.xlsx` ? "Gerando…" : "Baixar Excel"}</button>
              <button className="btn" disabled={!r.disponivel || !!baixando} onClick={() => baixar(r.nome, "csv")}>CSV</button>
              {!r.disponivel && <span className="muted">Sem permissão</span>}
            </div>
          </Card>))}</div>
      </Carregando>
    </Page>
  );
}
