/**
 * "Measured rig" layer of the 3D room: the carts as measured in the room (the survey from
 * GET /api/room/survey, mcc/rig_survey.json), drawn in the same scene as the model.
 *
 * Everything drawn belongs to one cart (or to the room) and one of these layers, and is shown
 * when both are ticked in the panel:
 *   origin     the room's (0, 0, 0), its x / y / z arrows and the four walls by name
 *   home       each cart's reference point where Home leaves it
 *   travel     every axis's travel (estimated parts dashed orange), the Home end (yellow) and the
 *              other end (grey) with its firmware position; a choice that moves the cart (the
 *              camera slider): its options' places
 *   reach      the box the reference point can reach: what lies outside it, the cart never gets to
 *   rotation   the rotation circle
 *   rules      by kind: before-home (a ring at the Home place), no-rotation (red bands where the
 *              reference point must not turn), note (a label at the far end of its axis)
 *
 * The panel also lists the numbers this control center sets over the bundled mcc/rig_survey.json
 * (data/rig_survey.json, from the carts' Settings), says when the bundled file changed one of them
 * since (this control center still uses its own), and exports the survey in use as a new
 * mcc/rig_survey.json to commit.
 *
 * Room coordinates (cm) and the scene: see roomcoords.js. Every number comes from the survey;
 * the sizes below only draw markers.
 */
import * as THREE from 'three';
import { CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { esc, errorText, isOk, jsonFetch, toast } from './ui.js';
import { getUnits, setUnits, onUnits, length, lengthRange, triple } from './units.js';
import { roomToScene, homePose, reach, estimates, choiceHome, wallAxis, WALLS } from './roomcoords.js';

const KEY = 'mccRoomRig';
const LAYERS = { origin: 'Origin & walls', home: 'Home', travel: 'Travel', reach: 'Reach', rotation: 'Rotation', rules: 'Rules' };
const ROOM = '_room';                // the "cart" of what belongs to the room itself (origin, walls)
const COLORS = { travel: 0x58a6ff, estimated: 0xff9f1a, home: 0xf2cc60, end: 0x8b93a1, reach: 0x3fd0b0,
                 rotation: 0xffffff, stop: 0xf85149, x: 0xf85149, y: 0x3fb950, z: 0x58a6ff };
const LEGEND = [['travel', 'travel'], ['home', 'Home end'], ['end', 'other end'], ['reach', 'reach'],
                ['estimated', 'estimated'], ['stop', 'rule']];
const css = (hex) => `#${hex.toString(16).padStart(6, '0')}`;
const MARK = 0.035;          // marker sphere radius, m
const ARROW = 0.6;           // origin arrow length, m
const UNKNOWN_END = 0.4;     // drawn length of a travel whose far end was not measured, m
const THIN = 0.01;           // drawn thickness of a reach box along an axis the cart cannot move, m
const RULE_ASIDE = 0.5;      // a floor rule's label sits this far to the side, m, clear of the cart's own label

function readState() {
  const fresh = { show: true, layers: Object.fromEntries(Object.keys(LAYERS).map((k) => [k, true])), hidden: {} };
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
    return { ...fresh, ...saved, layers: { ...fresh.layers, ...saved.layers }, hidden: { ...saved.hidden } };
  } catch { return fresh; }
}
const saveState = (s) => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode */ } };

function label(cls) {
  const outer = document.createElement('div');
  outer.className = 'ann-anchor';
  const el = document.createElement('div');
  el.className = `ann rig ${cls}`;
  outer.appendChild(el);
  const obj = new CSS2DObject(outer);
  obj.userData.el = el;
  return obj;
}

const lineMat = (color, dashed, opacity = 0.95) => (dashed
  ? new THREE.LineDashedMaterial({ color, dashSize: 0.06, gapSize: 0.04, transparent: true, opacity, depthTest: false })
  : new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthTest: false }));

function line(points, color, dashed) {
  const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), lineMat(color, dashed));
  if (dashed) l.computeLineDistances();
  l.renderOrder = 7;
  return l;
}

function dot(at, color) {
  const m = new THREE.Mesh(new THREE.SphereGeometry(MARK, 16, 12),
    new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true }));
  m.position.copy(at);
  m.renderOrder = 8;
  return m;
}

