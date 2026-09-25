// Caixa de engrenagens comum + acoplamento até o barril. Selecionada: a tampa sobe e os
// pinhões (um por motor) aparecem girando.
import { useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Box, Cyl } from "../../../core/prims";
import { useFrameCtx } from "../../../core/context";
import { useTwin } from "../../../core/store";
import { damp } from "../../../core/frame";
import { M } from "../materials";
import { GX, YB, SLAB_TOP, X0, motorZ, MAX_MOTORES } from "../geometry";

const ACOPL_X = X0 - 0.775;
const BARRAS = Array.from({ length: 8 }, (_, k) => (k / 8) * Math.PI * 2);

export default function Gearbox({ def }) {
  const { suave } = useFrameCtx();
  const selecionado = useTwin((s) => s.selectedId === def.id);
  const abrir = useRef(0);
  const ang = useRef(0);
  const tampa = useRef(); const acopl = useRef();
  const pinhoes = useRef([]);
  const pernaH = YB - 0.65 - SLAB_TOP;

  useFrame((_, dt) => {
    const d = Math.min(dt, 0.1);
    abrir.current = damp(abrir.current, selecionado ? 1 : 0, 4, d);
    if (tampa.current) tampa.current.position.y = 0.5 + 1.15 * abrir.current;

    const ms = suave.current?.motores || [];
    const rpm = ms.reduce((s, m) => s + (m?.rpm || 0), 0) / Math.max(1, ms.filter((m) => m?.rpm > 1).length);
    ang.current += ((rpm || 0) / 60) * Math.PI * 2 * d * 0.9;
    if (acopl.current) acopl.current.rotation.x = ang.current;
    pinhoes.current.forEach((p, k) => { if (p) p.rotation.x = ang.current * (k % 2 ? -1.3 : 1.3); });
  });

  return (
    <group>
      {/* tanque da caixa */}
      <group position={[GX, YB, 0]}>
        <Box size={[1.0, 0.1, 3.7]} pos={[0, -0.6, 0]} mat={M.paintDk} radius={0.03} />
        <Box size={[1.0, 1.0, 0.09]} pos={[0, -0.1, 1.805]} mat={M.paintDk} radius={0.02} />
        <Box size={[1.0, 1.0, 0.09]} pos={[0, -0.1, -1.805]} mat={M.paintDk} radius={0.02} />
        <Box size={[0.09, 1.0, 3.52]} pos={[0.455, -0.1, 0]} mat={M.paintDk} radius={0.02} />
        <Box size={[0.09, 1.0, 3.52]} pos={[-0.455, -0.1, 0]} mat={M.paintDk} radius={0.02} />

        {/* tampa */}
        <group ref={tampa} position={[0, 0.5, 0]}>
          <Box size={[1.0, 0.3, 3.7]} mat={M.paint} radius={0.05} />
          <Cyl r={0.09} h={0.22} pos={[0.1, 0.24, 1.2]} mat={M.steel} seg={16} />
          <Cyl r={0.16} h={0.03} pos={[0.1, 0.36, 1.2]} mat={M.steelDk} seg={16} />
        </group>

        {/* pinhões — um por motor */}
        {Array.from({ length: MAX_MOTORES }, (_, k) => (
          <group key={k} position={[-0.18, 0, motorZ(k)]} ref={(el) => { pinhoes.current[k] = el; }}>
            <Cyl r={0.3} h={0.26} axis="x" mat={M.steel} seg={14} />
            <Cyl r={0.12} h={0.34} axis="x" mat={M.steelDk} seg={16} />
          </group>
        ))}
        <Cyl r={0.14} h={0.9} axis="x" pos={[0.3, 0, 0]} mat={M.steel} seg={20} />
      </group>

      {/* pernas */}
      {[1.25, -1.25].map((z) => (
        <Box key={z} size={[0.5, pernaH, 0.5]} pos={[GX, SLAB_TOP + pernaH / 2, z]} mat={M.frame} radius={0.02} />
      ))}

      {/* acoplamento gira com o eixo */}
      <group ref={acopl} position={[ACOPL_X, YB, 0]}>
        <Cyl r={0.32} h={0.95} axis="x" mat={M.steel} seg={28} />
        {BARRAS.map((a) => (
          <Box key={a} size={[0.85, 0.05, 0.05]} radius={0.005} mat={M.steelDk}
               pos={[0, Math.cos(a) * 0.3, Math.sin(a) * 0.3]} rot={[a, 0, 0]} />
        ))}
      </group>
    </group>
  );
}
