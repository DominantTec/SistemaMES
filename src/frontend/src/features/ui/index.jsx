import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import "./ui.css";

export function Page({ titulo, sub, acoes, children }) {
  return (
    <div className="pg">
      <div className="pg-head">
        <div>
          <h1>{titulo}</h1>
          {sub && <div className="pg-sub">{sub}</div>}
        </div>
        {acoes && <div className="pg-actions">{acoes}</div>}
      </div>
      {children}
    </div>
  );
}

export function Card({ titulo, acoes, children, style }) {
  return (
    <div className="card" style={style}>
      {(titulo || acoes) && <div className="card-title"><span>{titulo}</span><span>{acoes}</span></div>}
      {children}
    </div>
  );
}

export function Kpi({ rotulo, valor, sub, tom }) {
  return (
    <div className={"kpi" + (tom ? " " + tom : "")}>
      <div className="kpi-l">{rotulo}</div>
      <div className="kpi-v">{valor}</div>
      {sub && <div className="kpi-s">{sub}</div>}
    </div>
  );
}

export function Badge({ tom = "", children }) {
  return <span className={"badge " + tom}>{children}</span>;
}

// Mapa status → tom, para as máquinas de estado dos documentos.
const TONS = {
  rascunho: "mute", planejada: "mute", proposta: "info", sugerida: "info",
  aprovado: "info", enviado: "info", firme: "info", liberada: "info", em_producao: "info", em_execucao: "info", parcial: "warn",
  atendido: "ok", recebido: "ok", encerrada: "ok", executada: "ok", convertida: "ok", concluida: "ok",
  cancelado: "bad", cancelada: "bad", rejeitada: "bad", falhou: "bad", descartada: "mute", expirada: "mute",
  baixo: "ok", medio: "warn", alto: "bad",
};
export function StatusBadge({ status }) {
  return <Badge tom={TONS[status] || ""}>{String(status).replace(/_/g, " ")}</Badge>;
}

export function Tabs({ abas, ativa, onChange }) {
  return (
    <div className="tabs">
      {abas.map((a) => (
        <button key={a.id} className={"tab" + (ativa === a.id ? " active" : "")} onClick={() => onChange(a.id)}>{a.rotulo}</button>
      ))}
    </div>
  );
}

export function Modal({ titulo, onClose, children, largo, rodape }) {
  useEffect(() => {
    const h = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={"modal" + (largo ? " wide" : "")} role="dialog" aria-modal="true" aria-label={titulo}>
        <h2>{titulo}</h2>
        {children}
        {rodape && <div className="modal-foot">{rodape}</div>}
      </div>
    </div>
  );
}

export function Field({ rotulo, children }) {
  return <label className="field"><span>{rotulo}</span>{children}</label>;
}

export function Vazio({ children = "Nada por aqui ainda." }) {
  return <div className="empty">{children}</div>;
}

export function Carregando({ loading, error, children }) {
  if (error) return <div className="err">{error}</div>;
  if (loading) return <div className="empty">Carregando…</div>;
  return children;
}

// ── toast global ──────────────────────────────────────────────────────────────
const ToastCtx = createContext(() => {});
export function ToastProvider({ children }) {
  const [t, setT] = useState(null);
  const timer = useRef(null);
  const mostrar = useCallback((msg, ruim = false) => {
    setT({ msg, ruim });
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setT(null), ruim ? 6000 : 3500);
  }, []);
  return (
    <ToastCtx.Provider value={mostrar}>
      {children}
      {t && <div className={"toast" + (t.ruim ? " bad" : "")} role="status">{t.msg}</div>}
    </ToastCtx.Provider>
  );
}
// eslint-disable-next-line react-refresh/only-export-components
export const useToast = () => useContext(ToastCtx);

// Executa uma ação assíncrona com toast de sucesso/erro; devolve true se deu certo.
// eslint-disable-next-line react-refresh/only-export-components
export function useAcao() {
  const toast = useToast();
  const [ocupado, setOcupado] = useState(false);
  const rodar = useCallback(async (fn, msgOk) => {
    setOcupado(true);
    try {
      const r = await fn();
      if (msgOk) toast(typeof msgOk === "function" ? msgOk(r) : msgOk);
      return true;
    } catch (e) {
      toast(e.message || "Erro inesperado", true);
      return false;
    } finally {
      setOcupado(false);
    }
  }, [toast]);
  return { rodar, ocupado };
}

// Campo de busca com debounce — evita uma requisição por tecla.
// eslint-disable-next-line react-refresh/only-export-components
export function useDebounced(valor, ms = 300) {
  const [v, setV] = useState(valor);
  useEffect(() => { const t = setTimeout(() => setV(valor), ms); return () => clearTimeout(t); }, [valor, ms]);
  return v;
}
