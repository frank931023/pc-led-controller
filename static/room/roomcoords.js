/**
 * Room coordinates (cm, from GET /api/room/survey) and the 3D scene: plain functions, no three.js,
 * so they can be tested on their own.
 *
 * Room: origin in the floor corner on the left when you stand at the Dixie end facing the camera
 * elevator; x to the right wall, y towards the elevator, z up.
 * Scene: metres, origin in the middle of the floor, Y up, the elevator end at -Z.
 */

/** {x, y, z} room cm -> {x, y, z} scene m */
export const roomToScene = (p, room) => ({
  x: p.x / 100 - room.x / 200,
  y: p.z / 100,
  z: room.y / 200 - p.y / 100,
});

/** {x, y, z} scene m -> {x, y, z} room cm (the inverse of roomToScene) */
export const sceneToRoom = (p, room) => ({
  x: (p.x + room.x / 200) * 100,
  y: (room.y / 200 - p.z) * 100,
  z: p.y * 100,
});

/** A side wall -> the heading that faces it (as HEADINGS in mcc/room/survey.py). */
export const HEADINGS = { dixie: 0, right: 90, elevator: 180, left: 270 };

/** A cart's rotation axis (survey view), or undefined. */
const rotationAxis = (cart) => Object.values(cart?.axes || {}).find((a) => a.zero);

/** The wall a cart faces at 0° of its rotation axis (survey axis "zero"; the Dixie wall when not given). */
export const zeroWall = (cart) => rotationAxis(cart)?.zero.wall ?? 'dixie';

/** Where a cart faces at an angle of its rotation axis (Cart.heading): 0 the Dixie wall, 90 the
 *  right wall, 180 the elevator wall, 270 the left wall; its "zero" at 0°, its "plus_90" at +90°. */
export function heading(cart, degrees) {
  const a = rotationAxis(cart);
  if (!a) return degrees;
  const zero = HEADINGS[a.zero.wall];
  const sense = (HEADINGS[a.plus_90.wall] - zero + 360) % 360 === 90 ? 1 : -1;
  return zero + sense * degrees;
}

/** How much a cart at this heading faces along room axis x or y, toward its far wall: 1 straight
 *  at it, 0 across it, −1 its back to it (survey.py facing). */
export function facing(h, axis) {
  const a = (h * Math.PI) / 180;
  return axis === 'x' ? Math.sin(a) : -Math.cos(a);
}

/**
 * Where a cart's tracked point (survey cart.tracked_point: the mic ring's yellow dot, the HATS
 * mouth) is from its reference point at a heading (heading()), room cm, as in mcc/room/survey.py
 * TrackedPoint:
 *   x = distance · sin(h),   y = −distance · cos(h),   z = above
 * A cart without one: zero.
 */
export function trackedOffset(tp, h) {
  if (!tp) return { x: 0, y: 0, z: 0 };
  const d = tp.distance.value;
  return { x: d * facing(h, 'x'), y: d * facing(h, 'y'), z: tp.above.value };
}

/** Every cart a survey rule is about (a facing rule: the cart that turns, then the carts it faces). */
export const ruleCarts = (rule) => [...(rule.carts || [rule.cart]), ...(rule.toward || [])];

/** The speaker cart's offsets that stack its rows after its speaker_height: how far apart two rows
 *  are, bottom to bottom, top first (as STACK in mcc/speakers.py). */
export const SPEAKER_PITCHES = ['pitch_12_34', 'pitch_34_56', 'pitch_56_78'];

/**
 * How the speaker rows are stacked above the cart's reference point (the bottom of speakers 7 and
 * 8), room cm, as mcc/speakers.py stack_of: the bottom row's centre is half a speaker up, each row
 * above is its pitch (bottom to bottom) higher. values: {offset name: cm} to use instead of the
 * cart's (the Settings dialog while typing).
 * Returns {height, pitches (top first), rows (each row's centre, top first), top, estimated}.
 */
