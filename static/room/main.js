/**
 * 3D test room — entry point. Ported from ACQUA Automation's soundproofroom and adapted to the
 * control center: the rig comes from mcc/rig_survey.json (GET /api/room/survey and the axis table
 * built from it, GET /api/room/axes), the model from spec.js / builders.js, placed by carts.js.
 *
 * Two modes, one scene
 *   Setup mode  offline drawing. The controls and dragging edit the 3D view; save it as a setup.
 *               Nothing on the rig moves.
 *   Live mode   the 3D view shows the rig as reported by the control center. A control proposes
 *               a target and asks before moving; dragging carts is off.
 *
 * Side panel: the mode switch and live status on top, then three tabs, the View presets at the
 * bottom.
 *   Carts     one card per cart of the axis table, in its order. Closed: one line with every
 *             axis's value. Open: Position (distances in room coordinates, from the left wall, the
 *             Dixie wall or above the floor, shown in cm or m; angles), Mechanism (two-position
 *             choices, a row of buttons) and Limits (travel, Home, what is estimated, the cart's
 *             rules; a no-rotation rule lights up, and the header says so, while the cart is where
 *             it must not turn). The camera lift cart adds Speakers: the Devices page's speaker
 *             buttons (speakers.js), a speaker's centre to a height above the floor. No firmware
 *             commands here: the move dialog of live mode says which one is sent.
 *             Every card's header has ⚙ Settings (cartsettings.js): the cart's numbers as measured
 *             (each axis's firmware position <-> cm from a wall, fixed positions, rotation radius,
 *             the speaker rows, other points), drawn to scale; Save writes them to mcc/rig_survey.json
 *             and reloads the page.
 *             A cart that turns with a tracked point (the mic ring's yellow dot, the HATS mouth;
 *             survey cart.tracked_point) adds Tracked point: its numbers, edited live in the view and
 *             saved to the control center (PATCH /api/room/survey/carts/<id>, mcc/rig_survey.json).
 *             Its sliders show and set that point: x / y move with the angle (range included),
 *             while the axes, setups and ACQUA keep the reference point (the turntable centre).
 *             Order rules (Front ceiling Y ≥ HAT Y ≥ Rear ceiling Y, the same with the tables) stop
 *             a slider or a drag where they would break.
 *             Live mode: a cart whose position is not known glows red in the view and its card says
 *             so; its controls stay locked until it is homed (the card's Home button).
 *   Setups    save / load (setup mode), apply to the rig (live mode)
 *   Overlays  reference circles, marker points and distances drawn on top of the scene
 *             (overlays.js); they are saved with each setup.
 *
 * ⚠ The axis ids ("hat.z", "frontTable.table") are the axis table's and every saved setup's:
 *   renaming a cart or an axis in rig_survey.json breaks the setups saved with it.
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer } from 'three/addons/renderers/CSS2DRenderer.js';

import { CONFIG as C } from './config.js';
import { buildRoom, buildFloorRails, buildLights } from './builders.js';
import { createInteraction } from './interaction.js';
import { createLive, choicesSetBy } from './live.js';
import { fmt, esc, toast, confirmBox, alertBox, jsonFetch, isOk, errorText, unitsSwitch } from './ui.js';
import { listSetups, saveCurrent, saveFromLive, removeSetup, applyToScene } from './setups.js';
import { createOverlays, POINT_STYLES, emptyOverlays } from './overlays.js';
import { createViewPanel, parseRadii } from './viewpanel.js';
import { createRig } from './rig.js';
import { showMoves } from './moves.js';
import { createCarts } from './carts.js';
import { getUnits, onUnits, length, lengthRange, toCm, fromCm, triple } from './units.js';
import { rotationStops, trackedOffset, orderAxes, orderBounds, orderGap, heading, ruleCarts } from './roomcoords.js';
import { createSpeakers } from './speakers.js';
import { openCartSettings } from './cartsettings.js';

const $ = (s) => document.querySelector(s);
const storage = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};

// ── The rig: survey and axis table (one source, mcc/rig_survey.json) ─────
const [surveyAnswer, axesAnswer] = await Promise.all([jsonFetch('/api/room/survey'), jsonFetch('/api/room/axes')]);
if (!isOk(surveyAnswer)) throw new Error(errorText(surveyAnswer, 'Cannot load the rig survey (rig_survey.json)'));
if (!isOk(axesAnswer) || !axesAnswer.axes?.length) {
  throw new Error(errorText(axesAnswer, `The axis table is empty: ${axesAnswer.config?.error || 'see rig_survey.json'}`));
}
const survey = surveyAnswer.survey;
const AXES = axesAnswer.axes;
const byId = Object.fromEntries(AXES.map((a) => [a.id, a]));
const surveyAxis = (a) => survey.carts[a.cart]?.axes[a.id.split('.')[1]];
const ORDER_RULES = survey.rules.filter((r) => r.kind === 'order');
/** cart id -> its rotation axis (the one its tracked point turns with) */
const rotationOf = Object.fromEntries(AXES.filter((a) => a.unit === 'deg' && !surveyAxis(a)?.room_axis).map((a) => [a.cart, a.id]));

// ── Renderer, camera, orbit ─────────────────────
const container = $('#viewport');
const scene = new THREE.Scene();
scene.background = new THREE.Color(C.background);

const camera = new THREE.PerspectiveCamera(
  C.camera.fov, container.clientWidth / container.clientHeight, C.camera.near, C.camera.far);
camera.position.set(...C.camera.position);

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(container.clientWidth, container.clientHeight);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
container.appendChild(renderer.domElement);

// HTML labels in 3D (overlays): drawn over the canvas, never catching the mouse
const labelRenderer = new CSS2DRenderer();
labelRenderer.setSize(container.clientWidth, container.clientHeight);
Object.assign(labelRenderer.domElement.style, { position: 'absolute', inset: '0', pointerEvents: 'none', zIndex: '1' });  // labels stay under the panels
container.appendChild(labelRenderer.domElement);

const controls3d = new OrbitControls(camera, renderer.domElement);
controls3d.enableDamping = true;
controls3d.dampingFactor = 0.08;
controls3d.target.set(...C.camera.target);
controls3d.maxPolarAngle = Math.PI * 0.495;
controls3d.minDistance = C.camera.minDistance;
controls3d.maxDistance = C.camera.maxDistance;

// ── Scene ───────────────────────────────────────
scene.add(buildLights(), buildRoom(survey.room), buildFloorRails());

const grid = new THREE.GridHelper(
  Math.max(survey.room.x, survey.room.y) / 100, C.grid.divisions, C.grid.color1, C.grid.color2);
grid.position.y = 0.002;
grid.material.transparent = true;
grid.material.opacity = C.grid.opacity;
scene.add(grid);

/** id -> control. live.js and setups.js both use this registry. */
const controls = {};

const ruleLines = {};         // cart id -> [[element, rule]]: its rules in the side panel
const carts = createCarts({
  scene, survey, axes: AXES, onDrag: (id, v) => edited(id, v),
  onPlace: (cartId) => { paintRules(cartId); followPoint(cartId); },
});
const overlays = createOverlays({ scene, objects: carts.objects, room: survey.room });

/** Setup mode: one axis changed in the view (control or drag). Setting an axis that does a
 *  choice's option sets that option too, as on the rig (a table's height opens it). An axis of an
 *  order rule stops where the rule would break. */
function edited(id, v) {
  if (typeof v === 'number') {
    const [low, high] = orderBounds(survey, id, axisValues());
    const kept = Math.min(high ?? Infinity, Math.max(low ?? -Infinity, v));
    if (kept !== v) { orderStop(id); v = kept; }
  }
  controls[id].set(v);
  overlays.adjusting(byId[id].cart);
  for (const [choice, option] of choicesSetBy(byId, id)) controls[choice.id].set(option);
}

/** Every axis's value in the view (reference point, room units). */
const axisValues = () => Object.fromEntries(Object.values(controls).map((c) => [c.id, c.value]));

