import { createContext, useContext } from "react";

// { alvo: frame atual (React state, muda a cada ~2 s ou ao arrastar o cursor),
//   suave: { current: frame suavizado, mutável — ler dentro de useFrame } }
export const FrameContext = createContext(null);
export const useFrameCtx = () => useContext(FrameContext);

// { [partId]: { status: 'ok'|'warn'|'fault', metrics: [...], visible?: bool, saude?: 0..100 } }
export const DerivedContext = createContext({});
export const useDerived = (id) => useContext(DerivedContext)[id];
export const useAllDerived = () => useContext(DerivedContext);

// Definição da máquina (manifesto) disponível para qualquer componente da cena/UI.
export const ManifestContext = createContext(null);
export const useManifest = () => useContext(ManifestContext);

// Registro imperativo id -> Object3D, usado pela câmera para enquadrar a peça selecionada.
export const partRegistry = new Map();
