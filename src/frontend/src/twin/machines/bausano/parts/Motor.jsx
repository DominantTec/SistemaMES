// Motor de acionamento (1..4). Ao ser selecionado, a carcaça superior se abre e a tampa do
// ventilador desliza para trás, revelando estator, enrolamentos de cobre e rotor girando.
import { useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Box, Cyl } from "../../../core/prims";
import { useFrameCtx } from "../../../core/context";
import { useTwin } from "../../../core/store";
import { damp } from "../../../core/frame";
import { M } from "../materials";
import { MOTOR_GX, YB, SLAB_TOP, motorZ } from "../geometry";

const FINS = Array.from({ length: 8 }, (_, j) => -0.5 + j * 0.145);
const BARRAS = Array.from({ length: 10 }, (_, k) => (k / 10) * Math.PI * 2);
const PAS = Array.from({ length: 6 }, (_, k) => (k / 6) * Math.PI * 2);

function Casco({ metade }) {
  const ts = metade === "up" ? 0 : Math.PI;
  return (
    <>
      <Cyl r={0.36} h={1.15} axis="x" mat={M.paint} thetaStart={ts} thetaLength={Math.PI} seg={32} />
      {FINS.map((x) => (
        <Cyl key={x} r={0.385} h={0.035} axis="x" pos={[x, 0, 0]} mat={M.paintDk}
             thetaStart={ts} thetaLength={Math.PI} seg={32} />
      ))}
    </>
  );
}

export default function Motor({ def }) {
  const i = def.index;
  const { suave } = useFrameCtx();
  const selecionado = useTwin((s) => s.selectedId === def.id);
  const abrir = useRef(0);
  const ang = useRef(0);
  const cima = useRef(); const capa = useRef(); const rotor = useRef(); const ventoinha = useRef();

  useFrame((_, dt) => {
    abrir.current = damp(abrir.current, selecionado ? 1 : 0, 4, Math.min(dt, 0.1));
    const o = abrir.current;
    if (cima.current) {
      cima.current.position.y = 0.95 * o;
      cima.current.rotation.z = 0.22 * o;
    }
    if (capa.current) capa.current.position.x = -0.57 - 0.7 * o;

    const rpm = suave.current?.motores?.[i]?.rpm ?? 0;
    ang.current += ((rpm / 60) * Math.PI * 2 * Math.min(dt, 0.1)) * 1.4;
    if (rotor.current) rotor.current.rotation.x = ang.current;
    if (ventoinha.current) ventoinha.current.rotation.x = ang.current * 1.2;
  });

  return (
    <group position={[MOTOR_GX, YB, motorZ(i)]}>
      {/* redutor + pé de fixação */}
      <Box size={[1.0, 1.0, 0.55]} pos={[0.65, 0, 0]} mat={M.dark} radius={0.05} />
      <Box size={[0.3, 1.53, 0.3]} pos={[0.15, -1.185, 0]} mat={M.frame} radius={0.02} />
      <Box size={[0.7, 0.05, 0.5]} pos={[-0.3, SLAB_TOP - YB + 0.025, 0]} mat={M.frame} radius={0.01} />

      {/* carcaça: metade inferior fixa, superior se abre */}
      <group position={[-0.45, 0, 0]}>
        <Casco metade="down" />
        <group ref={cima}>
          <Casco metade="up" />
          <Box size={[0.3, 0.22, 0.34]} pos={[0, 0.44, 0]} mat={M.dark} radius={0.03} />
        </group>

        {/* miolo (visível ao abrir): estator, enrolamentos, rotor */}
        <Cyl r={0.3} h={0.8} axis="x" open mat={M.steelDk} seg={32} />
        <Cyl r={0.325} h={0.11} axis="x" pos={[0.42, 0, 0]} mat={M.copper} seg={28} />
        <Cyl r={0.325} h={0.11} axis="x" pos={[-0.42, 0, 0]} mat={M.copper} seg={28} />
        <group ref={rotor}>
          <Cyl r={0.1} h={1.5} axis="x" pos={[0.05, 0, 0]} mat={M.steel} seg={20} />
          <Cyl r={0.21} h={0.8} axis="x" mat={M.rotor} seg={28} />
          {BARRAS.map((a) => (
            <Box key={a} size={[0.8, 0.04, 0.04]} radius={0.005}
                 pos={[0, Math.cos(a) * 0.205, Math.sin(a) * 0.205]} rot={[a, 0, 0]} mat={M.copper} />
          ))}
        </group>
      </group>

      {/* ventilador traseiro: a tampa desliza p/ trás ao abrir */}
      <group ref={capa} position={[-0.57, 0, 0]}>
        <Cyl r={0.33} h={0.16} axis="x" pos={[-0.45, 0, 0]} mat={M.dark} seg={28} />
      </group>
      <group ref={ventoinha} position={[-1.0, 0, 0]}>
        {PAS.map((a) => (
          <Box key={a} size={[0.04, 0.26, 0.09]} radius={0.01} mat={M.steel}
               pos={[0, Math.cos(a) * 0.14, Math.sin(a) * 0.14]} rot={[-a, 0, 0]} />
        ))}
      </group>
    </group>
  );
}
