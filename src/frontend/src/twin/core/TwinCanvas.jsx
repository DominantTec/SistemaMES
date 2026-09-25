// Palco 3D genérico: luz, ambiente, chão, pós-processamento, câmera e o loop de suavização.
// Não conhece nenhuma máquina — recebe o manifesto e renderiza as peças dele.
import { memo, useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { ContactShadows, Environment, Grid, Lightformer } from "@react-three/drei";
import { Bloom, EffectComposer, Outline, Selection, ToneMapping } from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import * as THREE from "three";
import { useTwin } from "./store";
import { FrameContext, DerivedContext, ManifestContext, useFrameCtx } from "./context";
import { smoothInto, fatorDamp } from "./frame";
import CameraRig from "./CameraRig";
import Part from "./Part";
import { viewState } from "./overlay";

const FUNDO = "#0a0f16";

function Smoother() {
  const { alvo, suave: suaveRef } = useFrameCtx();
  useFrame((_, dt) => {
    suaveRef.current = smoothInto(suaveRef.current, alvo, fatorDamp(2.4, Math.min(dt, 0.1)));
  }, -1);
  return null;
}

/** Publica câmera e tamanho do canvas p/ a camada de rótulos em DOM (ui/TagLayer). */
function ViewExport() {
  useFrame(({ camera, size }) => {
    viewState.camera = camera;
    viewState.w = size.width;
    viewState.h = size.height;
  });
  return null;
}

function Luzes() {
  return (
    <>
      <hemisphereLight args={["#d4e2ff", "#1a2230", 1.0]} />
      <directionalLight position={[8, 14, 9]} intensity={2.4} />
      <directionalLight position={[-9, 6, -7]} intensity={0.9} color="#8fb2ff" />
      <Environment resolution={256} frames={1} environmentIntensity={1.6}>
        <Lightformer form="rect" intensity={2.4} position={[0, 7, 4]} scale={[16, 6, 1]} />
        <Lightformer form="rect" intensity={1.4} position={[-9, 3, -2]} rotation-y={Math.PI / 2} scale={[10, 4, 1]} color="#8db4ff" />
        <Lightformer form="rect" intensity={1.1} position={[9, 2.5, 4]} rotation-y={-Math.PI / 2} scale={[10, 4, 1]} color="#ffd9b0" />
        <Lightformer form="ring" intensity={1.6} position={[0, 4, -9]} scale={6} color="#ffffff" />
      </Environment>
    </>
  );
}

function Chao() {
  return (
    <>
      <mesh rotation-x={-Math.PI / 2} position={[0, -0.005, 0]} receiveShadow>
        <circleGeometry args={[60, 64]} />
        <meshStandardMaterial color="#131b27" metalness={0.15} roughness={0.85} />
      </mesh>
      <Grid position={[0, 0.002, 0]} args={[80, 80]} cellSize={0.5} cellThickness={0.5} cellColor="#233044"
            sectionSize={2.5} sectionThickness={1} sectionColor="#30435c" fadeDistance={38} fadeStrength={1.6}
            infiniteGrid />
      <ContactShadows position={[0, 0.01, 0]} scale={32} blur={2.6} opacity={0.6} far={5} resolution={1024} frames={1} />
    </>
  );
}

function TwinCanvas({ manifest, frame, derived }) {
  const suave = useRef(undefined);
  const ctx = useMemo(() => ({ alvo: frame, suave }), [frame]);
  const clear = useTwin((s) => s.clearSelection);
  const parts = manifest.parts;

  return (
    <Canvas
      dpr={[1, 2]}
      camera={{ fov: 38, near: 0.1, far: 220, position: manifest.home.pos }}
      gl={{ antialias: false, toneMapping: THREE.NoToneMapping, powerPreference: "high-performance" }}
      onPointerMissed={(e) => { if (e.delta > 5) return; clear(); }}
    >
      <color attach="background" args={[FUNDO]} />
      <fog attach="fog" args={[FUNDO, 30, 80]} />
      {/* Os contextos do DOM não atravessam o <Canvas> — reprovidos aqui dentro. */}
      <ManifestContext.Provider value={manifest}>
        <FrameContext.Provider value={ctx}>
          <DerivedContext.Provider value={derived}>
            <Smoother />
            <ViewExport />
            <Luzes />
            <Chao />
            <Selection>
              <EffectComposer multisampling={4} autoClear={false}>
                <Bloom mipmapBlur intensity={0.4} luminanceThreshold={0.95} luminanceSmoothing={0.15} />
                <Outline blur edgeStrength={4.5} width={1400} visibleEdgeColor={0x9fd0ff}
                         hiddenEdgeColor={0x3b6ea8} pulseSpeed={0.5} />
                <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
              </EffectComposer>
              <group position={manifest.origin || [0, 0, 0]}>
                {manifest.Static && <manifest.Static />}
                {parts.map((def) => (
                  <Part key={def.id} def={def}>
                    <def.Model def={def} />
                  </Part>
                ))}
              </group>
            </Selection>
            <CameraRig parts={parts} home={manifest.home} />
          </DerivedContext.Provider>
        </FrameContext.Provider>
      </ManifestContext.Provider>
    </Canvas>
  );
}

export default memo(TwinCanvas);
