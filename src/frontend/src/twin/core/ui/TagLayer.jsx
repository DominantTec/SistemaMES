// Rótulos flutuantes sobre a cena: selo "!" das peças em alerta e dica no hover.
// DOM único, posicionado por projeção da câmera (ver overlay.js) — sem roots React extras.
import { useEffect, useRef } from "react";
import * as THREE from "three";
import { useTwin } from "../store";
import { partAnchors, viewState } from "../overlay";

const _v = new THREE.Vector3();

export default function TagLayer({ parts, derived }) {
  const hoveredId = useTwin((s) => s.hoveredId);
  const selectedId = useTwin((s) => s.selectedId);
  const nos = useRef(new Map());

  useEffect(() => {
    let raf;
    const laco = () => {
      const cam = viewState.camera;
      for (const [id, el] of nos.current) {
        const a = partAnchors.get(id);
        if (!a || !cam) { el.style.visibility = "hidden"; continue; }
        _v.copy(a.local);
        a.obj.localToWorld(_v).project(cam);
        const visivel = _v.z > -1 && _v.z < 1;
        el.style.visibility = visivel ? "visible" : "hidden";
        if (visivel) {
          el.style.transform = `translate(${(_v.x * 0.5 + 0.5) * viewState.w}px, ${(-_v.y * 0.5 + 0.5) * viewState.h}px) translate(-50%, -100%)`;
        }
      }
      raf = requestAnimationFrame(laco);
    };
    raf = requestAnimationFrame(laco);
    return () => cancelAnimationFrame(raf);
  }, []);

  const tags = parts.filter((p) => {
    const i = derived[p.id];
    if (!i || i.visible === false) return false;
    const alerta = i.status && i.status !== "ok";
    return alerta || (hoveredId === p.id && selectedId !== p.id && p.selectable !== false);
  });

  return (
    <div className="tw-taglayer" aria-hidden="true">
      {tags.map((p) => {
        const i = derived[p.id];
        const alerta = i.status && i.status !== "ok";
        const dica = hoveredId === p.id && selectedId !== p.id && p.selectable !== false;
        const m = i.metrics?.[0];
        return (
          <div key={p.id} className="tw-tagpos"
               ref={(el) => { if (el) nos.current.set(p.id, el); else nos.current.delete(p.id); }}>
            <div className="tw-tag">
              {alerta && <span className={`tw-badge tw-${i.status}`}>!</span>}
              {dica && (
                <span className="tw-tip">
                  <b>{p.label}</b>
                  {m && <em>{m.valor}{m.un ? ` ${m.un}` : ""}</em>}
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
