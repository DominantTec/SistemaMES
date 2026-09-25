// Materiais compartilhados da Bausano. O <Part> clona por malha, então o compartilhamento
// aqui é seguro (o esmaecimento de uma peça não afeta as outras).
import * as THREE from "three";

const std = (color, metalness, roughness, extra = {}) =>
  new THREE.MeshStandardMaterial({ color, metalness, roughness, ...extra });

export const M = {
  steel:   std("#d2dae5", 0.85, 0.25),
  steelDk: std("#8593a6", 0.7, 0.38),
  dark:    std("#3d4756", 0.6, 0.45),
  frame:   std("#3a4658", 0.35, 0.6),
  paint:   std("#1f63d6", 0.55, 0.3, { side: THREE.DoubleSide }),
  paintDk: std("#183f86", 0.55, 0.34, { side: THREE.DoubleSide }),
  copper:  std("#cf7a34", 1.0, 0.28),
  rotor:   std("#8b96a6", 0.9, 0.3),
  head:    std("#9aa5b6", 0.65, 0.36, { emissive: "#000000" }),
  band:    std("#7b8494", 0.5, 0.45, { emissive: "#000000" }),
  profile: std("#e9edf2", 0.1, 0.5),
  hazard:  std("#f7c948", 0.2, 0.6),
  glass:   std("#9fb4cc", 0.4, 0.15, { transparent: true, opacity: 0.32, side: THREE.DoubleSide, depthWrite: false }),
  pellet:  std("#f4efe2", 0.05, 0.7),
  gaugeBg: std("#10151c", 0.3, 0.6),
  needle:  std("#f87171", 0.2, 0.5, { emissive: "#7a1b1b", emissiveIntensity: 0.8 }),
  forceBg: std("#10151c", 0.3, 0.6),
  force:   std("#8b5cf6", 0.3, 0.4, { emissive: "#3b1c8a", emissiveIntensity: 0.7 }),
  beacon:  std("#2b2f36", 0.2, 0.4, { emissive: "#000000" }),
};

// Listras que correm pelo perfil extrudado (offset animado em Perfil.jsx).
export const LISTRAS_LEN = 4.4;
export const TEX_LISTRAS = (() => {
  const c = document.createElement("canvas");
  c.width = 4; c.height = 64;
  const g = c.getContext("2d");
  for (let y = 0; y < 64; y++) {
    g.fillStyle = Math.floor(y / 8) % 2 === 0 ? "#f2f5f9" : "#d3d9e2";
    g.fillRect(0, y, 4, 1);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(1, LISTRAS_LEN * 1.6);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
})();
M.profile.map = TEX_LISTRAS;
