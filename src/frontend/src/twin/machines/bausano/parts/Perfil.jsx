// Perfil extrudado: nasce grudado na face da matriz e cresce ao entrar em produção;
// listras correm ao longo dele e os rolos da mesa (eixo em z) giram no sentido que leva o
// perfil para +x enquanto produz.
import { useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Box, Cyl } from "../../../core/prims";
import { useFrameCtx } from "../../../core/context";
import { damp } from "../../../core/frame";
import { M, TEX_LISTRAS, LISTRAS_LEN } from "../materials";
import { DIE_FACE_X, YB } from "../geometry";

const LEN = LISTRAS_LEN;
const ROLOS = Array.from({ length: 5 }, (_, k) => DIE_FACE_X + 0.7 + k * 0.85);

const deslizarListras = (d) => { TEX_LISTRAS.offset.y -= d; };

export default function Perfil() {
  const { suave } = useFrameCtx();
  const tira = useRef();
  const rolos = useRef([]);
  const cresc = useRef(0);

  useFrame((_, dt) => {
    const d = Math.min(dt, 0.1);
    const prod = !!suave.current?.produzindo;
    cresc.current = damp(cresc.current, prod ? 1 : 0, 1.3, d);
    const g = cresc.current;
    const m = tira.current;
    if (m) {
      m.visible = g > 0.004;
      m.scale.y = Math.max(g, 0.0001);
      m.position.x = DIE_FACE_X + (LEN * g) / 2;
    }
    if (prod) {
      deslizarListras(d * 0.55);
      rolos.current.forEach((r) => { if (r) r.rotation.z -= d * 2.2; });
    }
  });

  return (
    <group>
      <Cyl ref={tira} r={0.22} h={LEN} axis="x" pos={[DIE_FACE_X + LEN / 2, YB, 0]} mat={M.profile} seg={32} />
      {ROLOS.map((x, k) => (
        <group key={x} position={[x, YB - 0.36, 0]} ref={(el) => { rolos.current[k] = el; }}>
          <Cyl r={0.12} h={1.15} axis="z" mat={M.steel} seg={20} />
          <Box size={[0.22, 0.02, 0.02]} pos={[0, 0.115, 0]} mat={M.steelDk} radius={0.004} />
        </group>
      ))}
      {[0.6, -0.6].map((z) => (
        <Box key={z} size={[ROLOS[4] - ROLOS[0] + 0.6, 0.08, 0.07]} pos={[(ROLOS[0] + ROLOS[4]) / 2, YB - 0.5, z]} mat={M.frame} radius={0.01} />
      ))}
      {[ROLOS[0], ROLOS[2], ROLOS[4]].flatMap((x) =>
        [0.6, -0.6].map((z) => (
          <Box key={`${x}${z}`} size={[0.09, YB - 0.5, 0.09]} pos={[x, (YB - 0.5) / 2, z]} mat={M.frame} radius={0.01} />
        )),
      )}
    </group>
  );
}
