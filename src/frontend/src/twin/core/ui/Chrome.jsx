// Peças de interface fora do palco 3D: barra superior, faixa de KPIs, alertas, lista de peças.
import { Link } from "react-router-dom";
import { STATUS, corStatus } from "../health";
import { useTwin } from "../store";
import { camApi } from "../overlay";

const Icone = ({ d }) => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
       strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
);
const I = {
  voltar: "M15 18l-6-6 6-6",
  explodir: "M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M18 6l-2.5 2.5M8.5 15.5L6 18",
  lista: "M4 6h16M4 12h16M4 18h10",
  play: "M8 5l11 7-11 7z",
  reset: "M3 12a9 9 0 1 0 3-6.7M3 4v5h5",
  sim: "M4 19V9M10 19V5M16 19v-7M22 19H2",
};

const TONS = { ok: "#34d399", warn: "#fbbf24", fault: "#f87171", info: "#60a5fa", idle: "#94a3b8", sim: "#a78bfa" };

export function TopBar({ nome, estado, conectado, machineId, presentation, temSimulacao, children }) {
  const { explode, painelPecas, mode, setMode, toggleExplode, togglePainelPecas, togglePresentation, reset } = useTwin();
  return (
    <>
      <div className={`tw-top-l tw-glass${presentation ? " tw-mini" : ""}`}>
        {!presentation && (
          <Link to={`/maquina/${machineId}`} className="tw-back" aria-label="Voltar à máquina"><Icone d={I.voltar} /></Link>
        )}
        <div>
          <div className="tw-eyebrow">Gêmeo digital</div>
          <div className="tw-title">{nome}</div>
        </div>
        {estado && (
          <span className="tw-chip" style={{ "--c": TONS[estado.tone] }}><i />{estado.label}</span>
        )}
        {!conectado && !presentation && <span className="tw-off" title="Sem conexão em tempo real">offline</span>}
      </div>

      {!presentation && (
        <div className="tw-top-r tw-glass">
          {temSimulacao && (
            <div className="tw-modo" role="tablist" aria-label="Modo">
              <button role="tab" aria-selected={mode === "vivo"} className={mode === "vivo" ? "on" : ""} onClick={() => setMode("vivo")}>Ao vivo</button>
              <button role="tab" aria-selected={mode === "simulacao"} className={mode === "simulacao" ? "on" : ""} onClick={() => setMode("simulacao")}><Icone d={I.sim} />Simulação</button>
            </div>
          )}
          <button className={explode ? "on" : ""} onClick={toggleExplode}><Icone d={I.explodir} />Explodir</button>
          {mode === "vivo" && <button className={painelPecas ? "on" : ""} onClick={togglePainelPecas}><Icone d={I.lista} />Componentes</button>}
          <button onClick={reset}><Icone d={I.reset} />Reiniciar vista</button>
          {children}
          <button onClick={togglePresentation}><Icone d={I.play} />Apresentar</button>
        </div>
      )}
      {presentation && (
        <button className="tw-sair tw-glass" onClick={togglePresentation}>Sair da apresentação</button>
      )}
    </>
  );
}

/** Controles de câmera na tela: zoom e vistas prontas (mais fácil que só arrastar). */
export function CamControls() {
  const vistas = [["iso", "3D"], ["frente", "Frente"], ["lateral", "Saída"], ["topo", "Topo"]];
  return (
    <div className="tw-cam tw-glass" role="group" aria-label="Câmera">
      <button onClick={() => camApi.current?.zoom(-0.25)} aria-label="Aproximar" title="Aproximar (+)">+</button>
      <button onClick={() => camApi.current?.zoom(0.25)} aria-label="Afastar" title="Afastar (−)">−</button>
      <i />
      {vistas.map(([id, rot]) => (
        <button key={id} className="tw-cam-v" onClick={() => camApi.current?.vista(id)} title={`Vista: ${rot}`}>{rot}</button>
      ))}
    </div>
  );
}

export function KpiRibbon({ kpis, previsto }) {
  return (
    <div className="tw-kpis tw-glass">
      {previsto && <span className="tw-kpi-tag">previsto</span>}
      {kpis.map((k) => (
        <div key={k.rotulo} className="tw-kpi">
          <span className="tw-kpi-l">
            {k.status && k.status !== "ok" && <i style={{ background: corStatus(k.status) }} />}
            {k.rotulo}
          </span>
          <b>{k.valor}<em>{k.un}</em></b>
        </div>
      ))}
    </div>
  );
}

/** Peças em alerta — clicar seleciona a peça e a câmera voa até ela. */
export function AlertStrip({ parts, derived }) {
  const select = useTwin((s) => s.select);
  const selectedId = useTwin((s) => s.selectedId);
  const lista = parts
    .map((p) => ({ p, i: derived[p.id] }))
    .filter(({ i }) => i && i.visible !== false && i.status && i.status !== "ok")
    .sort((a, b) => STATUS[b.i.status].ordem - STATUS[a.i.status].ordem)
    .slice(0, 4);
  if (!lista.length) return null;
  return (
    <div className="tw-alerts">
      {lista.map(({ p, i }) => (
        <button key={p.id} className={`tw-alert tw-glass tw-${i.status}${selectedId === p.id ? " on" : ""}`}
                onClick={() => select(p.id)}>
          <span className="tw-alert-i">!</span>
          <span><b>{p.label}</b><em>{i.metrics?.[0] ? `${i.metrics[0].rotulo}: ${i.metrics[0].valor} ${i.metrics[0].un || ""}` : STATUS[i.status].rotulo}</em></span>
        </button>
      ))}
    </div>
  );
}

/** Lista lateral de componentes — útil em toque e para achar peças pequenas. */
export function PartsPanel({ parts, derived }) {
  const selectedId = useTwin((s) => s.selectedId);
  const select = useTwin((s) => s.select);
  const painelPecas = useTwin((s) => s.painelPecas);
  if (!painelPecas) return null;
  const grupos = [...new Set(parts.filter((p) => p.selectable !== false).map((p) => p.group))];
  return (
    <nav className="tw-parts tw-glass">
      {grupos.map((g) => (
        <section key={g}>
          <div className="tw-eyebrow">{g}</div>
          <div className="tw-plist">
            {parts.filter((p) => p.group === g && !p.chip && p.selectable !== false && derived[p.id]?.visible !== false).map((p) => (
              <button key={p.id} className={selectedId === p.id ? "on" : ""} onClick={() => select(p.id)}>
                <i style={{ background: corStatus(derived[p.id]?.status) }} />{p.label}
              </button>
            ))}
          </div>
          {parts.some((p) => p.group === g && p.chip) && (
            <div className="tw-chips">
              {parts.filter((p) => p.group === g && p.chip).map((p) => (
                <button key={p.id} title={p.label} className={selectedId === p.id ? "on" : ""}
                        style={{ "--c": corStatus(derived[p.id]?.status) }} onClick={() => select(p.id)}>
                  {p.chip}
                </button>
              ))}
            </div>
          )}
        </section>
      ))}
    </nav>
  );
}
