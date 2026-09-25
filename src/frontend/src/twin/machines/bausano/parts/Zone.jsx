// Resistência (banda de aquecimento) de UMA zona: brilha conforme a temperatura (PV).
import { useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Box, Cyl } from "../../../core/prims";
import { useFrameCtx } from "../../../core/context";
import { clamp } from "../../../core/health";
import { M } from "../materials";
import { YB, RB, zonaX, ZONA_LARG } from "../geometry";

export default function Zone({ def }) {
  const i = def.index;
  const { suave } = useFrameCtx();
  const banda = useRef();
  const x = zonaX(i);

  useFrame(() => {
    const m = banda.current?.material;
    const pv = suave.current?.zonas?.[i]?.pv;
    if (!m || pv == null) return;
    const u = clamp((pv - 40) / 200);
    m.emissive.setHSL(0.09 - 0.06 * u, 0.9, 0.1 + 0.2 * u);
    m.emissiveIntensity = u * 0.85;
  });

  return (
    <group>
      <Cyl ref={banda} r={RB + 0.14} h={ZONA_LARG} axis="x" pos={[x, YB, 0]} mat={M.band} seg={40} />
      <Cyl r={RB + 0.15} h={0.02} axis="x" pos={[x - ZONA_LARG / 2, YB, 0]} mat={M.steel} seg={40} />
      <Cyl r={RB + 0.15} h={0.02} axis="x" pos={[x + ZONA_LARG / 2, YB, 0]} mat={M.steel} seg={40} />
      <Box size={[0.13, 0.1, 0.13]} pos={[x, YB + RB + 0.17, 0]} mat={M.dark} radius={0.02} />
    </group>
  );
}
