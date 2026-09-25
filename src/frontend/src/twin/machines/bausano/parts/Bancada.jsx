// Bancada: tudo (motores, barril, cabeça) se apoia nela — nada flutua.
import { Box } from "../../../core/prims";
import { M } from "../materials";
import { SLAB_TOP, SLAB_X0, SLAB_X1 } from "../geometry";

export default function Bancada() {
  const w = SLAB_X1 - SLAB_X0, cx = (SLAB_X0 + SLAB_X1) / 2;
  return (
    <group>
      <Box size={[w, SLAB_TOP, 3.7]} pos={[cx, SLAB_TOP / 2, 0]} mat={M.frame} radius={0.04} />
      {/* faixa de segurança no perímetro frontal e traseiro */}
      {[1.86, -1.86].map((z) => (
        <Box key={z} size={[w - 0.2, 0.04, 0.03]} pos={[cx, SLAB_TOP - 0.06, z]} mat={M.hazard} radius={0.005} />
      ))}
    </group>
  );
}
