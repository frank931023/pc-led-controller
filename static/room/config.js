/**
 * Acoustic test room: scene configuration (assembly layer)
 *
 * This file holds **no numbers** of its own; it only merges two sources:
 *
 *     spec.js   ⭐ dimensions: change sizes here
 *     look.js      colours / materials / lights / camera: change the look here
 *              ↓
 *     CONFIG       read by builders.js and main.js
 *
 * Why two files: the dimensions get checked against the real room and people ask "where does this 0.42
 * come from?", so they need to be readable on their own. Colours don't. Mixed together, changing a size
 * means hunting for 0.42 among a pile of 0x9aa3ad, which is easy to get wrong.
 */

import { SPEC } from './spec.js';
import { LOOK } from './look.js';

const isPlain = (v) => v && typeof v === 'object' && !Array.isArray(v);

/** Deep merge: objects with the same key merge recursively, everything else is overwritten (arrays replaced whole) */
function merge(base, over) {
  const out = { ...base };
  for (const k of Object.keys(over)) {
    out[k] = isPlain(over[k]) && isPlain(base[k]) ? merge(base[k], over[k]) : over[k];
  }
  return out;
}

export const CONFIG = merge(SPEC, LOOK);

export const clamp = (v, min, max) => Math.min(max, Math.max(min, v));

// Also export the two originals in case one is needed alone (e.g. exporting just the spec)
export { SPEC, LOOK };
