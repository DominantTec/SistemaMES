// Garganta e funil de alimentação. Em produção, grãos caem pelo funil translúcido.
import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { Box, Cyl } from "../../../core/prims";
import { useFrameCtx } from "../../../core/context";
import { M } from "../materials";
import { X0, YB, RB } from "../geometry";

const FEED_X = X0 + 1.6;
const TOPO_BARRIL = YB + RB;
const PESCOCO_H = 0.5, FUNIL_H = 0.9;
const FUNIL_TOPO = TOPO_BARRIL + PESCOCO_H + FUNIL_H;
const N = 34;

export default function Hopper() {
  const { suave } = useFrameCtx();
  const inst = useRef();
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const sementes = useMemo(
    () => Array.from({ length: N }, (_, i) => ({
      ph: i / N, ax: Math.sin(i * 12.9898) , az: Math.cos(i * 78.233), s: 0.7 + ((i * 37) % 10) / 20,
    })),
    [],
  );

  useFrame((state) => {
    const m = inst.current;
    if (!m) return;
    const prod = !!suave.current?.produzindo;
    const t = state.clock.elapsedTime;
    for (let i = 0; i < N; i++) {
      const s = sementes[i];
      const u = (t * 0.55 + s.ph) % 1;
      const y = FUNIL_TOPO - 0.05 - u * (FUNIL_TOPO - TOPO_BARRIL - 0.1);
      const r = (0.6 - 0.44 * u) * 0.85;
      dummy.position.set(FEED_X + s.ax * r, y, s.az * r);
      dummy.scale.setScalar(prod ? s.s : 0);
      dummy.updateMatrix();
      m.setMatrixAt(i, dummy.matrix);
    }
    m.instanceMatrix.needsUpdate = true;
  });

  return (
    <group>
      <Cyl r={0.28} h={PESCOCO_H} pos={[FEED_X, TOPO_BARRIL + PESCOCO_H / 2, 0]} mat={M.steel} seg={24} />
      <Cyl r={0.36} h={0.08} pos={[FEED_X, TOPO_BARRIL + 0.04, 0]} mat={M.steelDk} seg={24} />
      <mesh position={[FEED_X, TOPO_BARRIL + PESCOCO_H + FUNIL_H / 2, 0]} rotation-y={Math.PI / 4} material={M.glass}>
        <cylinderGeometry args={[0.7, 0.28, FUNIL_H, 4, 1, true]} />
      </mesh>
      <Box size={[0.66, 0.26, 0.66]} pos={[FEED_X, FUNIL_TOPO + 0.13, 0]} mat={M.dark} radius={0.03} />
      <instancedMesh ref={inst} args={[undefined, undefined, N]} material={M.pellet}>
        <sphereGeometry args={[0.045, 8, 8]} />
      </instancedMesh>
    </group>
  );
}