/** An order rule stopped a slider or a drag: say which, not more often than every few seconds. */
let orderToastAt = -Infinity;
function orderStop(id) {
  if (performance.now() - orderToastAt < 2500) return;
  orderToastAt = performance.now();
  const rules = ORDER_RULES.filter((r) => orderAxes(survey, r).includes(id)).map((r) => r.label);
  toast(`${byId[id].label} stops here: ${rules.join(' · ')}`, 'warn');
}

/** The order rules these values break (labels): a setup that breaks one is refused by the rig. */
const orderBroken = (values) => ORDER_RULES.filter((r) => {
  const v = orderAxes(survey, r).map((id) => values[id]);
  return v.some((x, i) => i && typeof x === 'number' && typeof v[i - 1] === 'number' && v[i - 1] < x + orderGap(r) - 1e-9);
}).map((r) => r.label);

// ── Tracked point: the sliders show and set it; the axes move the reference point ──
/** The angle a cart is at now: live mode, as reported; setup mode, as drawn. */
function angleNow(cartId) {
  const id = rotationOf[cartId];
  if (!id) return 0;
  return (mode === 'live' ? live?.positions[id] : undefined) ?? controls[id]?.value ?? byId[id].default;
}
/** How far an axis's slider is from the axis (the tracked point from the reference point along its
 *  room axis), cm; 0 for an axis without one. At the angle now unless another is given. */
function shiftOf(a, degrees = angleNow(a.cart)) {
  const roomAxis = surveyAxis(a)?.room_axis;
  const cart = survey.carts[a.cart];
  return roomAxis ? trackedOffset(cart?.tracked_point, heading(cart, degrees))[roomAxis] : 0;
}
/** Along the floor the tracked point moves with the angle (its slider's range too). */
const turnsWith = (a) => !!(survey.carts[a.cart]?.tracked_point && rotationOf[a.cart] && ['x', 'y'].includes(surveyAxis(a)?.room_axis));

const pointLines = {};        // cart id -> [[element, () => html]]: lines that follow the angle
/** A cart moved, turned or its tracked point was edited: its sliders and those lines follow. */
function followPoint(cartId) {
  for (const a of AXES) if (a.cart === cartId) controls[a.id]?.follow?.();
  for (const [el, fn] of pointLines[cartId] || []) {
    const html = fn();
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  }
}

/** Several axes at once (a speaker button): setup mode edits the view, live mode asks, then moves the rig. */
function goTo(values, label) {
  if (mode === 'live') return live.applySetup(values, label);
  for (const [id, v] of Object.entries(values)) edited(id, v);
}

const interaction = createInteraction({ renderer, camera, controls: controls3d, targets: carts.targets });

// ══════════════════════════════════════════════════
//  Modes
// ══════════════════════════════════════════════════
// Setup mode by default: talking to the rig, and jumping the view to it, the moment the page
// opens surprises people. ?mode=live opens live mode; the last choice is remembered.
const MODES = {
  live: {
    hint: '<b>The 3D view shows the rig</b> · a control proposes a target, you are asked before anything moves'
        + '<br><b class="red">Red glow</b>: position not known · press <b>Home</b> on that cart’s card first'
        + '<br><b>Dragging carts is off</b> · drag: orbit · wheel: zoom · right-drag: pan',
  },
  setup: {
    hint: '<b>Drag a cart</b> along the floor (the ones that move there)'
        + '<br><b>Drag empty space</b>: orbit · <b>wheel</b>: zoom · <b>right-drag</b>: pan'
        + '<br>This mode <b>never moves the rig</b>',
  },
};

const params = new URLSearchParams(location.search);
let mode = params.get('mode') === 'live' ? 'live'
  : params.get('mode') === 'setup' ? 'setup'
    : (storage.get('mccRoomMode') === 'live' ? 'live' : 'setup');

/** Live mode controller; created after buildPanel() (it needs #livestatus). */
let live = null;

// ══════════════════════════════════════════════════
//  Side panel: mode and status on top, then the tabs (Carts / Setups / Overlays), View at the bottom
// ══════════════════════════════════════════════════
/** Where a room coordinate is measured from, as the side panel says it. */
const FROM = { x: 'from the left wall', y: 'from the Dixie wall', z: 'above the floor' };
const texts = [];             // [element, () => html]: redrawn when the units change
function text(el, fn) { texts.push([el, fn]); el.innerHTML = fn(); return el; }

const TABS = { carts: 'Carts', setups: 'Setups', overlays: 'Overlays' };
const TAB_KEY = 'mccRoomTab';
const OPEN_KEY = 'mccRoomOpenCarts';     // the carts whose card is open
const readOpen = () => { try { return new Set(JSON.parse(storage.get(OPEN_KEY)) || []); } catch { return new Set(); } };
const openCards = readOpen();

const cards = {};             // cart id -> {el, stop, unknown, home}: the card, its flags and Home button
const summaryCells = {};      // axis id -> its value in the closed card's summary line
const redraws = [];           // what else redraws itself when the units change (the speaker buttons)

function buildPanel() {
  const panel = $('#panel');
  panel.innerHTML = `
    <div class="phead">
      <h1>Test room</h1>
      <div class="sub" id="roomsize"></div>
      <div class="modesw" id="modesw">
        <button data-mode="live">Live</button>
        <button data-mode="setup">Setup</button>
      </div>
      <button class="wide chkpos" data-check-positions
        title="Ask every device where each axis is: a position means it is homed. Nothing moves.">Check all positions</button>
      <div id="livestatus"></div>
      <div id="livecarts"></div>
      <div class="tabs" role="tablist">${Object.entries(TABS).map(([k, l]) =>
        `<button role="tab" data-tab="${k}">${l}</button>`).join('')}</div>
    </div>
    <div class="pbody">
      <div class="tab" data-tab="carts" id="carts"></div>
      <div class="tab" data-tab="setups"><div id="modebar"></div></div>
      <div class="tab ovl" data-tab="overlays" id="overlays"></div>
    </div>`;
  const { room } = survey;
  text($('#roomsize'), () => `Room ${length(room.x)} × ${length(room.y)} × ${length(room.z)} · origin: floor, left corner at the Dixie end`);

  const groups = new Map();                       // cart id -> its axes, in axis-table order
  for (const a of AXES) groups.set(a.cart, [...(groups.get(a.cart) || []), a]);
  for (const [cartId, list] of groups) $('#carts').appendChild(makeCard(cartId, list));
  panel.appendChild(makeViewBox());

  panel.querySelectorAll('[role=tab]').forEach((b) => { b.onclick = () => showTab(b.dataset.tab); });
  const tab = storage.get(TAB_KEY);
  showTab(tab in TABS ? tab : 'carts', { remember: false });
}

function showTab(tab, { remember = true } = {}) {
  $('#panel').querySelectorAll('[data-tab]').forEach((el) => {
    const on = el.dataset.tab === tab;
    if (el.getAttribute('role') === 'tab') {
      el.classList.toggle('on', on);
      el.setAttribute('aria-selected', String(on));
    } else {
      el.hidden = !on;
    }
  });
  if (remember) storage.set(TAB_KEY, tab);
}

/**
 * One cart: a card that folds. Closed, its header and one line with every axis's value; open,
 * three blocks: Position (distances and angles), Mechanism (two-position choices), Limits (how
 * far each axis goes, Home, what is estimated, the cart's rules). The speaker cart adds Speakers.
 */
