// Câmera: fácil de controlar e previsível.
//   • arrastar (esquerdo) gira · botão direito/dois dedos move · roda aproxima (ao centro da vista)
//   • clicar numa peça → voa até ela mantendo o ângulo em que você está; clique no vazio → volta
//   • setas giram, +/− aproximam; botões de vista (frente, topo, lateral) e zoom na tela
//   • o alvo fica preso à área da máquina (não dá para "se perder") e o piso não é atravessado
// A vista só é reposicionada quando a SELEÇÃO muda ou em "Reiniciar vista" — redimensionar o
// palco (abrir/fechar painéis) não mexe no ângulo que você escolheu.
import { useEffect, useRef } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import { CameraControls } from "@react-three/drei";
import * as THREE from "three";
import { useTwin } from "./store";
import { partRegistry } from "./context";
import { camApi } from "./overlay";

const _box = new THREE.Box3();
const _size = new THREE.Vector3();
const _ctr = new THREE.Vector3();
const _pos = new THREE.Vector3();
const _tgt = new THREE.Vector3();
const DIR_PADRAO = new THREE.Vector3(0.55, 0.34, 0.77).normalize();
const VOO_S = 0.6;     // suavização dos voos automáticos
const USO_S = 0.16;    // suavização ao arrastar/dar zoom (resposta rápida)

const VISTAS = {
  iso: new THREE.Vector3(0.55, 0.34, 0.77),
  frente: new THREE.Vector3(0, 0.12, 1),
  lateral: new THREE.Vector3(1, 0.16, 0.06),
  topo: new THREE.Vector3(0, 1, 0.001),
};

export default function CameraRig({ parts, home }) {
  const ref = useRef();
  const fov = useThree((s) => s.camera.fov);
  const aspect = useThree((s) => s.size.width / Math.max(1, s.size.height));
  const selectedId = useTwin((s) => s.selectedId);
  const vista = useTwin((s) => s.vista);
  // Telas estreitas (retrato): afasta a vista inicial p/ a máquina caber na largura.
  const kRef = useRef(1);
  useEffect(() => { kRef.current = Math.min(3.4, Math.max(1, 1.6 / aspect)); }, [aspect]);
  const fovRef = useRef(fov);
  useEffect(() => { fovRef.current = fov; }, [fov]);

  // Voo automático (seleção / reset)
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const voar = (px, py, pz, tx, ty, tz) => {
      c.smoothTime = VOO_S;
      c.setLookAt(px, py, pz, tx, ty, tz, true);
      setTimeout(() => { if (ref.current) ref.current.smoothTime = USO_S; }, VOO_S * 1000 + 250);
    };
    if (!selectedId) {
      const t = home.target, k = kRef.current;
      voar(t[0] + (home.pos[0] - t[0]) * k, t[1] + (home.pos[1] - t[1]) * k, t[2] + (home.pos[2] - t[2]) * k, t[0], t[1], t[2]);
      return;
    }
    const obj = partRegistry.get(selectedId);
    if (!obj) return;
    const def = parts.find((p) => p.id === selectedId);
    let alvo, dist;
    if (def?.focus) {
      alvo = new THREE.Vector3(...def.focus.target);
      dist = def.focus.dist;
    } else {
      obj.updateWorldMatrix(true, true);
      _box.setFromObject(obj);
      _box.getCenter(_ctr);
      _box.getSize(_size);
      alvo = _ctr.clone();
      dist = Math.max((_size.length() / 2 / Math.sin((fovRef.current * Math.PI) / 360)) * 1.25 * (def?.focusScale ?? 1), 2.6);
    }
    alvo.y += 0.25 + (def?.focusLift ?? 0); // acompanha o "levantar" da peça selecionada

    // mantém o ângulo atual do usuário (só evita ficar rasante ou de cabeça para baixo)
    c.getPosition(_pos); c.getTarget(_tgt);
    const dir = _pos.sub(_tgt);
    if (dir.lengthSq() < 1e-6) dir.copy(DIR_PADRAO);
    dir.normalize();
    dir.y = Math.min(0.75, Math.max(0.18, dir.y));
    dir.normalize();
    const pos = alvo.clone().addScaledVector(dir, dist);
    voar(pos.x, pos.y, pos.z, alvo.x, alvo.y, alvo.z);
  }, [selectedId, vista, parts, home]);

  // API para os botões da interface e atalhos de teclado
  useEffect(() => {
    const c = ref.current;
    if (!c) return undefined;
    c.setBoundary(new THREE.Box3(new THREE.Vector3(-14, 0, -8), new THREE.Vector3(18, 7, 8)));
    const dist = () => { c.getPosition(_pos); c.getTarget(_tgt); return _pos.distanceTo(_tgt); };
    camApi.current = {
      zoom: (f) => c.dolly(dist() * f, true),
      vista: (nome) => {
        c.getTarget(_tgt);
        const t = home.target, k = kRef.current;
        const d = Math.hypot(home.pos[0] - t[0], home.pos[1] - t[1], home.pos[2] - t[2]) * k * (nome === "topo" ? 1.05 : 1);
        const dir = VISTAS[nome].clone().normalize();
        useTwin.getState().clearSelection();
        c.smoothTime = VOO_S;
        c.setLookAt(t[0] + dir.x * d, t[1] + dir.y * d, t[2] + dir.z * d, t[0], t[1], t[2], true);
        setTimeout(() => { if (ref.current) ref.current.smoothTime = USO_S; }, VOO_S * 1000 + 250);
      },
    };
    const onKey = (e) => {
      if (e.target instanceof HTMLElement && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
      const passo = 0.18;
      if (e.key === "ArrowLeft") c.rotate(-passo, 0, true);
      else if (e.key === "ArrowRight") c.rotate(passo, 0, true);
      else if (e.key === "ArrowUp") c.rotate(0, -passo, true);
      else if (e.key === "ArrowDown") c.rotate(0, passo, true);
      else if (e.key === "+" || e.key === "=") c.dolly(-dist() * 0.2, true);
      else if (e.key === "-") c.dolly(dist() * 0.2, true);
      else return;
      e.preventDefault();
    };
    addEventListener("keydown", onKey);
    return () => { removeEventListener("keydown", onKey); camApi.current = null; };
  }, [home]);

  useFrame((_, dt) => {
    const c = ref.current;
    const { presentation, selectedId: sel } = useTwin.getState();
    if (c && presentation && !sel) c.rotate(dt * 0.1, 0, false);
  });

  return (
    <CameraControls
      ref={ref}
      makeDefault
      minDistance={1.6}
      maxDistance={34}
      minPolarAngle={0}
      maxPolarAngle={Math.PI / 2.04}
      smoothTime={USO_S}
      draggingSmoothTime={0.07}
      azimuthRotateSpeed={0.7}
      polarRotateSpeed={0.7}
      dollySpeed={0.7}
      truckSpeed={1.2}
      dollyToCursor={false}
      boundaryEnclosesCamera={false}
      boundaryFriction={0.2}
    />
  );
}
