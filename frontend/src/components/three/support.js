// Decides whether the real 3D scenes run, or the flat 2D versions instead.
// 3D needs WebGL and a wide enough screen; phones get the 2D versions,
// which are lighter on battery and easier to read on a small screen.

export const MIN_3D_WIDTH = 760;

let webglOk = null;
export function hasWebGL() {
  if (webglOk !== null) return webglOk;
  try {
    const c = document.createElement("canvas");
    webglOk = !!(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
  } catch {
    webglOk = false;
  }
  return webglOk;
}

export function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

export function canUse3D() {
  return typeof window !== "undefined" && window.innerWidth >= MIN_3D_WIDTH && hasWebGL();
}

export const UP = "#2af5b0";
export const DOWN = "#ff5c7a";

// Percentage change today, or 0 when the prices are missing.
export function changePct(s) {
  const p = parseFloat(s.current_price), c = parseFloat(s.prev_close);
  return p && c ? ((p - c) / c) * 100 : 0;
}
