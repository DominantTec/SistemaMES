// Geometria e limites da Extrusora Bausano (unidades ≈ metros do modelo).
// A máquina corre ao longo do eixo X: motores → caixa de engrenagens → canhão (18 zonas) → cabeça.
export const YB = 2.3;                 // altura do eixo do canhão
export const X0 = -1.0, X1 = 8.2;      // início/fim do barril
export const RB = 0.55;                // raio do barril
export const NZ = 18;
export const MAX_MOTORES = 4;
export const SLAB_TOP = 0.35;          // topo da bancada

export const HEAD_X = X1 + 0.55;
export const GX = X0 - 1.75;           // centro da caixa de engrenagens
export const MOTOR_GX = GX - 1.75;     // âncora dos motores
export const SLAB_X0 = MOTOR_GX - 1.9;
export const SLAB_X1 = HEAD_X + 1.0;
export const DIE_FACE_X = HEAD_X + 0.45;
export const ORIGEM = [-(SLAB_X0 + SLAB_X1) / 2, 0, 0];   // centraliza a máquina na cena

export const motorZ = (i) => (i - (MAX_MOTORES - 1) / 2) * 0.95;
export const zonaX = (i) => X0 + 0.9 + (X1 - X0 - 1.6) * (i / (NZ - 1));
export const ZONA_LARG = ((X1 - X0 - 1.6) / NZ) * 0.82;

// Limites de operação (mesmos do mock/CLP — ver mock_clp_bausano.py)
export const LIM = {
  I_NOM: 150,            // A por motor (placa)
  PRESSAO_PARADA: 205,   // bar — acima disso o CLP trava a máquina
  PRESSAO_ATENCAO: 185,  // ≈90% do limite (mesmo critério do otimizador do backend)
  ZONA_AVISO: 12,        // °C acima do SP → alarme de aviso do CLP
  ZONA_FALHA: 20,
  RPM_NOM: 45,
  GAUGE_MAX: 220,
  FORCA_MAX: 500,
};
