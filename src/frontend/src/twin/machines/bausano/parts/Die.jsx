// Cabeça / matriz: incandescente conforme a temperatura, com manômetro de pressão,
// coluna de força e baliza de alarme (âmbar = aviso, vermelho piscando = parada).
import { useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Box, Cyl } from "../../../core/prims";
import { useFrameCtx } from "../../../core/context";
import { clamp } from "../../../core/health";
import { M } from "../materials";
import { HEAD_X, YB, SLAB_TOP, LIM } from "../geometry";

const GAUGE = [HEAD_X + 0.46, YB + 0.5, 0.85];
const FORCE_X = HEAD_X + 0.46, FORCE_Z = -0.85, FORCE_H = 1.0, FORCE_Y0 = SLAB_TOP + 0.05;
const POLE_H = 0.55;
const TICKS = Array.from({ length: 11 }, (_, k) => -((k / 10 - 0.5) * 4.0));

export default function Die() {
  const { suave } = useFrameCtx();
  const cabeca = useRef(); const agulha = useRef(); const barra = useRef(); const baliza = useRef();
  const fase = useRef(0);
  const pernaH = YB - 0.75 - SLAB_TOP;

  useFrame((_, dt) => {
    const f = suave.current;
    if (!f) return;
    const d = Math.min(dt, 0.1);

    const mh = cabeca.current?.material;
    if (mh) {
      const u = clamp((f.tMedia - 40) / 200);
      mh.emissive.setHSL(0.06 - 0.05 * u, 1.0, 0.1 + 0.22 * u);
      mh.emissiveIntensity = u * 0.9;
    }
    if (agulha.current) agulha.current.rotation.z = -((clamp(f.pressao / LIM.GAUGE_MAX) - 0.5) * 4.0);
    if (barra.current) {
      const fr = Math.max(0.03, clamp(f.forca / LIM.FORCA_MAX));
      barra.current.scale.y = fr;
      barra.current.position.y = FORCE_Y0 + (FORCE_H * fr) / 2;
    }

    const mb = baliza.current?.material;
    if (mb) {
      fase.current += d * (f.parada ? 8 : 4);
      const on = Math.sin(fase.current) > 0;
      if (f.parada) { mb.emissive.set(on ? "#f87171" : "#3a0d0d"); mb.emissiveIntensity = on ? 2.4 : 0.2; }
      else if (f.aviso) { mb.emissive.set("#fbbf24"); mb.emissiveIntensity = on ? 1.8 : 0.4; }
      else { mb.emissive.set("#000000"); mb.emissiveIntensity = 0; }
    }
  });

  return (
    <group>
      <Box ref={cabeca} size={[0.9, 1.5, 1.4]} pos={[HEAD_X, YB, 0]} mat={M.head} radius={0.06} />
      <Box size={[0.14, 1.72, 1.62]} pos={[HEAD_X - 0.5, YB, 0]} mat={M.steelDk} radius={0.03} />
      <Box size={[0.1, 1.0, 1.0]} pos={[HEAD_X + 0.5, YB, 0]} mat={M.dark} radius={0.03} />
      <Box size={[0.6, pernaH, 1.0]} pos={[HEAD_X, SLAB_TOP + pernaH / 2, 0]} mat={M.frame} radius={0.02} />

      {/* baliza sobre haste */}
      <Cyl r={0.045} h={POLE_H} pos={[HEAD_X, YB + 0.75 + POLE_H / 2, 0]} mat={M.dark} seg={12} />
      <mesh ref={baliza} position={[HEAD_X, YB + 0.75 + POLE_H + 0.14, 0]} material={M.beacon}>
        <sphereGeometry args={[0.16, 24, 24]} />
      </mesh>

      {/* manômetro */}
      <Box size={[0.06, 0.06, 0.2]} pos={[GAUGE[0], GAUGE[1] - 0.16, 0.76]} mat={M.dark} radius={0.01} />
      <Cyl r={0.26} h={0.06} axis="z" pos={GAUGE} mat={M.gaugeBg} seg={40} />
      {TICKS.map((a) => (
        <Box key={a} size={[0.045, 0.014, 0.012]} radius={0.002} mat={M.steel}
             pos={[GAUGE[0] + Math.cos(a) * 0.2, GAUGE[1] + Math.sin(a) * 0.2, GAUGE[2] + 0.034]} rot={[0, 0, a]} />
      ))}
      <group ref={agulha} position={[GAUGE[0], GAUGE[1], GAUGE[2] + 0.04]}>
        <Box size={[0.2, 0.024, 0.018]} pos={[0.09, 0, 0]} mat={M.needle} radius={0.004} />
      </group>

      {/* coluna de força */}
      <Box size={[0.16, FORCE_H, 0.16]} pos={[FORCE_X, FORCE_Y0 + FORCE_H / 2, FORCE_Z]} mat={M.forceBg} radius={0.02} />
      <Box ref={barra} size={[0.18, 1, 0.18]} pos={[FORCE_X, FORCE_Y0, FORCE_Z]} mat={M.force} radius={0.02} />
    </group>
  );
}
