import { fmtDT, fmtDur } from "./util";

// As duas sequências de alarme da máquina, lado a lado:
//   AVISO  — toca e some sozinho quando a causa passa
//   PARADA — trava a máquina até o reset manual
// Cada uma mostra o estado agora e os disparos das últimas 24 h; o histórico de qualquer
// período fica no Relatório.

const TIPOS = {
  aviso: {
    titulo: "Sequência de AVISO", cor: "var(--signal)", icone: "⚠",
    nota: "Alerta o operador. Some sozinho quando a causa passa.",
  },
  parada: {
    titulo: "Sequência de PARADA", cor: "var(--danger)", icone: "⛔",
    nota: "Trava a máquina. Só sai com o reset manual.",
  },
};

function Painel({ tipo, ativo, eventos, onHistorico }) {
  const T = TIPOS[tipo];
  const lista = eventos.filter((e) => e.tipo === tipo);
  return (
    <div className={`md-card hmi-alarme hmi-alarme-${tipo}${ativo ? " ativo" : ""}`}>
      <div className="hmi-alarme-topo">
        <span className="hmi-lampada" style={{ "--cor": T.cor }} aria-hidden="true" />
        <div>
          <div className="hmi-alarme-titulo">{T.titulo}</div>
          <div className="hmi-alarme-nota">{T.nota}</div>
        </div>
        <span className="hmi-alarme-estado" role="status">{ativo ? `${T.icone} ATIVO` : "Normal"}</span>
      </div>
      <div className="hmi-alarme-cont"><b>{lista.length}</b> disparo(s) nas últimas 24 h</div>
      {lista.length === 0 ? (
        <div className="eb-vazio">Nenhum disparo nas últimas 24 h.</div>
      ) : (
        <div className="hmi-alarme-lista">
          {lista.slice(0, 3).map((e) => (
            <div key={`${e.tipo}-${e.inicio}`} className="hmi-alarme-item">
              <span>{fmtDT(e.inicio)}</span>
              <span className={e.fim ? "" : "hmi-em-curso"}>{e.fim ? fmtDur(e.duracao_s) : "em andamento"}</span>
            </div>
          ))}
        </div>
      )}
      <button type="button" className="hmi-link" onClick={onHistorico}>Histórico completo →</button>
    </div>
  );
}

export default function Alarmes({ atual, alarmes, onHistorico }) {
  const ev = alarmes || [];
  return (
    <div className="hmi-alarmes">
      <Painel tipo="aviso" ativo={!!atual?.aviso} eventos={ev} onHistorico={onHistorico} />
      <Painel tipo="parada" ativo={!!atual?.parada} eventos={ev} onHistorico={onHistorico} />
    </div>
  );
}
