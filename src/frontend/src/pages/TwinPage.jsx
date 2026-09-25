// Tela cheia do gêmeo digital: /twin/:machineId. Descobre o tipo da máquina, busca o
// manifesto no registry e entrega ao TwinShell (que conhece só o contrato do manifesto).
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiFetch } from "../services/api";
import { getTwinManifest } from "../twin/machines/registry";
import TwinShell from "../twin/core/ui/TwinShell";
import "../twin/core/twin.css";

export default function TwinPage() {
  const { machineId } = useParams();
  const [tipo, setTipo] = useState(undefined); // undefined = carregando, null = falhou
  const [erro, setErro] = useState(null);

  useEffect(() => {
    let ativo = true;
    apiFetch(`/api/twin/${machineId}/estado`)
      .then((r) => r.json())
      .then((d) => { if (!ativo) return; if (d.erro) setErro(d.erro); else setTipo(d.tipo_maquina || null); })
      .catch((e) => ativo && setErro(String(e)));
    return () => { ativo = false; };
  }, [machineId]);

  if (erro) return <div className="twin-root tw-center">{erro}</div>;
  if (tipo === undefined) return <div className="twin-root tw-center"><div className="tw-spin" />Carregando…</div>;

  const manifest = getTwinManifest(tipo);
  if (!manifest) {
    return (
      <div className="twin-root tw-center">
        <div>Esta máquina ({tipo || "sem tipo"}) ainda não tem gêmeo digital.</div>
        <Link to={`/maquina/${machineId}`} className="tw-link">Voltar à máquina</Link>
      </div>
    );
  }
  return <TwinShell key={machineId} manifest={manifest} machineId={machineId} />;
}
