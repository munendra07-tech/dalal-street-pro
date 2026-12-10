import * as THREE from "three";

// A small canvas texture of lit window rows, shared by every tower.
let cached = null;
export function windowTexture() {
  if (cached) return cached;
  const c = document.createElement("canvas");
  c.width = 64; c.height = 128;
  const g = c.getContext("2d");
  g.fillStyle = "#000";
  g.fillRect(0, 0, 64, 128);
  for (let y = 4; y < 128; y += 8) {
    for (let x = 4; x < 64; x += 12) {
      const lit = Math.random() > 0.35;
      g.fillStyle = lit ? `rgba(255,255,255,${0.35 + Math.random() * 0.45})` : "rgba(255,255,255,0.06)";
      g.fillRect(x, y, 7, 4);
    }
  }
  cached = new THREE.CanvasTexture(c);
  cached.wrapS = cached.wrapT = THREE.RepeatWrapping;
  cached.colorSpace = THREE.SRGBColorSpace;
  return cached;
}