function ring(center, radius, color, dashed = true) {
  const pts = [];
  for (let i = 0; i <= 96; i++) {
    const a = (i / 96) * Math.PI * 2;
    pts.push(new THREE.Vector3(center.x + Math.sin(a) * radius, center.y, center.z + Math.cos(a) * radius));
  }
  return line(pts, color, dashed);
}

/** A see-through box between two scene corners, with its edges drawn */
function box(a, b, color, dashed) {
  const size = ['x', 'y', 'z'].map((k) => Math.max(THIN, Math.abs(b[k] - a[k])));
  const geo = new THREE.BoxGeometry(...size);
  const faces = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.07, depthWrite: false }));
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), lineMat(color, dashed, 0.7));
  if (dashed) edges.computeLineDistances();
  edges.renderOrder = 6;
  const g = new THREE.Group();
  g.add(faces, edges);
  g.position.copy(a).add(b).multiplyScalar(0.5);
  return g;
}

/** survey: the survey, or null when it could not be loaded (error says why); overrides: the numbers
 *  this control center sets over the bundled file (GET /api/room/survey). */
export function createRig({ scene, host, survey, overrides = [], error = null }) {
  const group = new THREE.Group();
  group.name = 'measured-rig';
  scene.add(group);
  const state = readState();
  const texts = [];          // [label, () => text]: redrawn when the units change
  const parts = [];          // [object, cart, layer]: shown when both are ticked

  const toScene = (p) => { const v = roomToScene(p, survey.room); return new THREE.Vector3(v.x, v.y, v.z); };
  const add = (obj, cart, layer) => { group.add(obj); parts.push([obj, cart, layer]); return obj; };
  function text(at, cls, fn, cart, layer) {
    const lab = label(cls);
    lab.position.copy(at);
    texts.push([lab, fn]);
    return add(lab, cart, layer);
  }
  const refreshTexts = () => texts.forEach(([lab, fn]) => { lab.userData.el.innerHTML = fn(); });
  function applyVisibility() {
    group.visible = state.show;
    for (const [obj, cart, layer] of parts) obj.visible = state.layers[layer] && !state.hidden[cart];
  }

  function drawOrigin() {
    const { room } = survey;
    const o = toScene({ x: 0, y: 0, z: 0 });
    const dirs = { x: new THREE.Vector3(1, 0, 0), y: new THREE.Vector3(0, 0, -1), z: new THREE.Vector3(0, 1, 0) };
    for (const [k, d] of Object.entries(dirs)) {
      const arrow = new THREE.ArrowHelper(d, o, ARROW, COLORS[k], 0.08, 0.05);
      arrow.traverse((c) => { if (c.material) { c.material.depthTest = false; c.renderOrder = 9; } });
      add(arrow, ROOM, 'origin');
      text(o.clone().addScaledVector(d, ARROW + 0.08), `axis ${k}`, () => `<b>${k}</b>`, ROOM, 'origin');
    }
    text(o.clone().add(new THREE.Vector3(0.05, -0.02, 0.1)), 'origin', () => triple({ x: 0, y: 0, z: 0 }), ROOM, 'origin');
    const walls = [                                     // named at the top of each wall, clear of the carts
      [{ x: room.x / 2, y: 0, z: room.z }, () => `Dixie wall · y = ${length(0)}`],
      [{ x: room.x / 2, y: room.y, z: room.z }, () => `Camera elevator wall · y = ${length(room.y)}`],
      [{ x: 0, y: room.y / 2, z: room.z }, () => `Left wall · x = ${length(0)}`],
      [{ x: room.x, y: room.y / 2, z: room.z }, () => `Right wall · x = ${length(room.x)}`],
    ];
    for (const [p, fn] of walls) text(toScene(p), 'wall', fn, ROOM, 'origin');
  }

  function drawAxis(cart, a, pose) {
    if (!a.room_axis) return;                           // a rotation: drawn as the rotation circle
    const at = (v) => toScene({ ...pose, [a.room_axis]: v });
    const lo = at(a.at_min);
    const measuredMax = a.at_max !== null;
    const hi = measuredMax ? at(a.at_max)
      : lo.clone().add(at(a.at_min + (a.cm_per_unit > 0 ? 1 : -1)).sub(lo).setLength(UNKNOWN_END));
    const guessed = a.estimated || !measuredMax;
    add(line([lo, hi], guessed ? COLORS.estimated : COLORS.travel, guessed), cart.id, 'travel');
    const homeAtMax = a.home === 'max';
    add(dot(homeAtMax ? hi : lo, a.home ? COLORS.home : COLORS.end), cart.id, 'travel');
    add(dot(homeAtMax ? lo : hi, COLORS.end), cart.id, 'travel');
    // the label sits on the end away from Home: that end's firmware position and room coordinate
    const [farPos, farFw, farAt] = homeAtMax ? [lo, a.fw_min, a.at_min] : [hi, a.fw_max, a.at_max];
    text(farPos, guessed ? 'est' : 'end', () => (measuredMax
      ? `${esc(a.ch)} ${farFw}: ${a.room_axis} ${length(farAt)}` : `${esc(a.ch)} ?`), cart.id, 'travel');
  }

  /** A choice that moves the cart: a line through its options' places, Home's yellow. */
  function drawChoicePlaces(cart, pose) {
    for (const c of Object.values(cart.choices)) {
      const places = Object.entries(c.at || {});
      if (!places.length) continue;
      const guessed = places.some(([, place]) => Object.values(place).some((p) => p.estimated));
      const at = (place) => toScene({ ...pose, ...Object.fromEntries(Object.entries(place).map(([k, p]) => [k, p.at])) });
      add(line(places.map(([, place]) => at(place)), guessed ? COLORS.estimated : COLORS.travel, guessed), cart.id, 'travel');
      for (const [option, place] of places) {
        const p = at(place);
        const home = option === choiceHome(c);
        add(dot(p, home ? COLORS.home : COLORS.end), cart.id, 'travel');
        if (!home) text(p, guessed ? 'est' : 'end', () => esc(`${c.label}: ${option}`), cart.id, 'travel');
      }
    }
  }

  function drawReach(cart) {
    const r = reach(cart, survey.room);
    const unsure = r.estimated || r.open.length > 0;
    add(box(toScene({ x: r.x[0], y: r.y[0], z: r.z[0] }), toScene({ x: r.x[1], y: r.y[1], z: r.z[1] }),
      unsure ? COLORS.estimated : COLORS.reach, unsure), cart.id, 'reach');
  }

  /**
   * No-rotation zones (survey cart.no_rotation): the part of the cart's reach, at its Home height,
   * where the reference point is at most `cm` from the zone's wall. A zone the reach only touches
   * (the end of a rail) is drawn as a thin band on that line. Zones out of reach are not drawn.
   */
  function drawNoRotation(cart, pose) {
    const r = reach(cart, survey.room);
    const labelled = new Set();
    for (const z of cart.no_rotation || []) {
      const [axis, far] = wallAxis(z.wall);
      const edge = far ? survey.room[axis] - z.cm : z.cm;
      const [lo, hi] = r[axis];
      const band = far ? [Math.max(lo, edge), hi] : [lo, Math.min(hi, edge)];
      if (band[0] > band[1]) continue;                     // out of reach
      const a = { x: r.x[0], y: r.y[0], z: pose.z, [axis]: band[0] };
      const b = { x: r.x[1], y: r.y[1], z: pose.z, [axis]: band[1] };
      add(box(toScene(a), toScene(b), COLORS.stop, false), cart.id, 'rules');
      if (labelled.has(z.rule)) continue;
      labelled.add(z.rule);
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: pose.z };
      text(toScene(mid).add(new THREE.Vector3(0, 0.12, 0)), 'stop', () => `⛔ ${esc(z.label)}`, cart.id, 'rules');
    }
  }

  const RULES = {
    'before-home'(rule, cart, pose) {
      const home = toScene({ ...pose, z: 0 });
      add(ring(home, 0.22, COLORS.stop, false), cart.id, 'rules');
      text(home.clone().add(new THREE.Vector3(RULE_ASIDE, 0.05, 0)), 'stop', () => `⛔ ${esc(rule.label)}`, cart.id, 'rules');
    },
    'no-rotation'() { /* drawn per cart from its zones: drawNoRotation */ },
    note(rule, cart, pose) {
      const a = cart.axes[rule.axis];
      if (!a) return;
      text(toScene({ ...pose, [a.room_axis]: a.at_max ?? a.at_min, z: 0 }).add(new THREE.Vector3(0, 0.3, 0)), 'est',
        () => `⚠ ${esc(rule.label)}`, cart.id, 'rules');
    },
  };

  function drawRules(cart, pose) {
    for (const rule of survey.rules) {
      if ((rule.carts || [rule.cart]).includes(cart.id)) RULES[rule.kind]?.(rule, cart, pose);
    }
    drawNoRotation(cart, pose);
  }

  function drawCart(cart) {
    const pose = homePose(cart, survey.room);
    const ref = toScene(pose);
    for (const a of Object.values(cart.axes)) drawAxis(cart, a, pose);
    drawChoicePlaces(cart, pose);
    drawReach(cart);
    if (cart.rotation_radius) {
      add(ring(ref, cart.rotation_radius / 100, cart.rotation_estimated ? COLORS.estimated : COLORS.rotation), cart.id, 'rotation');
    }
    add(dot(ref, COLORS.home), cart.id, 'home');
    text(ref.clone().add(new THREE.Vector3(0, 0.1, 0)), 'cart', () => `<b>${esc(cart.label)}</b> home ${triple(pose)}`, cart.id, 'home');
    drawRules(cart, pose);
  }

  function draw() {
    group.clear();
    texts.length = 0;
    parts.length = 0;
    if (!survey) return;
    drawOrigin();
    Object.values(survey.carts).forEach(drawCart);
    refreshTexts();
    applyVisibility();
  }

  // ── Panel ─────────────────────────────────────
  const opened = new Set();             // folding lists that are open (kept across re-rendering)
  const list = (cls, title, items) => (items.length ? `<details class="rp-list ${cls}" data-list="${cls}"${opened.has(cls) ? ' open' : ''}>
    <summary>${title}</summary><ul>${items.map((i) => `<li>${i}</li>`).join('')}</ul></details>` : '');
  const check = (attr, key, on, text) => `<label class="rp-ck"><input type="checkbox" ${attr}="${esc(key)}"${on ? ' checked' : ''}>${text}</label>`;
  /** reach along one room axis: "32 – 305 cm", one value when the cart cannot move along it, "?" for an unmeasured end */
  function span(r, k) {
    const [lo, hi] = r[k];
    const [near, far] = WALLS[k].map((w) => r.gap[w] === null);
    if (near || far) return `${near ? '?' : length(lo)} – ${far ? '?' : length(hi)}`;
    return lo === hi ? length(lo) : lengthRange(lo, hi);
  }

  function cartText(c) {
    const r = reach(c, survey.room);
    // walls only (not floor / ceiling), and only along the axes the cart moves: elsewhere the
    // distance to the wall is where it stands, not a limit
    const gaps = r.moves.filter((k) => k !== 'z').flatMap((k) => WALLS[k]).filter((w) => r.gap[w] > 0)
      .map((w) => `${w} ${length(r.gap[w])}`).join(' · ');
    return `<b>${esc(c.label)}</b> · ${esc(c.device)}${r.estimated ? ' · <i>part estimated</i>' : ''}<br>${esc(c.reference)}`
      + `<br>Home ${triple(homePose(c, survey.room))}`
      + `<br>Reach ${['x', 'y', 'z'].map((k) => `${k} ${span(r, k)}`).join(' · ')}`
      + (gaps ? `<br><span class="rp-gap">Never closer to the wall than: ${gaps}</span>` : '');
  }

  /** "HAT cart · tracked_point.above 73" and, when the bundled file changed it since, what it says now. */
  const measurement = (m) => (m.fw !== undefined ? `fw ${m.fw}: ${m.cm} cm from the ${m.from} wall` : `${m.value}`);
  function overrideText(o) {
    const [top, cartId, ...rest] = o.path.split('.');
    const where = top === 'carts' && survey?.carts[cartId] ? `${survey.carts[cartId].label} · ${rest.join('.')}` : o.path;
    return `<b>${esc(where)}</b> ${esc(measurement(o.value))}${o.basis ? ` <i>(${esc(o.basis)})</i>` : ''}`
      + (o.stale ? `<br><span class="rp-stale">mcc/rig_survey.json says ${esc(measurement(o.bundled))} now:
        this control center still uses its own number</span>` : '');
  }
  const stale = overrides.filter((o) => o.stale);

  async function exportSurvey() {
    const r = await jsonFetch('/api/room/survey/export');
    if (!isOk(r)) { toast(errorText(r, 'Could not export the survey'), 'bad'); return; }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([r.text], { type: 'application/json' }));
    a.download = r.file;
    a.click();
    URL.revokeObjectURL(a.href);
    toast(`${r.file} downloaded: put it in mcc/ and commit it, then every control center uses these numbers`, 'ok', 6000);
  }

  function renderPanel() {
    const units = getUnits();
    const carts = survey ? Object.values(survey.carts) : [];
    const est = survey ? estimates(survey) : [];
    host.innerHTML = `
      <div class="rp-row">${check('data-rig', 'show', state.show, '<b>Measured rig</b>')}
        <span class="rp-units">${['cm', 'm'].map((u) => `<button data-units="${u}" class="${u === units ? 'on' : ''}">${u}</button>`).join('')}</span></div>
      ${error ? `<div class="rp-err">${esc(error)}</div>` : ''}
      ${stale.length ? `<div class="rp-err">${stale.length} numbers set here hide a newer one in mcc/rig_survey.json: see below</div>` : ''}
      ${survey && state.show ? `
        <div class="rp-h">Show</div>
        <div class="rp-grid">${Object.entries(LAYERS).map(([k, t]) => check('data-layer', k, state.layers[k], t)).join('')}</div>
        <div class="rp-h">Carts <span class="rp-all"><button data-carts="all">All</button><button data-carts="none">None</button></span></div>
        <div class="rp-grid">${carts.map((c) => check('data-cart', c.id, !state.hidden[c.id], esc(c.label))).join('')}</div>
        <div class="rp-legend">${LEGEND.map(([k, t]) => `<span><i style="background:${css(COLORS[k])}"></i>${t}</span>`).join('')}</div>
        ${list('rp-carts', 'Carts: Home and reach', carts.map(cartText))}
        ${list('rp-rules', 'Rules', survey.rules.map((r) => `<b>${esc(r.label)}</b><br>${esc(r.reason)}`))}
        ${list('rp-est', `${est.length} values not measured yet`, est.map(esc))}
        ${list('rp-mine', `${overrides.length} numbers set on this control center`, overrides.map(overrideText))}
        <button class="rp-export" data-export title="The survey this control center uses, as a new mcc/rig_survey.json to commit">Export rig_survey.json</button>` : ''}`;
  }

  const changed = () => { saveState(state); applyVisibility(); renderPanel(); };
  host.addEventListener('click', (e) => {
    if (e.target.closest('[data-export]')) { exportSurvey(); return; }
    const u = e.target.closest('[data-units]');
    if (u) setUnits(u.dataset.units);
    const all = e.target.closest('[data-carts]');
    if (all && survey) {
      state.hidden = all.dataset.carts === 'all' ? {} : Object.fromEntries(Object.keys(survey.carts).map((k) => [k, true]));
      changed();
    }
  });
  host.addEventListener('change', (e) => {
    const d = e.target.dataset;
    if (d.rig === 'show') state.show = e.target.checked;
    else if (d.layer) state.layers[d.layer] = e.target.checked;
    else if (d.cart) {
      if (e.target.checked) delete state.hidden[d.cart];
      else state.hidden[d.cart] = true;
    } else return;
    changed();
  });
  host.addEventListener('toggle', (e) => {
    const k = e.target.dataset?.list;
    if (k) (e.target.open ? opened.add(k) : opened.delete(k));
  }, true);
  for (const type of ['pointerdown', 'wheel']) host.addEventListener(type, (e) => e.stopPropagation());
  onUnits(() => { refreshTexts(); renderPanel(); });

  draw();
  renderPanel();
  return { group };
}
