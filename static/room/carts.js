/**
 * The carts in the 3D model, placed from their axes in room units: cm, degrees, or a choice's
 * option (the same values as the axis table, setups and the live rig).
 *
 * Each cart of the survey (GET /api/room/survey, from mcc/rig_survey.json) names its `model`:
 *   ceiling   bridge across the room, trolley, microphone ring (radius: rotation_radius)
 *   hats      HATS on its two-level floor rails and turntable
 *   table     lift table that folds
 *   display   the large display
 *   speakers  speaker array on its column
 * A cart without a known model is only drawn by the measured-rig layer (rig.js).
 *
 * Where a cart is: its reference point (the point the survey measured) from its fixed position, its
 * axes (the room axis of each axis says which coordinate it sets) and its choices whose options put
 * it somewhere (`at`: the camera slider) or turn its turntable (`turn`: the Dixie camera on top or
 * at the bottom). Such a choice glides the cart there, as the rig does, instead of jumping.
 *
 * Each model has an anchor (`point` / `at`: the HATS mouth, the table top, the display centre, ...,
 * from the cart's offsets in the survey): setup marks hang from it. Its key points are what the
 * overlays measure from and the Show box lists: the anchor, except where `points` says
 * otherwise (the camera lift: each speaker; the Dixie: none). A cart that turns has a tracked
 * point (survey cart.tracked_point: the mic ring's yellow dot, the HATS mouth), which turns with
 * it (trackedOffset in roomcoords.js); the side panel edits it live.
 *
 * Live mode marks a cart whose position is not known (not homed) with a pulsing red glow and a
 * "Position unknown" tag over it (setAlert).
 */
