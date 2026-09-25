// Registry de telas por TIPO de máquina (arquitetura schema-driven).
//
// Cada tipo de máquina pode ter sua própria forma de exibir os dados. A tela de
// detalhe (MaquinaDetalhe) mantém o cabeçalho comum e delega o CORPO ao componente
// registrado aqui conforme `tipo_maquina`. Se nenhum casar, usa-se a visão de
// produção padrão (OEE, paradas, Pareto etc.).
//
// Mapa exato, não mais regex (Fase 6): `tipo_maquina` agora vem de um catálogo no
// banco (tb_tipo_maquina, com FK garantindo integridade — ver
// api/services/queries/_core.py), não mais texto livre digitado à mão. As chaves
// aqui precisam bater com o `nome` cadastrado no catálogo.
//
// Para adicionar um novo tipo: crie o componente, registre aqui, e cadastre o
// mesmo nome em Configurações → Tipos de Máquina.
import EnsaioView from "./EnsaioView";
import FornoView from "./FornoView";
import ExtrusoraView from "./ExtrusoraView";
import ExtrusoraBausanoView from "./ExtrusoraBausanoView";

const REGISTRY = {
  "Ensaio":            EnsaioView,
  "Forno Mufla":       FornoView,
  "Extrusora":         ExtrusoraView,
  "Extrusora Bausano": ExtrusoraBausanoView,
};

/** Retorna o componente de corpo para o tipo, ou null (usa produção padrão). */
export function getMachineView(tipo) {
  return REGISTRY[tipo] || null;
}
