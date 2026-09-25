// Telemetria ao vivo do twin: WebSocket próprio e leve (/api/twin/ws/{id}, 1 s — o /detail
// do PCP leva ~10 s por consulta) + carga inicial por REST. A cada mensagem o payload
// vira um frame normalizado (função `toFrame` do manifesto) e entra num histórico curto
// que alimenta as mini-tendências do inspetor.
import { useEffect, useRef, useState } from "react";
import { apiFetch, wsUrl } from "../../services/api";

const MAX_HIST = 300; // ~10 min a 2 s

export function useLiveMachine(machineId, toFrame) {
  const [estado, setEstado] = useState({ data: null, frame: null, hist: [], conectado: false, erro: null });
  const toFrameRef = useRef(toFrame);
  const vivo = useRef(true);
  const tentativas = useRef(0);
  const timer = useRef(null);
  const ws = useRef(null);
  const t0 = useRef(0);

  useEffect(() => { toFrameRef.current = toFrame; }, [toFrame]);

  useEffect(() => {
    vivo.current = true;
    t0.current = Date.now();

    const aplicar = (data, conectado) => {
      const fn = toFrameRef.current;
      const frame = fn ? fn(data) : null;
      setEstado((s) => {
        const hist = frame && conectado
          ? [...s.hist.slice(-(MAX_HIST - 1)), { t: (Date.now() - t0.current) / 1000, frame }]
          : s.hist;
        return { data, frame: frame || s.frame, hist, conectado: conectado ?? s.conectado, erro: data?.erro || null };
      });
    };

    apiFetch(`/api/twin/${machineId}/estado`)
      .then((r) => r.json())
      .then((d) => aplicar(d, false))
      .catch((e) => setEstado((s) => ({ ...s, erro: String(e) })));

    const conectar = () => {
      if (!vivo.current) return;
      const sock = new WebSocket(wsUrl(`/api/twin/ws/${machineId}`));
      ws.current = sock;
      sock.onopen = () => { tentativas.current = 0; };
      sock.onmessage = (ev) => { try { aplicar(JSON.parse(ev.data), true); } catch { /* payload inválido */ } };
      sock.onclose = () => {
        setEstado((s) => ({ ...s, conectado: false }));
        if (!vivo.current) return;
        tentativas.current += 1;
        timer.current = setTimeout(conectar, Math.min(1000 * 2 ** (tentativas.current - 1), 10000));
      };
    };
    conectar();

    return () => {
      vivo.current = false;
      if (timer.current) clearTimeout(timer.current);
      if (ws.current) ws.current.close();
    };
  }, [machineId]);

  return estado;
}
