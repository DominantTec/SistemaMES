// Menu de demonstração — só aparece em máquina VIRTUAL (mock) para quem tem `twin:gerenciar`.
// Injeta eventos no CLP simulado (falha de motor, superaquecimento, alarmes) para mostrar
// como o twin reage. O backend recusa estas ações em máquina real.
import { useState } from "react";
import { enviarComando } from "../comandos";

export default function DemoMenu({ manifest, machineId, frame }) {
  const [aberto, setAberto] = useState(false);
  const [msg, setMsg] = useState(null);
  const acoes = manifest.demo || [];

  const rodar = async (a, arg) => {
    try {
      await enviarComando(machineId, a.acao, arg);
      setMsg(`${a.rotulo}${arg != null ? ` ${arg}` : ""}: enviado`);
    } catch (e) {
      setMsg(String(e.message || e));
    }
    setTimeout(() => setMsg(null), 3500);
  };

  return (
    <div className="tw-demo">
      <button className={aberto ? "on" : ""} onClick={() => setAberto((v) => !v)}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M13 2L4 14h7l-1 8 9-12h-7z" /></svg>
        Demonstração
      </button>
      {aberto && (
        <div className="tw-demo-pop tw-glass">
          <div className="tw-eyebrow">Injetar evento na máquina simulada</div>
          {acoes.map((a) => (
            <div key={a.acao} className="tw-demo-item">
              <span>{a.rotulo}</span>
              {a.escolha ? (
                <div className="tw-demo-n">
                  {Array.from({ length: a.escolha.n(frame) }, (_, i) => i + 1).map((n) => (
                    <button key={n} onClick={() => rodar(a, n)}>{n}</button>
                  ))}
                </div>
              ) : (
                <button className="tw-demo-go" onClick={() => rodar(a)}>Enviar</button>
              )}
            </div>
          ))}
          {msg && <div className="tw-demo-msg">{msg}</div>}
        </div>
      )}
    </div>
  );
}