function makeCard(cartId, list) {
  const cart = survey.carts[cartId];
  const card = document.createElement('details');
  card.className = 'card';
  card.dataset.cart = cartId;
  card.open = openCards.has(cartId);
  const estimated = list.some((a) => !a.verified);
  card.innerHTML = `
    <summary>
      <div class="chead"><span class="ctitle">${esc(cart.label)}</span><span class="cdev">${esc(cart.device)}</span>
        <button class="chome" hidden title="Home this cart: its position becomes known">⌂ Home</button>
        <button class="cset" title="This cart's numbers: distances to the walls, firmware positions, rotation radius, …">⚙ Settings</button></div>
      <div class="cflags">
        <span class="cflag unknown" hidden>⚠ Position unknown</span>
        <span class="cflag stop" hidden>⛔ No rotation here</span>
        ${estimated ? '<span class="cflag est" title="Some axes are not measured yet: 3D and simulation only">estimated</span>' : ''}
      </div>
      <div class="csum">${list.map((a) => `<span>${esc(a.short)} <b data-sum="${esc(a.id)}">—</b></span>`).join(' ')}</div>
    </summary>`;
  card.querySelectorAll('[data-sum]').forEach((el) => { summaryCells[el.dataset.sum] = el; });
  cards[cartId] = {
    el: card, stop: card.querySelector('.cflag.stop'), unknown: card.querySelector('.cflag.unknown'),
    home: card.querySelector('.chome'),
  };
  cards[cartId].home.onclick = (e) => {
    e.preventDefault();                  // a button in the summary: do not fold the card
    live.homeCart(cartId, cart.label);
  };
  card.querySelector('.cset').onclick = (e) => {
    e.preventDefault();
    openCartSettings({ cart, survey });
  };
  card.addEventListener('toggle', () => {
    if (card.open) openCards.add(cartId); else openCards.delete(cartId);
    storage.set(OPEN_KEY, JSON.stringify([...openCards]));
  });

  const block = (title) => {
    const el = document.createElement('div');
    el.className = 'blk';
    el.innerHTML = `<h3>${title}</h3>`;
    card.appendChild(el);
    return el;
  };
  const line = (host, cls, fn) => {
    const el = document.createElement('div');
    el.className = cls;
    host.appendChild(el);
    return text(el, fn);
  };

  const moving = list.filter((a) => a.unit !== 'choice');
  const choices = list.filter((a) => a.unit === 'choice');

  const position = block('Position');
  line(position, 'cref', () => (cart.tracked_point
    ? `Sliders set: <b>${esc(cart.tracked_point.label)}</b> (the axes move: ${esc(cart.reference)})`
    : `Point: ${esc(cart.reference)}`));
  const fixed = Object.entries(cart.fixed || {});
  if (fixed.length) line(position, 'cref', () => `Fixed: ${fixed.map(([axis, f]) => `${axis} ${length(f.at)} ${FROM[axis]}${
    f.estimated ? ' <span class="est">(estimated)</span>' : ''}`).join(' · ')}`);
  for (const a of moving) position.appendChild(makeSlider(a));

  if (cart.tracked_point) {
    const editor = makePointEditor(cartId);
    block('Tracked point').appendChild(editor.el);
    redraws.push(editor.render);
  }

  if (cart.model === 'speakers') {
    const speakers = createSpeakers({
      cart, go: goTo, settings: (height) => openCartSettings({ cart, survey, focus: 'speakers', height }),
    });
    block('Speakers').appendChild(speakers.el);
    redraws.push(speakers.render);
  }

  if (choices.length) {
    const mechanism = block('Mechanism');
    for (const a of choices) mechanism.appendChild(makeChoice(a));
  }

  const limits = block('Limits');
  for (const a of list) {
    const fn = () => `<span class="lname">${esc(a.short)}</span> ${a.unit === 'choice' ? choiceNote(a) : sliderNote(a)}`;
    const el = line(limits, 'lline', fn);
    el.dataset.axis = a.id;
    if (turnsWith(a)) (pointLines[cartId] ||= []).push([el, fn]);
  }
  if (cart.rotation_radius != null) {
    const fn = () => `<span class="lname">Rotation radius</span> ${length(cart.rotation_radius)}${
      cart.rotation_estimated ? ' · <span class="est">estimated</span>' : ''}`;
    (pointLines[cartId] ||= []).push([line(limits, 'lline', fn), fn]);
  }
  ruleLines[cartId] = survey.rules.filter((r) => ruleCarts(r).includes(cartId)).map((r) => {
    const el = document.createElement('div');
    el.className = 'crule';
    el.title = r.reason;
    limits.appendChild(el);
    return [el, r];
  });
  paintRules(cartId);
  return card;
}

/** Where a cart must not turn, now: the no-rotation zones its reference point is in. */
const stopsNow = (cartId) => rotationStops(survey.carts[cartId], carts.position(cartId), survey.room);
const WALL_NAMES = { left: 'left wall', right: 'right wall', dixie: 'Dixie wall', elevator: 'camera elevator wall' };
const stopText = (z) => `${length(z.cm)} or less from the ${WALL_NAMES[z.wall]}`;

/** A cart's rule lines; a no-rotation rule is lit while the cart is in one of its zones, and the
 *  card's header says so (it shows while the card is closed). */
function paintRules(cartId) {
  const lines = ruleLines[cartId];
  if (!lines) return;                            // the panel is not built yet
  const stops = stopsNow(cartId);
  for (const [el, r] of lines) {
    const here = stops.filter((z) => z.rule === r.id);
    el.classList.toggle('dim', r.kind === 'no-rotation' && !here.length);
    el.innerHTML = `⛔ ${esc(r.label)}${here.length ? ` · <b>here now</b>: ${esc(here.map(stopText).join(', '))}` : ''}`;
  }
  const flag = cards[cartId].stop;
  flag.hidden = !stops.length;
  flag.title = stops.map((z) => `${z.label}: ${stopText(z)}`).join('\n');
}

/** An axis's line under Limits: how far it goes, where Home leaves it, whether it is measured.
 *  With a tracked point: where that point goes (along the floor: at the angle now; Home: at 0°). */
/** How the heading h of the tracked point formula comes from the angle: nothing when h is the angle. */
function headingText(cart) {
  const h0 = heading(cart, 0), sense = heading(cart, 1) - h0;
  return h0 === 0 && sense === 1 ? '' : ` · h = ${h0}° ${sense > 0 ? '+' : '−'} angle`;
}

function sliderNote(a) {
  const s = surveyAxis(a);
  const f = fmt.by(a.unit);
  const sh = shiftOf(a);
  const range = a.unit === 'deg' ? `${f(a.min)} … ${f(a.max)}` : lengthRange(a.min + sh, a.max + sh);
  const parts = [a.max > a.min ? range : `Stays at ${f(a.min + sh)}${s?.at_max === null ? ': its far end is not measured' : ''}`];
  if (turnsWith(a)) parts[0] += ` at ${fmt.deg(angleNow(a.cart))}`;
  if (a.home_position !== null) parts.push(`Home ${f(a.home_position + shiftOf(a, 0))}`);
  if (s?.zero) {
    parts.push(`0° faces the ${WALL_NAMES[s.zero.wall]}, +90° the ${WALL_NAMES[s.plus_90.wall]}${
      s.zero.estimated || s.plus_90.estimated ? ' <span class="est">estimated</span>' : ''}`);
  }
  if (!a.verified) parts.push('<span class="est">estimated: 3D and simulation only</span>');
  return parts.join(' · ');
}

/** A choice's line under Limits: its options, the one Home leaves, whether its places are measured. */
function choiceNote(a) {
  const choice = survey.carts[a.cart].choices[a.id.split('.')[1]];
  const parts = [Object.keys(a.options).map(esc).join(' / ')];
  if (choice.home) parts.push(`Home ${esc(choice.home)}`);
  const places = Object.values(choice.at).flatMap((at) => Object.values(at));
  if (places.some((p) => p.estimated)) parts.push('<span class="est">positions estimated: 3D only</span>');
  if (!a.verified) parts.push('<span class="est">estimated: 3D and simulation only</span>');
  return parts.join(' · ');
}

/** What an axis shows, in its row and in its card's summary; live mode adds "~" / "?" and a title. */
function readout(id, out) {
  return (value, { title = '', estimated = false } = {}) => {
    for (const el of [out, summaryCells[id]]) {
      el.textContent = value;
      el.title = title;
      el.classList.toggle('est', estimated);
    }
  };
}

