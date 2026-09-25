// <Part> — o que torna cada componente da máquina desacoplado e interativo.
//
// Envolve o modelo 3D de UMA peça e dá a ele, sem que o modelo saiba:
//   • hover (contorno + rótulo) e clique (seleção → câmera voa até a peça)
//   • esmaecimento quando outra peça está selecionada
//   • vista explodida (a peça se afasta pelo vetor `def.explode`)
//   • alerta visual: halo/contorno pulsante quando warn/fault e tremor em falha (o selo "!" e a
//     dica de hover são rótulos em DOM — ver ui/TagLayer.jsx)
//
// Regras para os modelos filhos:
//   • cada malha recebe um CLONE do material no mount (materiais são compartilhados entre
//     peças nos arquivos de materiais) — por isso animações dinâmicas devem alterar
//     `ref.current.material`, nunca uma referência guardada do material original.
//   • o que não deve ser tocado (halo, etc.) leva `userData={{ __skip: true }}`.
import { useLayoutEffect, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { useCursor } from "@react-three/drei";
import { Select } from "@react-three/postprocessing";
import * as THREE from "three";
import { useTwin } from "./store";
import { useDerived, partRegistry } from "./context";
import { corStatus, pulso } from "./health";
import { partAnchors } from "./overlay";
import { damp } from "./frame";

const _box = new THREE.Box3();
const _size = new THREE.Vector3();
const _center = new THREE.Vector3();
const _boxGeo = new THREE.BoxGeometry(1, 1, 1);
const _edgesGeo = new THREE.EdgesGeometry(_boxGeo);

// Fora do componente de propósito: mutar materiais do three é o ponto do <Part>, e o lint do
// React Compiler só aceita isso em funções auxiliares (não em closures capturadas).
function aplicarOpacidade(lista, op) {
  const translucido = op < 0.995;
  for (const e of lista) {
    const antes = e.m.transparent;
    e.m.opacity = e.op * op;
    e.m.transparent = translucido || e.tr;
    e.m.depthWrite = op > 0.6 ? e.dw : false;
    if (antes !== e.m.transparent) e.m.needsUpdate = true;
  }
}

export default function Part({ def, children }) {
  const g = useRef();
  const body = useRef();   // só o modelo (sem halo/selo) — usado p/ medir e clonar materiais
  const halo = useRef();
  const edges = useRef();
  const bounds = useRef(null);
  const mats = useRef(null);
  const anim = useRef({ ex: 0, sel: 0, op: 1, aplicado: 1 });

  const info = useDerived(def.id) || { status: "ok" };
  const selecionavel = def.selectable !== false;
  const selected = useTwin((s) => s.selectedId === def.id);
  const hovered = useTwin((s) => s.hoveredId === def.id);
  const dim = useTwin((s) => s.selectedId !== null && s.selectedId !== def.id);
  useCursor(hovered && selecionavel);

  const visivel = info.visible !== false;
  const alerta = visivel && info.status && info.status !== "ok";
  const cor = corStatus(info.status);

  // Registro (câmera) + clone dos materiais (isolamento do esmaecimento por peça).
  useLayoutEffect(() => {
    const grp = g.current;
    partRegistry.set(def.id, grp);
    const lista = [];
    body.current.traverse((o) => {
      if (!o.isMesh || o.userData.__skip || !o.material || Array.isArray(o.material)) return;
      if (!o.userData.__own) {
        o.material = o.material.clone();
        o.userData.__own = true;
      }
      const m = o.material;
      lista.push({ m, op: m.opacity, tr: m.transparent, dw: m.depthWrite });
    });
    mats.current = lista;
    return () => {
      partRegistry.delete(def.id);
      partAnchors.delete(def.id);
      lista.forEach(({ m }) => m.dispose());
    };
  }, [def.id]);

  useFrame((state, dt) => {
    const grp = g.current;
    if (!grp) return;
    const a = anim.current;
    const t = state.clock.elapsedTime;

    // Mede a caixa da peça em repouso (1º quadro) — usada por halo, selo e rótulo.
    if (!bounds.current) {
      grp.updateWorldMatrix(true, true);
      _box.setFromObject(body.current);
      if (!_box.isEmpty()) {
        _box.getSize(_size);
        _box.getCenter(_center);
        const c = grp.worldToLocal(_center.clone());
        bounds.current = { c, s: _size.clone() };
        partAnchors.set(def.id, { obj: grp, local: new THREE.Vector3(c.x, c.y + _size.y / 2 + 0.28, c.z) });
      }
    }

    const { explode } = useTwin.getState();
    a.ex = damp(a.ex, explode ? 1 : 0, 3.5, dt);
    a.sel = damp(a.sel, selected ? 1 : 0, 6, dt);
    a.op = damp(a.op, dim ? 0.13 : 1, 6, dt);

    const ev = def.explode || [0, 0, 0];
    let x = ev[0] * a.ex, y = ev[1] * a.ex + 0.25 * a.sel, z = ev[2] * a.ex;
    if (info.status === "fault" && visivel) {
      x += Math.sin(t * 70) * 0.007;
      z += Math.cos(t * 63) * 0.007;
    }
    grp.position.set(x, y, z);
    grp.visible = visivel;

    // esmaecimento (só quando muda — evita recompilar shader à toa)
    if (mats.current && Math.abs(a.op - a.aplicado) > 0.002) {
      aplicarOpacidade(mats.current, a.op);
      a.aplicado = a.op;
    }

    // halo + arestas pulsantes; âncora do selo/rótulo no topo da peça
    const b = bounds.current;
    if (b) {
      const p = pulso(info.status, t);
      const k = 1.07;
      if (halo.current) {
        halo.current.position.copy(b.c);
        halo.current.scale.set(b.s.x * k, b.s.y * k, b.s.z * k);
        halo.current.material.opacity = (0.015 + 0.06 * p) * a.op;
      }
      if (edges.current) {
        edges.current.position.copy(b.c);
        edges.current.scale.set(b.s.x * k, b.s.y * k, b.s.z * k);
        edges.current.material.opacity = (0.35 + 0.65 * p) * a.op;
      }
    }
  });

  const handlers = selecionavel
    ? {
        onPointerOver: (e) => { e.stopPropagation(); useTwin.getState().hover(def.id); },
        onPointerOut: () => { if (useTwin.getState().hoveredId === def.id) useTwin.getState().hover(null); },
        onClick: (e) => { e.stopPropagation(); if (e.delta > 5) return; useTwin.getState().select(def.id); },
      }
    : {};

  return (
    <group ref={g} {...handlers}>
      <group ref={body}>
        <Select enabled={selecionavel && (hovered || selected)}>{children}</Select>
      </group>

      {alerta && (
        <>
          <mesh ref={halo} geometry={_boxGeo} userData={{ __skip: true }} raycast={() => null}>
            <meshBasicMaterial color={cor} transparent opacity={0.1} depthWrite={false}
                               blending={THREE.AdditiveBlending} />
          </mesh>
          <lineSegments ref={edges} geometry={_edgesGeo} userData={{ __skip: true }} raycast={() => null}>
            <lineBasicMaterial color={cor} transparent opacity={0.8} />
          </lineSegments>
        </>
      )}

    </group>
  );
}
