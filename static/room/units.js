/**
 * Length units shown on the page: cm (default) or m. Only the display changes: every file and API
 * keeps cm. The choice is kept in this browser and shared by everything that shows a length.
 */
const KEY = 'mccUnits';
const listeners = new Set();

const read = () => { try { return localStorage.getItem(KEY) === 'm' ? 'm' : 'cm'; } catch { return 'cm'; } };
let current = read();

export const getUnits = () => current;

export function setUnits(units) {
  current = units === 'm' ? 'm' : 'cm';
  try { localStorage.setItem(KEY, current); } catch { /* private mode */ }
  listeners.forEach((fn) => fn(current));
}

export function onUnits(fn) { listeners.add(fn); }

/** A length typed in the page's units -> cm, and back (for input fields) */
export const toCm = (v) => (current === 'm' ? v * 100 : v);
export const fromCm = (cm) => (current === 'm' ? Math.round(cm) / 100 : Math.round(cm * 10) / 10);

/** 452 -> "452 cm" or "4.52 m" */
const number = (cm) => (current === 'm' ? (cm / 100).toFixed(2) : String(Math.round(cm * 10) / 10));
export const length = (cm) => `${number(cm)} ${current}`;

/** 32, 305 -> "32 – 305 cm" or "0.32 – 3.05 m" */
export const lengthRange = (a, b) => `${number(a)} – ${number(b)} ${current}`;

/** {x, y, z} in cm -> "(32, 452, 71) cm" or "(0.32, 4.52, 0.71) m" */
export function triple(p) {
  return `(${number(p.x)}, ${number(p.y)}, ${number(p.z)}) ${current}`;
}