/**
 * Where a typed value may go: [low, high] of the axis (reference point), its travel narrowed by the
 * order rules it is in (the others staying), and why when a rule narrows it.
 */
function typedRange(a) {
  const [low, high] = orderBounds(survey, a.id, axisValues());
  const lo = Math.max(a.min, low ?? -Infinity), hi = Math.min(a.max, high ?? Infinity);
  const rules = lo > a.min || hi < a.max
    ? ORDER_RULES.filter((r) => orderAxes(survey, r).includes(a.id)).map((r) => r.label) : [];
  return { lo, hi, rules };
}

/** A typed number (the units shown; where the slider shows it: the tracked point), on its step
 *  (0.1 cm, 1°) -> the axis's value; {problem} when it is not a number or out of typedRange. */
function typedValue(a, text) {
  const n = parseFloat(String(text).replace(',', '.'));
  if (!Number.isFinite(n)) return { problem: 'Type a number' };
  const sh = shiftOf(a);
  const shown = a.unit === 'deg' ? Math.round(n) : Math.round(toCm(n) * 10) / 10;
  const v = Math.round((shown - sh) * 1e4) / 1e4;           // as the slider sets it
  const { lo, hi, rules } = typedRange(a);
  if (v >= lo - 1e-9 && v <= hi + 1e-9) return { v: Math.min(hi, Math.max(lo, v)) };
  const range = a.unit === 'deg' ? `${fmt.deg(lo)} … ${fmt.deg(hi)}` : lengthRange(lo + sh, hi + sh);
  return { problem: `${a.label}: ${range}${rules.length ? ` (${rules.join(' · ')})` : ''}` };
}

/**
 * A distance or angle: readout + slider + (live mode) target hint. Its value is the axis's (the
 * reference point); a cart with a tracked point shows and sets that point instead, so the slider
 * sits `shiftOf(a)` further, and its range moves with the angle. Click the readout to type a value
 * (Enter or clicking away sets it, Esc leaves it): only inside typedRange, as the slider; live mode
 * asks first.
 */
function makeSlider(a) {
  const roomAxis = surveyAxis(a)?.room_axis;
  const wrap = document.createElement('div');
  wrap.className = 'ctl';
  wrap.dataset.id = a.id;
  wrap.innerHTML = `
    <div class="row"><span class="name">${esc(a.short)}${roomAxis ? ` <em>${FROM[roomAxis]}</em>` : ''}</span>
      <span class="val" title="Click to type">—</span><span class="vin" hidden><input type="text" inputmode="decimal"><i></i></span></div>
    <input type="range">
    <div class="tgt" hidden></div>`;
  const el = wrap.querySelector('input[type=range]');
  const tgt = wrap.querySelector('.tgt');
  const out = wrap.querySelector('.val');
  const box = wrap.querySelector('.vin');
  const typed = box.querySelector('input');
  const show = fmt.by(a.unit);
  const format = (v) => show(v + shiftOf(a));
  el.step = a.unit === 'deg' ? 1 : 0.1;
  const fixed = !(a.max > a.min);
  let value = a.default;                 // the axis's value (reference point)
  let drawn = '';                        // what the input shows now: "shift value"

  /** The input shows value + shift, inside min + shift … max + shift. */
  function sync() {
    const sh = shiftOf(a);
    if (drawn === `${sh} ${value}`) return false;
    drawn = `${sh} ${value}`;
    el.min = a.min + sh; el.max = a.max + sh; el.value = value + sh;
    return true;
  }

  const c = {
    id: a.id, unit: a.unit, wrap, tgt, format,
    readout: readout(a.id, wrap.querySelector('.val')),
    get value() { return value; },
    /** control + 3D: setup mode and loading a setup */
    set(v) { value = v; sync(); c.refresh(); carts.apply(a.id, value); },
    /** control only: live mode shows the rig here */
    show(v) { value = v; sync(); },
    /** the cart turned or its tracked point changed: the slider follows (not under a hand) */
    follow() { if (!c.touching() && sync() && mode === 'setup') c.refresh(); },
    disable(off) { el.disabled = fixed || off; },
    touching: () => document.activeElement === el || !tgt.hidden || !box.hidden,
    refresh() { c.readout(format(value)); },
  };

  el.addEventListener('input', () => {
    value = Math.round((parseFloat(el.value) - shiftOf(a)) * 1e4) / 1e4;
    drawn = '';
    if (mode === 'setup') { edited(a.id, value); return; }
    // Live mode: the slider only picks a target; the 3D view does not move
    tgt.hidden = false;
    tgt.innerHTML = `Target <b>${esc(format(value))}</b> — you are asked when you let go`;
  });
  // Ask on "change" (let go), not on every "input" step
  el.addEventListener('change', async () => {
    if (mode !== 'live') return;
    await live.requestMove(a.id, c.value);
    tgt.hidden = true;
  });

  // Typing a value: in the units shown, where the slider shows it
  out.addEventListener('click', () => {
    if (el.disabled) return;
    const shown = value + shiftOf(a);
    typed.value = a.unit === 'deg' ? String(Math.round(shown))
      : String(getUnits() === 'm' ? Math.round(shown * 10) / 1000 : Math.round(shown * 10) / 10);
    box.querySelector('i').textContent = a.unit === 'deg' ? '°' : getUnits();
    out.hidden = true; box.hidden = false;
    typed.classList.remove('bad');
    typed.focus(); typed.select();
  });
  const leave = () => { box.hidden = true; out.hidden = false; };
  /** Set what is typed; a problem keeps the box open (Enter) or leaves the value as it was (away). */
  function enter(away = false) {
    const r = typedValue(a, typed.value);
    if (r.problem) {
      toast(r.problem, 'warn');
      if (away) leave(); else typed.classList.add('bad');
      return;
    }
    leave();
    if (Math.abs(r.v - value) < 1e-9) return;
    if (mode === 'setup') edited(a.id, r.v);
    else live.requestMove(a.id, r.v);
  }
  typed.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); enter(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); leave(); }
  });
  typed.addEventListener('input', () => typed.classList.remove('bad'));
  typed.addEventListener('blur', () => { if (!box.hidden) enter(true); });

  controls[a.id] = c;
  c.disable(false);
  c.set(a.default);
  return wrap;
}

/** A choice: one button per option */
function makeChoice(a) {
  const wrap = document.createElement('div');
  wrap.className = 'ctl choice';
  wrap.dataset.id = a.id;
  const by = Object.entries(a.by || {});
  wrap.innerHTML = `
    <div class="row"><span class="name">${esc(a.short)}</span><span class="val">—</span></div>
    <div class="views seg">${Object.keys(a.options).map((o) => `<button data-option="${esc(o)}">${esc(o)}</button>`).join('')}</div>
    <div class="tgt" hidden></div>
    ${by.length ? `<div class="note">${by.map(([o, other]) => `${esc(o)}: by setting ${esc(byId[other]?.short || other)}`).join(' · ')}</div>` : ''}`;
  const tgt = wrap.querySelector('.tgt');
  const buttons = [...wrap.querySelectorAll('[data-option]')];
  let value = a.default;
  const mark = (v) => buttons.forEach((b) => b.classList.toggle('on', b.dataset.option === v));

  const c = {
    id: a.id, unit: a.unit, wrap, tgt, format: fmt.by('choice'),
    readout: readout(a.id, wrap.querySelector('.val')),
    get value() { return value; },
    set(v) { value = v; mark(v); c.refresh(); carts.apply(a.id, v); },
    show(v) { value = v; mark(v); },
    disable(off) { buttons.forEach((b) => { b.disabled = off; }); },
    touching: () => false,
    refresh() { c.readout(c.format(value)); },
  };
  for (const b of buttons) {
    b.onclick = () => {
      if (mode === 'setup') edited(a.id, b.dataset.option);
      else live.requestMove(a.id, b.dataset.option);
    };
  }
  controls[a.id] = c;
  c.set(a.default);
  return wrap;
}

