// Barril (canhão) sobre os berços. As 18 zonas de aquecimento são peças separadas (Zone.jsx).
import { Box, Cyl } from "../../../core/prims";
import { M } from "../materials";
import { X0, X1, YB, RB, SLAB_TOP } from "../geometry";

const CX = (X0 + X1) / 2;
const LEN = X1 - X0 + 0.6;

export default function Barrel() {
  const apoios = [X0 + 1.1, CX, X1 - 0.9];
  const pernaH = YB - (RB + 0.05) - SLAB_TOP;
  return (
    <group>
      <Cyl r={RB} h={LEN} axis="x" pos={[CX, YB, 0]} mat={M.steelDk} seg={48} />
      {/* flanges das extremidades */}
      <Cyl r={RB + 0.09} h={0.13} axis="x" pos={[X0 - 0.22, YB, 0]} mat={M.steel} seg={40} />
      <Cyl r={RB + 0.09} h={0.13} axis="x" pos={[X1 + 0.22, YB, 0]} mat={M.steel} seg={40} />
      {apoios.map((x) => (
        <group key={x}>
          <Cyl r={RB + 0.05} h={0.55} axis="x" pos={[x, YB, 0]} mat={M.steel} seg={28}
               thetaStart={Math.PI - 0.85} thetaLength={1.7} open />
          <Box size={[0.42, pernaH, 0.42]} pos={[x, SLAB_TOP + pernaH / 2, 0]} mat={M.frame} radius={0.02} />
        </group>
      ))}
    </group>
  );
}
