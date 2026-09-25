// Registry de twins por TIPO de máquina — mesmo espírito de pages/machineViews/registry.js.
// As chaves precisam bater com o `nome` cadastrado em Configurações → Tipos de Máquina.
// Para criar o twin de outra máquina: escreva um manifesto (ver machines/bausano/manifest.jsx)
// e registre aqui.
import bausano from "./bausano/manifest";

const REGISTRY = {
  "Extrusora Bausano": bausano,
};

export function getTwinManifest(tipo) {
  return REGISTRY[tipo] || null;
}

export const temTwin = (tipo) => !!REGISTRY[tipo];
