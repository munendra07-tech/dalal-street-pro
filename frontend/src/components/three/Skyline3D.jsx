// The dashboard's portfolio skyline: one building per holding.
// Height = current value, colour = profit (green) or loss (red). Loaded lazily.
import { useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { windowTexture } from "./windows";
import { UP, DOWN, prefersReducedMotion } from "./support";

const box = new THREE.BoxGeometry(1, 1, 1);
const edges = new THREE.EdgesGeometry(box);

function Building({ b, selected, onSelect, still }) {
  const ref = useRef();
  const t0 = useRef(null);
  useFrame(({ clock }) => {
    if (t0.current === null) t0.current = clock.elapsedTime;
    const k = still ? 1 : Math.min(1, Math.max(0, (clock.elapsedTime - t0.current - b.delay) / 0.9));
    if (ref.current) ref.current.scale.y = Math.max(0.001, 1 - Math.pow(1 - k, 3));
  });
  const color = b.up ? UP : DOWN;
  return (
    <group position={[b.x, 0, b.z]} ref={ref}>
      <mesh geometry={box} position={[0, b.h / 2, 0]} scale={[1, b.h, 1]}
        onPointerOver={e => { e.stopPropagation(); onSelect(b.i); }} onClick={e => { e.stopPropagation(); onSelect(b.i); }}>
        <meshStandardMaterial color={b.up ? "#063f33" : "#45101f"} emissive={color} emissiveMap={windowTexture()}
          emissiveIntensity={selected ? 1.6 : 0.9} roughness={0.35} metalness={0.4} />
      </mesh>
      <mesh position={[0, b.h + 0.01, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[1, 1]} />
        <meshBasicMaterial color={selected ? "#ffffff" : color} toneMapped={false} />
      </mesh>
      {selected && (
        <lineSegments geometry={edges} position={[0, b.h / 2, 0]} scale={[1.06, b.h + 0.05, 1.06]}>
          <lineBasicMaterial color="#ffffff" />
        </lineSegments>
      )}
    </group>
  );
}

function Turn({ children, still }) {
  const g = useRef();
  useFrame((_, dt) => { if (g.current && !still) g.current.rotation.y += dt * 0.12; });
  return <group ref={g} rotation={[0, 0.6, 0]}>{children}</group>;
}

export default function Skyline3D({ holdings, selected, onSelect }) {
  const still = prefersReducedMotion();
  const buildings = useMemo(() => {
    const max = Math.max(...holdings.map(h => h.value), 1);
    const cols = Math.min(4, holdings.length), rows = Math.ceil(holdings.length / cols);
    return holdings.map((h, i) => ({
      i, h: 0.3 + (h.value / max) * 2.2, up: h.pnl >= 0, delay: i * 0.08,
      x: (i % cols - (cols - 1) / 2) * 1.6, z: (Math.floor(i / cols) - (rows - 1) / 2) * 1.6,
    }));
  }, [holdings]);
  return (
    <Canvas dpr={[1, 1.75]} camera={{ position: [0, 4.6, 9.5], fov: 30 }} gl={{ antialias: true, alpha: true }}
      onCreated={({ camera }) => camera.lookAt(0, 0.9, 0)} aria-hidden="true">
      <ambientLight intensity={0.4} />
      <directionalLight position={[5, 10, 6]} intensity={1.1} />
      <pointLight position={[0, 5, 0]} color="#22d3ee" intensity={18} distance={14} />
      <Turn still={still}>
        {buildings.map(b => <Building key={b.i} b={b} selected={selected === b.i} onSelect={onSelect} still={still} />)}
        <gridHelper args={[8, 8, "#1e6f8f", "#123049"]} />
      </Turn>
    </Canvas>
  );
}
