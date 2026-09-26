// Composição da tela do twin: palco 3D em tela cheia + interface mínima sobreposta.
// Os dados detalhados já existem no PCP — aqui aparecem só sob demanda (hover, inspetor).
// Modo ao vivo: telemetria + insights preditivos. Modo simulação: a cena renderiza o frame
// previsto do cenário no instante escolhido na linha do tempo (mesmo componente, outro frame).
import { useEffect, useMemo } from "react";
import { useShallow } from "zustand/react/shallow";
import { useAuth } from "../../../context/AuthContext";
import TwinCanvas from "../TwinCanvas";
import { useTwin } from "../store";
import { useLiveMachine } from "../useLiveMachine";
import { fundirInsights, useInsights } from "../useInsights";
import { frameEm, fmtTempo } from "../frame";
import { TopBar, KpiRibbon, AlertStrip, PartsPanel, CamControls } from "./Chrome";
import Inspector from "./Inspector";
import { ScenarioPanel, Timeline } from "./Simulacao";
import DemoMenu from "./Demo";
import TagLayer from "./TagLayer";
import { useSimulacao } from "../useSimulacao";
import "../twin.css";
import "../twin-sim.css";

// KPIs da máquina + "efeito da última alteração": vazão de agora vs. a de antes do último "Aplicar na máquina".
function kpisComEfeito(manifest, frame, derived, ultima, simAtivo) {
  const base = manifest.kpis(frame, derived);
  if (!ultima || simAtivo || !frame || !(ultima.vazaoAntes > 1)) return base;
  const antes = ultima.vazaoAntes, agora = frame.vazao;
  const pct = (agora / antes - 1) * 100;
  return [...base, {
    rotulo: "Efeito da alteração",
    valor: `${pct > 0 ? "+" : ""}${pct.toFixed(1).replace(".", ",")}%`,
    un: `${Math.round(antes)} → ${Math.round(agora)} kg/h`,
  }];
}

export default function TwinShell({ manifest, machineId }) {
  const live = useLiveMachine(machineId, manifest.toFrame);
  const { temPermissao } = useAuth();
  const gerencia = temPermissao("twin:gerenciar");
  // Só o que este componente usa — assim o hover (que muda a cada movimento do mouse) não o re-renderiza.
  const { selectedId, presentation, mode, previsao, cursor, painelPecas, clearSelection, ultimaAplicacao } = useTwin(useShallow((s) => ({
    selectedId: s.selectedId, presentation: s.presentation, mode: s.mode, previsao: s.previsao,
    cursor: s.cursor, painelPecas: s.painelPecas, clearSelection: s.clearSelection, ultimaAplicacao: s.ultimaAplicacao,
  })));
  const simAtivo = mode === "simulacao" && !!manifest.simulacao;
  const simEstado = useSimulacao(machineId, manifest, simAtivo);
  const insights = useInsights(machineId, !simAtivo);

  // Frame exibido: ao vivo, ou o do cenário no instante do cursor (viagem no tempo).
  const frameSim = simAtivo && previsao ? frameEm(previsao.frames, cursor) : null;
  const frame = frameSim || live.frame;
  const derivado = useMemo(() => (frame ? manifest.deriveAll(frame) : {}), [frame, manifest]);
  const derived = useMemo(() => (simAtivo ? derivado : fundirInsights(derivado, insights)), [simAtivo, derivado, insights]);
  const hist = useMemo(
    () => (simAtivo && previsao ? previsao.frames.map((f) => ({ t: f.t, frame: f })) : live.hist),
    [simAtivo, previsao, live.hist],
  );
  const selDef = manifest.parts.find((p) => p.id === selectedId);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") {
        const s = useTwin.getState();
        if (s.presentation) s.togglePresentation();
        else s.clearSelection();
      }
    };
    addEventListener("keydown", onKey);
    return () => {
      removeEventListener("keydown", onKey);
      useTwin.getState().reset();
      useTwin.getState().setMode("vivo");
    };
  }, []);

  if (live.erro && !live.frame) return <div className="twin-root tw-center">Não foi possível carregar: {live.erro}</div>;
  if (!frame) return <div className="twin-root tw-center"><div className="tw-spin" />Conectando ao gêmeo digital…</div>;

  // Reserva de espaço ao redor do palco: painel à esquerda, inspetor à direita, linha do tempo embaixo.
  const espaco = presentation ? "" : [
    simAtivo ? " tw-l-sim" : painelPecas ? " tw-l-parts" : "",
    selDef ? " tw-r" : "",
    simAtivo && previsao ? " tw-b" : "",
  ].join("");

  const estado = simAtivo
    ? { label: frameSim ? `Simulação · ${fmtTempo(cursor)}` : "Simulação", tone: "sim" }
    : manifest.estado(frame);

  return (
    <div className={`twin-root${presentation ? " tw-apres" : ""}${simAtivo ? " tw-sim" : ""}${espaco}`}>
      {/* O palco 3D encolhe para abrir espaço aos painéis (nunca fica por baixo deles). */}
      <div className="tw-stage">
        <TwinCanvas manifest={manifest} frame={frame} derived={derived} />
        <TagLayer parts={manifest.parts} derived={derived} />
      </div>

      <TopBar nome={live.data?.nome || manifest.nome} estado={estado} conectado={live.conectado}
              machineId={machineId} presentation={presentation} temSimulacao={!!manifest.simulacao}>
        {gerencia && live.data?.demo && manifest.demo && <DemoMenu manifest={manifest} machineId={machineId} frame={live.frame} />}
      </TopBar>
      {!presentation && <AlertStrip parts={manifest.parts} derived={derived} />}
      {!presentation && !simAtivo && <PartsPanel parts={manifest.parts} derived={derived} />}
      {!presentation && simAtivo && (
        <ScenarioPanel manifest={manifest} machineId={machineId} frameVivo={live.frame} estado={simEstado}
                       podeAplicar={gerencia && !!live.data?.pode_aplicar} gerencia={gerencia} />
      )}
      {!presentation && selDef && (
        <Inspector def={selDef} info={derived[selDef.id]} hist={hist} machineId={machineId}
                   onClose={clearSelection} previsto={simAtivo} />
      )}
      {!presentation && simAtivo && <Timeline manifest={manifest} />}
      {!presentation && <CamControls />}
      <KpiRibbon kpis={kpisComEfeito(manifest, frame, derived, ultimaAplicacao, simAtivo)} previsto={simAtivo && !!frameSim} />
      {!presentation && !selDef && !simAtivo && (
        <div className="tw-hint">Clique em um componente · arraste para girar · botão direito move · role para aproximar</div>
      )}
    </div>
  );
}