import * as THREE from 'three';
import { CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { CONFIG as C } from './config.js';
import { shortName } from './ui.js';
import {
  buildSpeakerRail, buildSpeakerArray, setArrayLift, setArrayRows,
  buildHats, setHatsAngle, setHatsHeight, setHatsCross, setHatsRail,
  buildTable, setTableHeight, setTableFolded,
  buildMicRig, setMicRod, setMicHeight, setMicCross, setMicBridge, setMicRing, setMicAngle,
  buildScreen, setScreenSize, setScreenLift, setScreenTurn,
} from './builders.js';
import {
  roomToScene, sceneToRoom, choicePlaces, trackedOffset, heading, speakerStack, speakerColumns, speakerFront,
} from './roomcoords.js';

const DRAG_STEP = 0.1;        // cm: a dragged value is rounded to the slider's step
const GLIDE = 3;              // 1/s: how fast a choice's move is drawn (about 1.5 s end to end)
const GLIDE_SNAP = 0.05;      // cm or degrees: closer than this, the glide is done
const ROOM_AXES = ['x', 'y', 'z'];
const ALERT = { color: 0xff2020, low: 0.35, high: 1.1, rate: 4, tagAbove: 0.3 };  // the red glow; rate 1/s, tag m above

/**
 * HATS mouth with the model corrected. builders.js assumes "holder -> MRP = 22.5 cm", but the
 * modelled torso + neck + head put the red MRP dot elsewhere, so lay it out the original way,
 * measure where the dot really is and shift the body so it sits exactly at the height wanted, and
 * the stand so the dot is `forward` m in front of the turntable's axis (the survey's tracked point).
 * Distances in the overlays are computed from the survey, so the model has to agree with it.
 */
const _mrp = new THREE.Vector3();
function setHatsMrp(group, h, forward) {
  setHatsHeight(group, h);
  group.updateMatrixWorld(true);
  const body = group.getObjectByName('hatsBody');
  const column = group.getObjectByName('standColumn');
  const stand = group.getObjectByName('stand');
  const turn = group.getObjectByName('turntable');
  const mrp = group.getObjectByName('mrp');
  if (!body || !column || !stand || !turn || !mrp) return;
  const actual = mrp.getWorldPosition(_mrp).y;
  body.position.y = Math.max(0.05, body.position.y + (h - actual));
  column.scale.y = body.position.y;
  column.position.y = body.position.y / 2;
  group.updateMatrixWorld(true);
  stand.position.z += forward - turn.worldToLocal(mrp.getWorldPosition(_mrp)).z;
}

/** A copy of a material that glows red (a cart whose position is not known). */
function alertMaterial(m) {
  const a = m.clone();
  if (a.emissive) { a.emissive.setHex(ALERT.color); a.emissiveIntensity = ALERT.high; }
  else if (a.color) a.color.lerp(new THREE.Color(ALERT.color), 0.7);
  return a;
}

/**
 * model -> { point: name of its anchor (a tracked point names its own), at(cart) -> the anchor in
 *            room cm, points(cart) -> its key points [{name, at()}] when they are not the anchor,
 *            build(cart, scene helpers) -> group, dress(cart) what the survey's editable values
 *            draw (again after an edit), place(cart) every time a value changes }
 * `cart` here is the context made in createCarts: survey cart, group, values, pos(), point(), off(), s().
 */
/** The display centre above the floor, cm: its bottom (as measured) and half its height. */
const displayCentre = (k) => k.off('display_bottom') + k.off('display_height') / 2;

const MODELS = {
  ceiling: {
    point: 'mic ring',
    build(k) {
      const g = buildMicRig(k.id);
      setMicBridge(g, k.s({ x: 0 }).x, k.s({ x: k.room.x }).x);       // wall to wall
      setMicRod(g, (k.axis('z')?.min ?? k.pos().z) / 100);              // down to the ring's lowest place
      return g;
    },
    /** the ring's radius: where its yellow dot (the tracked point) is, else the rotation radius */
    dress(k) {
      const r = k.cart.tracked_point?.distance.value ?? k.cart.rotation_radius;
      const ring = k.group.getObjectByName('micRing');
      ring.visible = r > 0;
      if (r > 0) setMicRing(k.group, r / 100);
    },
    place(k) {
      const p = k.pos();
      const s = k.s(p);
      k.group.position.z = s.z;
      setMicCross(k.group, s.x);
      setMicHeight(k.group, s.y);
      setMicAngle(k.group, k.heading());
    },
    at: (k) => k.point(),
  },

  hats: {
    point: 'mouth',
    build(k) {
      const g = buildHats(k.id);
      // the cross rail carries the X travel, plus half the platform on each side
      const x = k.axis('x');
      const [a, b] = x ? [x.min, x.max] : [k.pos().x, k.pos().x];
      const half = C.hats.platform.size / 2;
      setHatsRail(g, k.s({ x: a }).x - half, k.s({ x: b }).x + half);
      return g;
    },
    place(k) {
      const s = k.s(k.pos());
      k.group.position.z = s.z;
      setHatsCross(k.group, s.x);
      setHatsAngle(k.group, k.heading());
      setHatsMrp(k.group, k.point().z / 100, (k.cart.tracked_point?.distance.value ?? 0) / 100);
    },
    // the mouth is where the HATS faces (its heading), turning with the turntable
    at: (k) => k.point(),
  },

  table: {
    point: 'table top',
    build: (k) => buildTable(k.id),
    place(k) {
      const p = k.pos();
      const s = k.s(p);
      k.group.position.set(s.x, 0, s.z);
      setTableHeight(k.group, s.y - C.tables.thickness);      // z: the top surface
      setTableFolded(k.group, k.folded());
    },
    at: (k) => k.pos(),
  },

  display: {
    point: 'display centre',
    build: (k) => buildScreen(k.id),
    // its size as measured (the survey's offsets: width, height, bottom above the floor)
    dress: (k) => setScreenSize(k.group, k.off('display_width') / 100, k.off('display_height') / 100),
    place(k) {
      const s = k.s(k.pos());
      k.group.position.set(s.x, 0, s.z);
      setScreenLift(k.group, displayCentre(k) / 100);
      setScreenTurn(k.group, k.spin());
    },
    // the display faces the room (+y) from its back plate
    at: (k) => { const p = k.pos(); return { x: p.x, y: p.y + k.off('display_face'), z: displayCentre(k) }; },
    // nothing is placed by the display centre: no key point (setup marks still hang from it)
    points: () => [],
  },

  speakers: {
    point: 'speaker front',
    build(k) {
      // the floor rail stays in the middle of where the slider puts the array
      const xs = choicePlaces(k.cart).find(([ax]) => ax === 'x')?.[1] || [k.pos().x];
      k.railX = (Math.min(...xs) + Math.max(...xs)) / 2;
      const g = new THREE.Group();
      g.add(buildSpeakerRail());
      const array = buildSpeakerArray();
      array.name = 'speakerArray';
      g.add(array);
      return g;
    },
    // the rows as the survey stacks them (speaker height, bottom to bottom: the cart Settings, Speakers section),
    // as deep as from the back plate (the reference point) to the speaker front
    dress(k) {
      const st = speakerStack(k.cart);
      setArrayRows(k.group.getObjectByName('speakerArray'), st.height / 100, st.rows.map((r) => (r - st.top / 2) / 100),
        k.off('speaker_front') / 100, speakerColumns(k.cart) / 100);
    },
    place(k) {
      const p = k.pos();
      const s = k.s(p);
      const rail = k.s({ x: k.railX }).x;
      const array = k.group.getObjectByName('speakerArray');
      k.group.position.set(rail, 0, s.z + (array.userData.back || 0));   // the back plate at the reference point
      array.position.x = s.x - rail;
      setArrayLift(array, (p.z + speakerStack(k.cart).top / 2) / 100);
    },
    // the speaker front, in the array's middle: the array faces the room (-y) from its back plate
    at: (k) => { const p = k.pos(); return { x: p.x, y: p.y - k.off('speaker_front'), z: p.z + speakerStack(k.cart).top / 2 }; },
    // each speaker's front centre: the one to place things by is picked in the Show box
    points: (k) => Array.from({ length: speakerStack(k.cart).rows.length * 2 }, (_, i) => ({
      name: `Speaker ${i + 1}`, at: () => speakerFront(k.cart, k.pos(), i + 1, k.off('speaker_front')) })),
  },
};

/**
 * survey: GET /api/room/survey's survey; axes: GET /api/room/axes's axes.
 * onDrag(axis id, room value): a cart was dragged in the view.
 * onPlace(cart id): a cart was drawn somewhere else (a value changed, or it glided).
 */
export function createCarts({ scene, survey, axes, onDrag, onPlace }) {
  const { room } = survey;
  const byId = Object.fromEntries(axes.map((a) => [a.id, a]));
  const s = (p) => roomToScene({ x: room.x / 2, y: room.y / 2, z: 0, ...p }, room);
  const values = {};                     // axis id -> value drawn now
  const glide = {};                      // "cart.x" / "cart.turn" -> where a choice's move is drawn now
  const carts = {};                      // cart id -> context

  for (const cart of Object.values(survey.carts)) {
    const model = MODELS[cart.model];
    const own = axes.filter((a) => a.cart === cart.id);
    const k = {
      id: cart.id, cart, room, model, s,
      v: (name) => values[`${cart.id}.${name}`],
      axis: (name) => byId[`${cart.id}.${name}`],
      off: (name) => cart.offsets[name]?.value ?? 0,
      rot: () => k.v('rot') ?? 0,
      /** Where it faces: 0 the Dixie wall, 90 the right wall (its rotation's zero wall at 0°). */
      heading: () => heading(cart, k.rot()),
      /** The tracked point (or the reference point when the cart has none), room cm. */
      point() {
        const p = k.pos();
        const d = trackedOffset(cart.tracked_point, k.heading());
        return { x: p.x + d.x, y: p.y + d.y, z: p.z + d.z };
      },
      /** What the choices' options set now: {room axis: cm} and the turntable ("turn", degrees). */
      chosen() {
        const out = {};
        for (const c of Object.values(cart.choices)) {
          const option = k.v(c.name);
          for (const [ax, p] of Object.entries(c.at?.[option] || {})) out[ax] = p.at;
          if (c.turn?.[option] !== undefined) out.turn = c.turn[option];
        }
        return out;
      },
      /** A value a choice sets, where it is drawn now (gliding towards the option's). */
      shown: (key) => glide[`${cart.id}.${key}`] ?? k.chosen()[key],
      spin: () => k.shown('turn') ?? 0,
      /** The reference point, room cm: fixed coordinates, then what the axes and choices set. */
      pos() {
        const p = { x: room.x / 2, y: room.y / 2, z: 0 };
        for (const [ax, f] of Object.entries(cart.fixed)) p[ax] = f.at;
        for (const a of Object.values(cart.axes)) if (a.room_axis && k.v(a.name) !== undefined) p[a.room_axis] = k.v(a.name);
        for (const ax of ROOM_AXES) if (ax in k.chosen()) p[ax] = k.shown(ax);
        return p;
      },
      /** A table is folded unless its choice is at an option done by its height. */
      folded() {
        return Object.values(cart.choices).some((c) => k.v(c.name) !== undefined && !(k.v(c.name) in c.by));
      },
    };
    for (const a of own) values[a.id] = a.default;
    for (const [key, v] of Object.entries(k.chosen())) glide[`${cart.id}.${key}`] = v;
    if (model) {
      k.group = model.build(k);
      scene.add(k.group);
      model.dress?.(k);
      model.place(k);
      k.tag = alertTag();
      scene.add(k.tag);
    }
    carts[cart.id] = k;
  }

  function place(k) {
    if (k.model) {
      k.model.place(k);
      if (k.alert) placeTag(k);
    }
    onPlace?.(k.id);
  }

  // ── Position unknown: a pulsing red glow and a tag over the cart ──
  function alertTag() {
    const el = document.createElement('div');
    el.className = 'cart-alert';
    el.textContent = '⚠ Position unknown';
    const tag = new CSS2DObject(el);
    tag.visible = false;
    return tag;
  }
  function placeTag(k) {
    const p = k.s(k.model.at(k));
    k.tag.position.set(p.x, p.y + ALERT.tagAbove, p.z);
  }

  /** Glow red (on) or look as built (off). Unknown ids and carts without a model are ignored. */
  function setAlert(cartId, on) {
    const k = carts[cartId];
    if (!k?.group || !!k.alert === on) return;
    k.alert = on;
    k.alertMats = [];
    k.group.traverse((o) => {
      if (!o.isMesh) return;
      if (on && !o.userData.alertMat) {
        o.userData.baseMat = o.material;
        o.userData.alertMat = Array.isArray(o.material) ? o.material.map(alertMaterial) : alertMaterial(o.material);
      }
      if (on) k.alertMats.push(...[o.userData.alertMat].flat());
      if (o.userData.alertMat) o.material = on ? o.userData.alertMat : o.userData.baseMat;
    });
    k.tag.visible = on;
    if (on) placeTag(k);
  }

  /** Draw a cart again after its survey values were edited (the tracked point, the rotation radius,
   *  the speaker rows). Dressing may build new meshes: a red glow is put on them again. */
  function refresh(cartId) {
    const k = carts[cartId];
    if (!k?.model) return;
    const alert = !!k.alert;
    if (alert) setAlert(cartId, false);
    k.model.dress?.(k);
    if (alert) setAlert(cartId, true);
    place(k);
  }

  /** Set one axis in the view (room units). Unknown ids are ignored. */
  function apply(id, value) {
    const ax = byId[id];
    if (!ax || value === null || value === undefined) return;
    values[id] = value;
    place(carts[ax.cart]);
  }

  /** Every frame: glide what a choice moved or turned towards its option's value; pulse the red
   *  glow. dt in s. */
  let clock = 0;
  function tick(dt) {
    clock += dt;
    const glow = ALERT.low + (ALERT.high - ALERT.low) * (0.5 + 0.5 * Math.sin(clock * ALERT.rate));
    for (const k of Object.values(carts)) {
      if (k.alert) k.alertMats.forEach((m) => { if (m.emissive) m.emissiveIntensity = glow; });
      let moved = false;
      for (const [name, to] of Object.entries(k.chosen())) {
        const key = `${k.id}.${name}`;
        const now = glide[key] ?? to;
        if (now === to) continue;
        glide[key] = Math.abs(to - now) < GLIDE_SNAP ? to : now + (to - now) * Math.min(1, dt * GLIDE);
        moved = true;
      }
      if (moved) place(k);
    }
  }

  // ── Dragging: the axes along the floor (room x / y) of each cart with a model ──
  const SCENE_AXIS = { x: 'x', y: 'z' };          // room axis -> scene axis (y is reversed, see roomcoords.js)
  const targets = [];
  for (const k of Object.values(carts)) {
    if (!k.group) continue;
    const ranges = {};
    const along = {};                              // scene axis -> [axis id, room axis]
    for (const sa of Object.values(k.cart.axes)) {
      const a = byId[sa.id];
      const sceneAxis = SCENE_AXIS[sa.room_axis];
      if (!sceneAxis || !a || a.unit !== 'cm' || !(a.max > a.min)) continue;
      const ends = [a.min, a.max].map((v) => s({ [sa.room_axis]: v })[sceneAxis]);
      ranges[sceneAxis] = { min: Math.min(...ends), max: Math.max(...ends) };
      along[sceneAxis] = [a, sa.room_axis];
    }
    if (!Object.keys(ranges).length) continue;
    targets.push({
      key: k.id,
      group: k.group,
      planeY: k.model.at(k).z / 100,
      axes: ranges,
      get: (sceneAxis) => s(k.pos())[sceneAxis],
      set(sceneAxis, v) {
        const [a, roomAxis] = along[sceneAxis];
        const cm = sceneToRoom({ x: 0, y: 0, z: 0, [sceneAxis]: v }, room)[roomAxis];
        const value = Math.min(a.max, Math.max(a.min, Math.round(cm / DRAG_STEP) * DRAG_STEP));
        const rounded = Math.round(value * 10) / 10;
        apply(a.id, rounded);
        onDrag?.(a.id, rounded);
      },
    });
  }

  /**
   * cart id -> what the overlays use, following the drawn values (room cm):
   *   label       the cart's name, the one name it has in every list; short: drawn in the 3D view
   *   points      its key points' names: what distances and circles measure from and the Show box
   *               lists (none: the cart is not offered there)
   *   pick, choose(i)  which key point is used now (the camera lift: which speaker)
   *   point, at() that key point's name and place (a cart without one: its anchor)
   *   anchor()    where setup marks hang, whatever is picked, so saved marks stay put
   */
  const objects = Object.fromEntries(Object.values(carts).filter((k) => k.model).map((k) => {
    const anchorName = k.cart.tracked_point?.label ?? k.model.point;
    const anchor = () => k.model.at(k);
    const points = k.model.points ? k.model.points(k) : [{ name: anchorName, at: anchor }];
    let pick = 0;
    return [k.id, {
      label: k.cart.label,
      short: shortName(k.cart.label),
      model: k.cart.model,
      points: points.map((p) => p.name),
      get pick() { return pick; },
      choose(i) { if (points[i]) pick = i; },
      get point() { return points.length ? points[pick].name : anchorName; },
      at: () => (points.length ? points[pick].at() : anchor()),
      anchor,
    }];
  }));

  /** cart id -> where its reference point is drawn now, room cm */
  const position = (cartId) => carts[cartId]?.pos();

  return { apply, tick, position, refresh, setAlert, values: () => ({ ...values }), targets, objects };
}
