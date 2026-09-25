// Primitivas de geometria — deixam os modelos das máquinas legíveis.
import { RoundedBox } from "@react-three/drei";

const ROT = { x: [0, 0, Math.PI / 2], y: [0, 0, 0], z: [Math.PI / 2, 0, 0] };

/** Cilindro com o eixo alinhado em x | y | z. `rb` = raio da base (cone se ≠ r). */
export function Cyl({ r, rb, h, axis = "y", pos = [0, 0, 0], mat, seg = 40, open = false,
                      thetaStart = 0, thetaLength = Math.PI * 2, rot, ...rest }) {
  return (
    <mesh position={pos} rotation={rot || ROT[axis]} material={mat} {...rest}>
      <cylinderGeometry args={[r, rb ?? r, h, seg, 1, open, thetaStart, thetaLength]} />
    </mesh>
  );
}

/** Caixa com cantos levemente arredondados (parece usinada, não "de blocos"). */
export function Box({ size, pos = [0, 0, 0], mat, radius = 0.04, rot, ...rest }) {
  return (
    <RoundedBox args={size} radius={radius} smoothness={3} position={pos} rotation={rot} material={mat} {...rest} />
  );
}