export function speakerStack(cart, values = {}) {
  const get = (k) => values[k] ?? cart.offsets[k]?.value ?? 0;
  const height = get('speaker_height');
  const pitches = SPEAKER_PITCHES.map(get);
  const centres = [height / 2];
  for (const p of [...pitches].reverse()) centres.push(centres[centres.length - 1] + p);
  const round = (v) => Math.round(v * 100) / 100;
  const highest = centres[centres.length - 1];
  return {
    height, pitches,
    rows: [...centres].reverse().map(round),
    top: round(highest + height / 2),
    estimated: ['speaker_height', ...SPEAKER_PITCHES].some((k) => cart.offsets[k]?.estimated),
  };
}

/** How far apart the speaker columns are, cm: as far as the slider moves the array between its left
 *  and right places (each brings one column to the middle). 0 without a slider. */
export function speakerColumns(cart) {
  const xs = choicePlaces(cart).find(([ax]) => ax === 'x')?.[1] || [];
  return xs.length > 1 ? Math.max(...xs) - Math.min(...xs) : 0;
}

/**
 * Speaker n's front centre (1 … 8), room cm, from the array's reference point p (the back of the
 * back plate, between the columns, level with the bottom of speakers 7 and 8) and the depth to the
 * speaker front: 1-2 is the top row, odd numbers the left column (nearer the left wall: the
 * slider's "left" brings it to the middle).
 */
export function speakerFront(cart, p, n, front) {
  const { rows } = speakerStack(cart);
  return { x: p.x + (n % 2 ? -1 : 1) * speakerColumns(cart) / 2, y: p.y - front, z: p.z + rows[Math.floor((n - 1) / 2)] };
}

/** An order rule's axis ids (survey rule kind "order"), the cart that must be furthest along first:
 *  each cart's axis along the rule's room axis (as Survey.order_axes). */
export const orderAxes = (survey, rule) => rule.carts
  .map((cid) => Object.values(survey.carts[cid]?.axes || {}).find((a) => a.room_axis === rule.axis)?.id)
  .filter(Boolean);

/** How far (cm) each cart of an order rule stays ahead of the next: its gap, 0 when not given (order_gap). */
export const orderGap = (rule) => rule.gap ?? 0;

/**
 * Where an axis of an order rule may go while the others stay: [low, high] room cm (null: no bound
 * on that side), from the values of its neighbours in every order rule it is in, the rule's gap
 * away from them. values: axis id -> room value now.
 */
export function orderBounds(survey, id, values) {
  let low = null, high = null;
  for (const rule of survey.rules) {
    if (rule.kind !== 'order') continue;
    const chain = orderAxes(survey, rule);
    const i = chain.indexOf(id);
    if (i < 0) continue;
    const gap = orderGap(rule);
    const before = values[chain[i - 1]], after = values[chain[i + 1]];
    if (typeof before === 'number') high = high === null ? before - gap : Math.min(high, before - gap);
    if (typeof after === 'number') low = low === null ? after + gap : Math.max(low, after + gap);
  }
  return [low, high];
}

/** A choice's option -> the default of a choice: its Home option, or the first one. */
export const choiceHome = (c) => c.home ?? Object.keys(c.options)[0];

/** The room coordinates a choice's options put the cart at: [[room axis, [values]]] (the camera slider). */
export function choicePlaces(cart) {
  const out = {};
  for (const c of Object.values(cart.choices)) {
    for (const place of Object.values(c.at || {})) {
      for (const [k, p] of Object.entries(place)) (out[k] ||= []).push(p.at);
    }
  }
  return Object.entries(out);
}

/** Where Home leaves a cart's reference point (an axis without homing: its lowest position), room cm. */
export function homePose(cart, room) {
  const pose = { x: room.x / 2, y: room.y / 2, z: 0 };
  for (const [k, f] of Object.entries(cart.fixed)) pose[k] = f.at;
  for (const a of Object.values(cart.axes)) if (a.room_axis) pose[a.room_axis] = a.home_at ?? a.at_min;
  for (const c of Object.values(cart.choices)) {
    for (const [k, p] of Object.entries(c.at?.[choiceHome(c)] || {})) pose[k] = p.at;
  }
  return pose;
}