/**
 * What the Tracked point block edits: key (as PATCH /api/room/survey/carts/<id> takes it) ->
 * label, lowest value (cm), read / write on the survey cart, estimated?, where it comes from.
 * The highest is 500 cm (EDIT_LIMITS in mcc/room/survey.py).
 */
const POINT_FIELDS = {
  'tracked_point.distance': {
    label: 'From the centre', min: 0,
    get: (c) => c.tracked_point.distance.value,
    put: (c, v) => { c.tracked_point.distance.value = v; },
    est: (c) => c.tracked_point.distance.estimated, basis: (c) => c.tracked_point.distance.basis,
  },
  'tracked_point.above': {
    label: 'Above the centre', min: -500,
    get: (c) => c.tracked_point.above.value,
    put: (c, v) => { c.tracked_point.above.value = v; },
    est: (c) => c.tracked_point.above.estimated, basis: (c) => c.tracked_point.above.basis,
  },
};
const POINT_MAX = 500;

/**
 * A cart's tracked point: the formula, its numbers (typed in the page's units) and where it is now.
 * Typing redraws the view at once (nothing is saved); Save writes the changes to the control center
 * after a confirmation, Undo goes back to what is saved.
 */
function makePointEditor(cartId) {
  const cart = () => survey.carts[cartId];          // replaced by the answer of a save
  const keys = Object.keys(POINT_FIELDS).filter((k) => POINT_FIELDS[k].get(cart()) != null);
  const savedValues = () => Object.fromEntries(keys.map((k) => [k, POINT_FIELDS[k].get(cart())]));
  let saved = savedValues();
  const el = document.createElement('div');
  el.className = 'tpe';

  const changed = () => keys.filter((k) => Math.abs(POINT_FIELDS[k].get(cart()) - saved[k]) > 1e-9);
  const where = () => `Now <b>${triple(carts.objects[cartId].at())}</b> at ${fmt.deg(angleNow(cartId))}`;

  function render() {
    const u = getUnits();
    el.innerHTML = `
      <div class="tpf" title="h: where it faces, 0 the Dixie wall, 90 the right wall">
        x = centre + d·sin(h) · y = centre − d·cos(h) · z = centre + above${headingText(cart())}</div>
      ${keys.map((k) => {
        const f = POINT_FIELDS[k];
        return `<label class="tprow" title="${esc(f.basis(cart()) || '')}">
          <span>${f.label}${f.hint ? ` <em>${f.hint}</em>` : ''}${f.est(cart()) ? ' <span class="est">estimated</span>' : ''}</span>
          <input type="number" step="any" data-k="${k}" value="${fromCm(f.get(cart()))}"><i>${u}</i></label>`;
      }).join('')}
      <div class="tpnow"></div>
      <div class="views tpacts">
        <button class="primary" data-a="save" title="Write it to mcc/rig_survey.json on the control center">Save…</button>
        <button data-a="undo">Undo</button>
      </div>`;
    const now = el.querySelector('.tpnow');
    const fn = () => where();
    now.innerHTML = fn();
    pointLines[cartId] = [...(pointLines[cartId] || []).filter(([x]) => x.isConnected), [now, fn]];
    el.querySelectorAll('input[data-k]').forEach((input) => { input.oninput = () => typed(input); });
    el.querySelector('[data-a=save]').onclick = save;
    el.querySelector('[data-a=undo]').onclick = undo;
    paintButtons();
  }

  function paintButtons() {
    const n = changed().length;
    el.querySelector('[data-a=save]').disabled = !n;
    el.querySelector('[data-a=undo]').disabled = !n;
    el.classList.toggle('dirty', n > 0);
  }

  /** A number was typed: draw it at once (an empty or out-of-range field waits). */
  function typed(input) {
    const f = POINT_FIELDS[input.dataset.k];
    const v = toCm(parseFloat(input.value));
    const bad = !Number.isFinite(v) || v < f.min || v > POINT_MAX;
    input.classList.toggle('bad', bad);
    input.title = bad ? `Between ${length(f.min)} and ${length(POINT_MAX)}` : '';
    if (bad) return;
    f.put(cart(), Math.round(v * 100) / 100);
    redrawCart();
  }

  function redrawCart() {
    carts.refresh(cartId);
    paintButtons();
  }

  function undo() {
    for (const k of keys) POINT_FIELDS[k].put(cart(), saved[k]);
    render();
    redrawCart();
  }

  async function save() {
    const list = changed();
    if (!list.length) return;
    const yes = await confirmBox({
      title: `Save the tracked point of ${cart().label}?`,
      html: `<div class="mvlist">${list.map((k) => `<div><span>${POINT_FIELDS[k].label}</span>
          <span>${length(saved[k])} → <b>${length(POINT_FIELDS[k].get(cart()))}</b></span></div>`).join('')}</div>
        <div class="bxnote">Written to <code>mcc/rig_survey.json</code> on the control center (commit it to keep it):
          the 3D room, setups and ACQUA use it from then on. A changed value is no longer marked estimated.
          Nothing on the rig moves.</div>`,
      ok: 'Save', cancel: 'Keep editing',
    });
    if (!yes) return;
    const body = {};
    for (const k of list) {
      const [head, sub] = k.split('.');
      const v = POINT_FIELDS[k].get(cart());
      if (sub) (body[head] ||= {})[sub] = v; else body[head] = v;
    }
    let r;
    try {
      r = await jsonFetch(`/api/room/survey/carts/${encodeURIComponent(cartId)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    } catch (e) { r = { error: String(e.message || e) }; }
    if (!isOk(r)) {
      await alertBox({ title: 'Not saved', html: `<div class="bxnote warn">${esc(errorText(r, 'The control center did not save it'))}</div>` });
      return;
    }
    Object.assign(cart(), r.survey.carts[cartId]);      // same object: the 3D model reads it too
    saved = savedValues();
    render();
    redrawCart();
    texts.forEach(([x, fn]) => { x.innerHTML = fn(); });    // "estimated" marks
    toast(`Saved: ${cart().label} tracked point`);
  }

  render();
  return { el, render };
}

/** The camera presets, under the tabs: always in reach. */
function makeViewBox() {
  const v = document.createElement('div');
  v.className = 'pfoot';
  v.innerHTML = `<span class="lbl">View</span>
    <div class="views">
      <button data-view="iso">Iso</button>
      <button data-view="top">Top</button>
      <button data-view="front">Front</button>
      <button data-view="side">Side</button>
    </div>`;

  const VIEWS = {
    iso: { pos: C.camera.position, target: C.camera.target },
    top: { pos: [0, 9.5, 0.01], target: [0, 0, 0] },
    front: { pos: [0, 1.3, 8.4], target: [0, 1.1, 0] },
    side: { pos: [8.4, 1.5, 0], target: [0, 1.1, 0] },
  };
  v.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => {
    const p = VIEWS[b.dataset.view];
    camera.position.set(...p.pos);
    controls3d.target.set(...p.target);
  }));
  return v;
}

// ══════════════════════════════════════════════════
//  Mode bar: setups
// ══════════════════════════════════════════════════
let setupCache = [];
let editing = null;         // the saved setup being edited in setup mode
let example = null;         // the read-only example loaded last (shown so it is clear why Save makes a copy)

async function refreshSetups() {
  try { setupCache = await listSetups(); } catch { setupCache = []; }
  renderModeBar();
}

/** Every axis at its Home position (or its lowest), in the list as a built-in entry. */
const DEFAULT_ID = '__default__';
const shortName = (n) => (n.length > 42 ? n.slice(0, 41) + '…' : n);

function setupOptions(selected, { withDefault = true } = {}) {
  const opts = ['<option value="">Choose a setup…</option>'];
  if (withDefault) {
    opts.push('<optgroup label="Built in">',
      `<option value="${DEFAULT_ID}"${selected === DEFAULT_ID ? ' selected' : ''}>Home positions (rig_survey.json)</option>`,
      '</optgroup>');
  }
  const groups = new Map();
  for (const s of setupCache) {
    const g = s.readonly ? `Examples · ${s.group || 'library'}` : 'Saved setups';
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(s);
  }
  for (const [g, list] of groups) {
    opts.push(`<optgroup label="${esc(g)}">`);
    for (const s of list) {
      opts.push(`<option value="${esc(s.id)}"${s.id === selected ? ' selected' : ''}>`
        + `${esc(shortName(s.name))}${s.source === 'live' ? ' · from rig' : ''}`
        + `${s.problems?.length ? ` · ⚠ ${s.problems.length}` : ''}</option>`);
    }
    opts.push('</optgroup>');
  }
  return opts.join('');
}

const defaultSetup = () => ({
  id: DEFAULT_ID, name: 'Home positions',
  axes: Object.fromEntries(AXES.map((a) => [a.id, a.default])),
});

const pickSetup = (id) => (id === DEFAULT_ID ? defaultSetup() : setupCache.find((x) => x.id === id));

/** What to know about a setup before using it: its problems on the rig as measured now (the server
 *  checks every setup each time it lists them: mcc/room/review.py) and the notes it carries (values
 *  changed when it was converted to room coordinates). */
const notesList = (cls, title, items) => (items?.length ? `<details class="warns ${cls}" open>
  <summary>${title}</summary><ul>${items.map((w) => `<li>${esc(w)}</li>`).join('')}</ul></details>` : '');
const notesBox = (s) => notesList('bad', `⛔ ${s?.problems?.length} problems on the rig as measured now`, s?.problems)
  + notesList('', `⚠ ${s?.warnings?.length} values changed when this setup was converted`, s?.warnings);
/** The picked setup's notes under a setup picker. */
const showNotes = (select, box) => { const update = () => { box.innerHTML = notesBox(pickSetup(select.value)); }; select.onchange = update; update(); };

/** Has the view moved away from this setup (its axes, as Load puts them, or its overlays)? */
function changedSince(s) {
  const now = snapshotAxes();
  const moved = Object.entries(s.axes || {}).some(([id, v]) => controls[id]
    && (typeof v === 'number' ? Math.abs(now[id] - v) > 0.005 : now[id] !== v));
  return moved || JSON.stringify(overlays.getConfig()) !== JSON.stringify({ ...emptyOverlays(), ...s.overlays });
}

function renderModeBar() {
  const bar = $('#modebar');
  bar.className = 'group modebar';
  if (mode === 'setup') {
    bar.innerHTML = `<h2>Setups</h2>
      ${editing ? `<div class="editing">Editing <b>${esc(editing.name)}</b></div>` : ''}
      ${!editing && example ? `<div class="editing">Example <b>${esc(example.name)}</b> (read only):
        save a copy to keep changes</div>` : ''}
      <button class="wide primary" id="mb-save">${editing ? 'Update this setup' : 'Save current setup…'}</button>
      ${editing ? '<button class="wide" id="mb-saveas">Save as a new setup…</button>' : ''}
      <label class="lbl">Load positions into the view</label>
      <select id="mb-pick">${setupOptions(editing?.id || example?.id)}</select>
      <div id="mb-notes"></div>
      <div class="views">
        <button id="mb-load">Load</button>
        <button id="mb-moves" title="Each axis's firmware position, in the order Apply moves them">Moves</button>
        ${editing || example ? `<button id="mb-reset" title="Back to &quot;${esc((editing || example).name)}&quot; as saved">Reset</button>` : ''}
        ${editing ? '<button id="mb-delete">Delete</button>' : ''}
      </div>
      <div class="lim">This mode only changes the view. To move the rig, switch to Live and apply a setup.</div>`;

    $('#mb-save').onclick = async () => {
      const s = await saveCurrent(snapshotAxes(), { existing: editing, overlays: overlays.getConfig() });
      if (s) { editing = s; await refreshSetups(); }
    };
    const saveas = $('#mb-saveas');
    if (saveas) saveas.onclick = async () => {
      const s = await saveCurrent(snapshotAxes(), { overlays: overlays.getConfig() });
      if (s) { editing = s; await refreshSetups(); }
    };
    const del = $('#mb-delete');
    if (del) del.onclick = async () => {
      if (await removeSetup(editing)) { editing = null; await refreshSetups(); }
    };
    showNotes($('#mb-pick'), $('#mb-notes'));
    $('#mb-load').onclick = () => {
      const id = $('#mb-pick').value;
      if (!id) { toast('Choose a setup first', 'warn'); return; }
      const s = pickSetup(id);
      if (!s) { toast('Setup not found', 'warn'); return; }
      loadIntoView(s);
    };
    const reset = $('#mb-reset');
    if (reset) reset.onclick = async () => {
      const base = editing || example;
      await refreshSetups();                      // the last saved version
      const s = pickSetup(base.id);
      if (!s) { toast('Setup not found', 'warn'); return; }
      if (!changedSince(s)) { toast('Nothing changed since it was saved'); return; }
      if (!await confirmBox({ title: `Back to "${s.name}"?`, ok: 'Reset',
        html: '<div class="bxnote">Undoes what moved since it was saved. Only the view changes.</div>' })) return;
      loadIntoView(s);
    };
    $('#mb-moves').onclick = () => {
      const s = pickSetup($('#mb-pick').value);
      if (!s) { toast('Choose a setup first', 'warn'); return; }
      showMoves(s, { axes: byId, cartName: (id) => survey.carts[id]?.label || id, rules: survey.rules });
    };
    return;
  }

  // Live mode: apply a saved setup to the rig, or save where the rig is now.
  bar.innerHTML = `<h2>Apply a setup to the rig</h2>
    <select id="mb-apply-pick">${setupOptions(null)}</select>
    <div id="mb-notes"></div>
    <button class="wide primary" id="mb-apply">Apply to the rig…</button>
    <button class="wide" id="mb-savelive">Save the rig position as a setup…</button>
    <div class="lim">Axes move one at a time, in the order of the axis table; you see the list first.</div>`;
  showNotes($('#mb-apply-pick'), $('#mb-notes'));
  $('#mb-apply').onclick = () => {
    const id = $('#mb-apply-pick').value;
    if (!id) { toast('Choose a setup first', 'warn'); return; }
    const s = pickSetup(id);
    if (!s) { toast('Setup not found', 'warn'); return; }
    overlays.setConfig(s.overlays || emptyOverlays());
    live.applySetup(s.axes || {}, s.name, s.problems || []);
  };
  $('#mb-savelive').onclick = async () => {
    const s = await saveFromLive(live.positions, overlays.getConfig());
    if (s) await refreshSetups();
  };
}

/** Put a setup into the view (setup mode). */
function loadIntoView(s) {
  const r = applyToScene(s, controls);
  overlays.setConfig(s.overlays || emptyOverlays());
  // Not a setup that can be overwritten (Home positions, examples): Save creates a new one
  editing = s.id === DEFAULT_ID || s.readonly ? null : s;
  example = s.readonly ? s : null;
  renderModeBar();
  const broken = orderBroken(axisValues());
  toast(`Loaded "${s.name}" (${r.applied.length} axes`
    + (r.absent.length ? `, ${r.absent.length} not in it` : '') + ')'
    + (s.problems?.length ? `: ${s.problems.length} problems on the rig as measured now` : '')
    + (s.warnings?.length ? `: ${s.warnings.length} values changed when it was converted` : '')
    + (broken.length ? `. It breaks ${broken.join(' and ')}: the rig refuses it` : ''),
  s.problems?.length || s.warnings?.length || broken.length ? 'warn' : 'ok', broken.length ? 8000 : 3600);
}

// ══════════════════════════════════════════════════
//  Live mode: which carts' positions are known
// ══════════════════════════════════════════════════
/** An axis that does a choice's option (a table's height opens it) does not say where the cart is
 *  while that choice is at an option with its own command (the table folded). */
const idleBy = (a, snap) => AXES.some((c) => c.unit === 'choice' && Object.values(c.by || {}).includes(a.id)
  && snap.axes[c.id]?.known && c.options[snap.axes[c.id].value]);
/** The axes of a cart that report no position: not homed since the Arduino restarted, or (no home
 *  switch: the camera elevator; a choice without a Home option: the Dixie camera) not moved since. */
const unknownAxes = (cartId, snap) => AXES.filter((a) => a.cart === cartId && snap.axes[a.id]
  && !snap.axes[a.id].known && !idleBy(a, snap));
/** What makes an axis known: Home, or (nothing to home) its first move. */
const knownBy = (a, snap) => (snap.axes[a.id].homed ? `${a.label}: known after its first move (nothing to home)`
  : `${a.label}: not homed since its Arduino restarted`);

/**
 * After every live repaint (snap null: live mode is off). A cart whose position is not known glows
 * red, its card says so and its Home button stands out; the line under the status lists them, each
 * a link to its card.
 */
function paintCarts(snap) {
  const host = $('#livecarts');
  const unknown = [];
  for (const [cartId, card] of Object.entries(cards)) {
    const axes = snap?.axes ? unknownAxes(cartId, snap) : [];
    const bad = axes.length > 0;
    const home = axes.some((a) => !snap.axes[a.id].homed);
    if (bad) unknown.push(cartId);
    carts.setAlert(cartId, bad);
    card.el.classList.toggle('unknown', bad);
    card.unknown.hidden = !bad;
    card.unknown.textContent = home ? '⚠ Position unknown: Home first' : '⚠ Position unknown: move it once';
    card.unknown.title = axes.map((a) => knownBy(a, snap)).join('\n');
    card.home.hidden = !snap?.axes;
    card.home.disabled = !!live?.busy;
    card.home.classList.toggle('urgent', home);
  }
  if (!snap?.axes) { host.innerHTML = ''; host.dataset.html = ''; return; }
  const html = unknown.length
    ? `<div class="lvcarts bad"><b>⚠ ${unknown.length} cart${unknown.length > 1 ? 's' : ''}: position unknown</b>
        <div>${unknown.map((id) => `<button data-cart="${esc(id)}">${esc(survey.carts[id].label)}</button>`).join('')}</div>
        <div class="sub">Red in the view: press <b>Home</b> on its card. Nothing to home: known after its first move.</div></div>`
    : '<div class="lvcarts ok"><b>✓ Every cart’s position is known</b></div>';
  if (host.dataset.html === html) return;
  host.innerHTML = html;
  host.dataset.html = html;
  host.querySelectorAll('[data-cart]').forEach((b) => {
    b.onclick = () => {
      showTab('carts');
      const card = cards[b.dataset.cart].el;
      card.open = true;
      card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    };
  });
}

function paintModeButtons() {
  $('#modesw')?.querySelectorAll('[data-mode]').forEach((b) => {
    b.classList.toggle('on', b.dataset.mode === mode);
  });
}

/** Every axis's value in the view, for saving (cm to 0.01, a choice's option) */
function snapshotAxes() {
  return Object.fromEntries(Object.values(controls).map((c) => [c.id,
    typeof c.value === 'number' ? Math.round(c.value * 100) / 100 : c.value]));
}

// ══════════════════════════════════════════════════
//  Overlays panel: circles, distances, marker points (room cm, typed in the page's units)
// ══════════════════════════════════════════════════
const OBJECTS = carts.objects;
// a setup's point hangs from an object's anchor, whatever key point is picked to measure from
const OBJECT_OPTIONS = () => Object.entries(OBJECTS)
  .map(([k, o]) => `<option value="${k}">${esc(o.label)}</option>`).join('');
const REF_OPTIONS = () => overlays.refs()
  .map((r) => `<option value="${esc(r.ref)}">${esc(r.label)}</option>`).join('');
const num = (sel) => parseFloat($(sel).value);

function renderOverlayPanel() {
  const host = $('#overlays');
  if (!host) return;
  const cfg = overlays.getConfig();
  const u = getUnits();
  const row = (kind, i, html) => `<div class="ovrow"><span>${html}</span>
    <button class="x" data-del="${kind}:${i}" title="Remove">×</button></div>`;
  const opened = new Set([...host.querySelectorAll('details[open]')].map((d) => d.dataset.k));

  host.innerHTML = `<h2>Setup overlays</h2>
    <div class="lim">Circles, points and pinned distances that belong to this setup: saved with it,
      nothing on the rig moves. Choose what to see with <b>Show</b> at the top left of the view.</div>

    <div class="ovlist">
      <div class="ovh">Circles</div>
      ${cfg.circles.map((c, i) => row('circles', i, `${esc(overlays.refLabel(c.at))} · ${c.radii.map(length).join(' / ')}${
        c.span === 'half' ? ' · half' : ''}${c.level === 'mouth' ? ' · mouth height' : ''}${c.label ? ` · ${esc(c.label)}` : ''}`)).join('')
        || '<div class="ovnone">None</div>'}
      <div class="ovh">Distances</div>
      ${cfg.distances.map((d, i) => row('distances', i,
        `${esc(overlays.refLabel(d.from))} → ${esc(overlays.refLabel(d.to))}`)).join('') || '<div class="ovnone">None</div>'}
      <div class="ovh">Points</div>
      ${cfg.points.map((p, i) => row('points', i, `${esc(p.label || p.id)} · on ${esc(OBJECTS[p.on]?.label || p.on)}
        (${p.offset.map(fromCm).join(', ')} ${u})`)).join('') || '<div class="ovnone">None</div>'}
    </div>

    <details data-k="circle"><summary>Add a circle</summary>
      <label class="lbl">Centre</label><select id="oc-at">${REF_OPTIONS()}</select>
      <label class="lbl">Radii (${u}, comma separated)</label><input id="oc-radii" value="${[100, 150].map(fromCm).join(', ')}">
      <div class="ov2">
        <select id="oc-span"><option value="full">Full circle</option><option value="half">Half, towards HATS</option></select>
        <select id="oc-level"><option value="anchor">At the centre's height</option><option value="mouth">At HATS mouth height</option></select>
      </div>
      <label class="lbl">Label (optional)</label><input id="oc-label" placeholder="e.g. Talker circles">
      <button class="wide" id="oc-add">Add circle</button>
    </details>
    <details data-k="distance"><summary>Pin a distance</summary>
      <div class="ov2"><select id="od-from">${REF_OPTIONS()}</select><select id="od-to">${REF_OPTIONS()}</select></div>
      <button class="wide" id="od-add">Pin distance</button>
    </details>
    <details data-k="point"><summary>Add a point</summary>
      <label class="lbl">Label</label><input id="op-label" placeholder="e.g. DUT">
      <div class="ov2">
        <select id="op-on">${OBJECT_OPTIONS()}</select>
        <select id="op-style">${Object.entries(POINT_STYLES).map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select>
      </div>
      <label class="lbl">Offset from the object (${u}): x to the right wall · y to the elevator · z up</label>
      <div class="ov3"><input id="op-x" type="number" step="any" value="0"><input id="op-y" type="number" step="any" value="0">
        <input id="op-z" type="number" step="any" value="0"></div>
      <button class="wide" id="op-add">Add point</button>
    </details>
    <button class="wide" id="ov-clear"${cfg.points.length + cfg.circles.length + cfg.distances.length ? '' : ' disabled'}>Clear all overlays</button>`;

  host.querySelectorAll('details').forEach((d) => { if (opened.has(d.dataset.k)) d.open = true; });
  host.querySelectorAll('[data-del]').forEach((b) => {
    b.onclick = () => { const [kind, i] = b.dataset.del.split(':'); overlays.remove(kind, +i); };
  });
  $('#od-to').selectedIndex = Math.min(1, $('#od-to').options.length - 1);

  $('#oc-add').onclick = () => {
    const radii = parseRadii($('#oc-radii').value);
    if (!radii.length) { toast(`Give at least one radius between ${length(5)} and ${length(1000)}`, 'warn'); return; }
    overlays.add('circles', { at: $('#oc-at').value, offset: [0, 0, 0], radii,
      span: $('#oc-span').value, level: $('#oc-level').value, label: $('#oc-label').value.trim().slice(0, 80) });
  };
  $('#od-add').onclick = () => {
    const from = $('#od-from').value, to = $('#od-to').value;
    if (from === to) { toast('Pick two different objects', 'warn'); return; }
    overlays.add('distances', { from, to });
  };
  $('#op-add').onclick = () => {
    const label = $('#op-label').value.trim();
    if (!label) { toast('Give the point a label', 'warn'); return; }
    const offset = [num('#op-x'), num('#op-y'), num('#op-z')]
      .map((v) => (Number.isFinite(v) ? Math.max(-1000, Math.min(1000, Math.round(toCm(v) * 10) / 10)) : 0));
    overlays.add('points', { label: label.slice(0, 80), on: $('#op-on').value, offset, style: $('#op-style').value });
  };
  $('#ov-clear').onclick = async () => {
    const yes = await confirmBox({
      title: 'Clear all overlays?',
      html: '<div class="bxnote">Removes every circle, distance and point from the view. '
        + 'Saved setups keep theirs until you save over them.</div>',
      ok: 'Clear', danger: true,
    });
    if (yes) overlays.setConfig(emptyOverlays());
  };
}

// ══════════════════════════════════════════════════
//  Switching modes
// ══════════════════════════════════════════════════
// Switching always asks: the same control means "draw" in one mode and "move the rig" in the
// other. Switching to live reads the rig first so the dialog can say what it will show.
async function askSwitch(next) {
  if (next === 'setup') {
    return confirmBox({
      title: 'Switch to Setup mode?',
      html: `
        <div class="mdsw setup">
          <div class="r"><i>✏️</i><span>Controls and dragging <b>edit the 3D view</b></span></div>
          <div class="r"><i>🔒</i><span>This mode <b>never moves the rig</b></span></div>
          <div class="r"><i>💾</i><span>Save the result as a setup</span></div>
        </div>
        <div class="bxnote">The controls start from <b>the rig's last reported positions</b>.</div>`,
      ok: 'Switch to Setup', cancel: 'Stay in Live',
    });
  }

  const p = await live.probe();
  const status = p.state === 'live'
    ? `<div class="mdst ok"><b>Rig connected</b>
         <div>${p.total} axes${p.unknown ? ` · ${p.unknown} positions not known (their carts glow red: home them first)` : ''}${
           p.offline ? ` · ${p.offline} of ${p.devices} devices not online` : ''}</div></div>`
    : `<div class="mdst bad"><b>Cannot read positions</b><div>${esc(p.error || '')}</div></div>`;

  return confirmBox({
    title: 'Switch to Live mode?',
    html: `
      ${status}
      <div class="mdsw live">
        <div class="r"><i>📡</i><span>The 3D view shows <b>the rig as reported</b>, not your drawing</span></div>
        <div class="r"><i>🎚️</i><span>A control <b>proposes a target</b>; you are asked again before it moves</span></div>
        <div class="r"><i>🚫</i><span><b>Dragging carts is off</b> (the camera still works)</span></div>
      </div>
      ${p.busy ? '<div class="bxnote warn">The rig <b>is moving right now</b>.</div>' : ''}
      ${p.state === 'error' ? '<div class="bxnote warn">You can still switch; the view updates once positions can be read.</div>' : ''}`,
    ok: 'Switch to Live', cancel: 'Cancel',
  });
}

async function setMode(next, { remember = true, ask = false } = {}) {
  if (!MODES[next]) return;
  if (next === mode && ask) return;
  // Not while the rig moves: the controls would turn back into "edit the view" mid-move
  if (mode === 'live' && next !== 'live' && live.busy) {
    toast('The rig is still moving: switch when it is done', 'warn');
    return;
  }
  if (ask && !(await askSwitch(next))) {
    paintModeButtons();
    return;
  }
  mode = next;
  if (remember) storage.set('mccRoomMode', mode);

  document.body.dataset.mode = mode;
  paintModeButtons();
  const hint = $('#hint');
  if (hint) hint.innerHTML = MODES[mode].hint;

  interaction.setEnabled(mode === 'setup');

  if (mode === 'live') {
    await live.enable();
  } else {
    live.disable();
    // Back from live: start from where the rig is (usually the next step is "adjust and save")
    for (const [id, v] of Object.entries(live.positions)) if (v !== null) controls[id]?.set(v);
  }
  renderModeBar();
}

// ══════════════════════════════════════════════════
//  Start
// ══════════════════════════════════════════════════
buildPanel();

live = createLive({
  controls,
  axes: byId,
  applyToScene: (id, v) => {
    carts.apply(id, v);
    overlays.adjusting(byId[id].cart);        // the rig moves this cart: measure from it
  },
  /** What the move dialog warns about: turning a cart where it must not turn. */
  moveWarnings: (id) => (byId[id].unit === 'deg'
    ? stopsNow(byId[id].cart).map((z) => `${byId[id].label}: ${z.label} (${stopText(z)})`) : []),
  /** A tracked point: where it goes, and where the axis puts the reference point. */
  moveNotes(id, target) {
    const a = byId[id];
    const cart = survey.carts[a.cart];
    const sh = shiftOf(a);
    return sh && cart.tracked_point ? [`${cart.tracked_point.label}: ${length(target + sh)} ${FROM[surveyAxis(a).room_axis]};
      the axis puts the ${cart.reference.toLowerCase()} at ${length(target)}.`] : [];
  },
  onPaint: paintCarts,
  statusHost: $('#livestatus'),
});

renderOverlayPanel();
overlays.onChange(renderOverlayPanel);
createViewPanel($('#vb-show'), overlays);
createRig({ scene, button: $('#vb-rig'), survey });
unitsSwitch($('#vb-units'));

onUnits(() => {
  texts.forEach(([el, fn]) => { el.innerHTML = fn(); });
  Object.keys(ruleLines).forEach(paintRules);
  Object.values(controls).forEach((c) => c.refresh());
  redraws.forEach((fn) => fn());
  renderOverlayPanel();
  if (mode === 'live') live.poll();          // the readouts there carry the "~" / "?" marks
});

$('#modesw').querySelectorAll('[data-mode]').forEach((b) => {
  b.onclick = () => setMode(b.dataset.mode, { ask: true });
});

await refreshSetups();

// ?setup=<id>: open a saved setup in setup mode
const wantSetup = params.get('setup');
if (wantSetup) {
  const s = setupCache.find((x) => x.id === wantSetup);
  if (s) {
    mode = 'setup';
    loadIntoView(s);
  } else {
    toast('Setup not found', 'bad');
  }
}

await setMode(mode, { remember: false });

// ── Loop ────────────────────────────────────────
function onResize() {
  const w = container.clientWidth, h = container.clientHeight;
  if (!w || !h) return;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
  labelRenderer.setSize(w, h);
}
window.addEventListener('resize', onResize);
new ResizeObserver(onResize).observe(container);

let last = performance.now();
renderer.setAnimationLoop(() => {
  const now = performance.now();
  const dt = Math.min(0.1, (now - last) / 1000);
  last = now;
  live.tick(dt);            // live mode: ease towards the reported positions
  carts.tick(dt);           // a choice that moves a cart (the camera slider) glides there
  overlays.update(dt);
  controls3d.update();
  renderer.render(scene, camera);
  labelRenderer.render(scene, camera);
  overlays.layout(dt);      // after the labels are placed: push overlapping ones apart
});
