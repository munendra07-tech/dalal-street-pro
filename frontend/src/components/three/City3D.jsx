// The landing page's 3D market city: one tower per stock, grouped into a
// district per sector. Height = size of today's move, colour = up or down.
// Loaded lazily (React.lazy), so three.js is only downloaded when it is used.
import { useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import * as THREE from "three";
import { windowTexture } from "./windows";
import { UP, DOWN, changePct, prefersReducedMotion } from "./support";

const box = new THREE.BoxGeometry(1, 1, 1);
const edges = new THREE.EdgesGeometry(box);

// Places stocks on a 5 x 2 grid of sector districts, two columns each.
export function layoutCity(stocks) {
  const bySector = new Map();
  stocks.forEach((s, i) => {
    const k = s.sector || "Other";
    if (!bySector.has(k)) bySector.set(k, []);
    bySector.get(k).push(i);
  });
  const districts = [...bySector.entries()].sort((a, b) => b[1].length - a[1].length).slice(0, 10);
  const towers = [];
  districts.forEach(([, idxs], d) => {
    const dx = (d % 5) * 3.4 - 6.8, dz = Math.floor(d / 5) * 7 - 3.5;
    idxs.forEach((i, j) => {
      const pct = changePct(stocks[i]);
      towers.push({
        i, x: dx + (j % 2) * 1.15 - 0.57, z: dz + Math.floor(j / 2) * 1.15 - 1.7,
        h: Math.min(7, 0.5 + Math.abs(pct) * 1.5), up: pct >= 0, delay: towers.length * 0.03,
      });
    });
  });
  return towers;
}

function Tower({ t, selected, onSelect, still }) {
  const ref = useRef();
  const start = useRef(null);
  const color = t.up ? UP : DOWN;
  useFrame(({ clock }) => {
    if (!ref.current) return;
    if (start.current === null) start.current = clock.elapsedTime;
    const k = still ? 1 : Math.min(1, Math.max(0, (clock.elapsedTime - start.current - t.delay) / 0.9));
    const e = 1 - Math.pow(1 - k, 3);
    ref.current.scale.y = Math.max(0.001, e);
  });
  const map = windowTexture();
  return (
    <group position={[t.x, 0, t.z]}>
      <group ref={ref}>
        <mesh geometry={box} position={[0, t.h / 2, 0]} scale={[0.85, t.h, 0.85]}
          onPointerOver={e => { e.stopPropagation(); onSelect(t.i); document.body.style.cursor = "pointer"; }}
          onPointerOut={() => { document.body.style.cursor = ""; }}
          onClick={e => { e.stopPropagation(); onSelect(t.i); }}>
          <meshStandardMaterial color={t.up ? "#063f33" : "#45101f"} emissive={color} emissiveMap={map}
            emissiveIntensity={selected ? 1.6 : 0.9} roughness={0.35} metalness={0.4} />
        </mesh>
        <mesh position={[0, t.h + 0.01, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <planeGeometry args={[0.85, 0.85]} />
          <meshBasicMaterial color={selected ? "#ffffff" : color} toneMapped={false} />
        </mesh>
        {selected && (
          <lineSegments geometry={edges} position={[0, t.h / 2, 0]} scale={[0.9, t.h + 0.05, 0.9]}>
            <lineBasicMaterial color="#ffffff" />
          </lineSegments>
        )}
      </group>
    </group>
  );
}

// Turns the city slowly, follows the arrow buttons and drags, and moves the
// camera between the tilted view and the flat (top-down) view.
function Rig({ control, children }) {
  const group = useRef();
  const { camera, size } = useThree();
  const far = useMemo(() => new THREE.Vector3(), []);
  const tilted = useMemo(() => new THREE.Vector3(0, 14, 23), []);
  const top = useMemo(() => new THREE.Vector3(0, 24, 0.01), []);
  useFrame((_, dt) => {
    const c = control.current;
    if (!c.paused && !c.still && !c.flat && !c.dragging) c.target += dt * 0.08;
    c.angle += (c.target - c.angle) * Math.min(1, dt * 4);
    if (group.current) group.current.rotation.y = c.angle;
    // A narrow panel needs the camera further back to fit the whole city.
    const k = Math.min(1.7, Math.max(1, 1.6 / (size.width / size.height)));
    far.copy(c.flat ? top : tilted).multiplyScalar(k);
    camera.position.lerp(far, Math.min(1, dt * 3));
    camera.lookAt(0, 0.8, 0);
  });
  return <group ref={group}>{children}</group>;
}

export default function City3D({ stocks, selected, onSelect, control }) {
  const towers = useMemo(() => layoutCity(stocks), [stocks]);
  const still = prefersReducedMotion();
  const drag = useRef(null);
  useEffect(() => () => { document.body.style.cursor = ""; }, []);

  const city = (
    <>
      {towers.map(t => <Tower key={t.i} t={t} selected={selected === t.i} onSelect={onSelect} still={still} />)}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.01, 0]}>
        <planeGeometry args={[20, 16]} />
        <meshStandardMaterial color="#06101f" roughness={1} />
      </mesh>
      <gridHelper args={[20, 20, "#1e6f8f", "#123049"]} position={[0, 0.005, 0]} />
    </>
  );

  return (
    <Canvas
      dpr={[1, 1.75]} camera={{ position: [0, 14, 23], fov: 38 }} gl={{ antialias: true, alpha: true }}
      onCreated={({ scene }) => { scene.fog = new THREE.Fog("#04060d", 30, 70); }}
      onPointerDown={e => { drag.current = e.clientX; control.current.dragging = true; }}
      onPointerMove={e => {
        if (drag.current === null) return;
        control.current.target += (e.clientX - drag.current) * 0.008;
        drag.current = e.clientX;
      }}
      onPointerUp={() => { drag.current = null; control.current.dragging = false; }}
      onPointerLeave={() => { drag.current = null; control.current.dragging = false; }}
      style={{ touchAction: "pan-y" }}
      aria-hidden="true"
    >
      <ambientLight intensity={0.35} />
      <directionalLight position={[6, 12, 8]} intensity={1.1} />
      <pointLight position={[0, 6, 0]} color="#22d3ee" intensity={30} distance={22} />
      <Rig control={control}>{city}</Rig>
    </Canvas>
  );
}