/** room axis -> [wall at 0, wall at the room's far end] */
export const WALLS = { x: ['left', 'right'], y: ['dixie', 'elevator'], z: ['floor', 'ceiling'] };

/**
 * Where a cart's reference point can go: per room axis [low, high] in cm (low = high for an axis it
 * cannot move along), and how close it gets to each wall (`gap`: what it can never reach; null on the
 * side of a far end that is not measured). `moves`: the room axes it moves along; `open`: those whose
 * far end is not measured, so the reach goes further than shown.
 */
export function reach(cart, room) {
  const home = homePose(cart, room);
  const span = { x: [home.x, home.x], y: [home.y, home.y], z: [home.z, home.z] };
  const moves = [];
  const open = [];
  const unknownWalls = [];
  let estimated = Object.values(cart.fixed).some((f) => f.estimated);
  for (const a of Object.values(cart.axes)) {
    if (!a.room_axis) continue;                       // a rotation: it turns, the point stays
    const ends = a.at_max === null ? [a.at_min] : [a.at_min, a.at_max];
    span[a.room_axis] = [Math.min(...ends), Math.max(...ends)];
    moves.push(a.room_axis);
    if (a.at_max === null) {
      open.push(a.room_axis);
      unknownWalls.push(WALLS[a.room_axis][a.cm_per_unit > 0 ? 1 : 0]);    // the side it goes towards
    }
    if (a.estimated) estimated = true;
  }
  for (const [k, values] of choicePlaces(cart)) {
    span[k] = [Math.min(...values), Math.max(...values)];
    moves.push(k);
  }
  for (const c of Object.values(cart.choices)) {
    if (Object.values(c.at || {}).some((place) => Object.values(place).some((p) => p.estimated))) estimated = true;
  }
  const gap = {};
  for (const [k, [near, far]] of Object.entries(WALLS)) {
    gap[near] = span[k][0];
    gap[far] = room[k] - span[k][1];
  }
  for (const w of unknownWalls) gap[w] = null;
  return { ...span, gap, moves, open, estimated };
}

/** Every value of the survey that is not measured yet, one readable line each. */
export function estimates(survey) {
  const out = [];
  for (const c of Object.values(survey.carts)) {
    for (const a of Object.values(c.axes)) {
      for (const p of a.points) if (p.estimated) out.push(`${c.label} ${a.ch} ${p.fw}: ${p.basis || 'estimated'}`);
      if (a.fw_max === null) out.push(`${c.label} ${a.ch}: far end not measured`);
    }
    for (const [k, f] of Object.entries(c.fixed)) if (f.estimated) out.push(`${c.label} ${k}: estimated`);
    for (const ch of Object.values(c.choices)) {
      for (const [option, place] of Object.entries(ch.at || {})) {
        for (const [k, p] of Object.entries(place)) if (p.estimated) out.push(`${c.label} ${ch.label} ${option} ${k}: ${p.basis || 'estimated'}`);
      }
    }
    if (c.rotation_estimated) out.push(`${c.label} rotation radius: estimated`);
  }
  return out;
}

/** wall -> [room axis, at the room's far end] ("right" -> ["x", true]) */
export function wallAxis(wall) {
  for (const [k, ws] of Object.entries(WALLS)) if (ws.includes(wall)) return [k, ws.indexOf(wall) === 1];
  return null;
}

/** How far a point is from a wall, cm. */
export function fromWall(wall, p, room) {
  const [k, far] = wallAxis(wall);
  return far ? room[k] - p[k] : p[k];
}

const ON_LINE = 0.05;        // cm: closer than this to a zone's edge counts as in it (rounding)

/** The cart's no-rotation zones (survey cart.no_rotation) the reference point p (room cm) is in. */
export function rotationStops(cart, p, room) {
  return (cart.no_rotation || []).filter((z) => fromWall(z.wall, p, room) <= z.cm + ON_LINE);
}
