/**
 * A cart's Settings: every number rig_survey.json holds about it, as measured with a tape, each
 * axis drawn to scale between its two walls. Save writes the changes to the control center
 * (PATCH /api/room/survey/carts/<id>, mcc/rig_survey.json: git diff shows them, commit them) and
 * reloads the page: the axis table, the sliders and the 3D model are all built from these numbers.
 *
 *   Each axis that moves   its measured points: "at firmware fw the reference point is cm from
 *                          wall W" (the user's notes), where Home drives to, its travel; along X
 *                          and Y the strips where the cart must not turn (its rotation radius)
 *   Fixed position         where it stands along an axis it cannot move (the Dixie cart's Y), cm
 *                          from the wall it is measured from
 *   A choice's places      where each option puts it (the camera slider's left / right), the same
 *   Rotation radius        how close to a wall it may turn
 *   Speakers               how the rows are stacked (speakers.js stackView: the drawing); a pitch
 *                          (bottom to bottom) less than the speaker height is marked red
 *   Other numbers          the cart's other offsets (the display's size and its bottom above the floor)
 * An offset that points to a wall from the reference point (survey offset.toward: the speaker
 * front, the display face) is shown and drawn with the section of that wall's axis instead; it is
 * marked red when, from somewhere the reference point can be, it ends beyond that wall (as the
 * server refuses it: Cart.offsets_beyond_walls).
 * The tracked point (distance, above) stays in its own block of the card, where typing moves the
 * model at once.
 */
import { esc, jsonFetch, isOk, errorText, openBox, toast } from './ui.js';
import { getUnits, length, toCm, fromCm } from './units.js';
import { STACK_FIELDS, stackView, stackOverlaps } from './speakers.js';

const WALL = { left: 'left wall', right: 'right wall', dixie: 'Dixie wall', elevator: 'elevator wall',
               floor: 'floor', ceiling: 'ceiling' };
const ENDS = { x: ['left', 'right'], y: ['dixie', 'elevator'], z: ['floor', 'ceiling'] };
const ALONG = { x: 'along the short side', y: 'along the long side', z: 'up from the floor' };
const FAR = new Set(['right', 'elevator', 'ceiling']);
const axisOfWall = (wall) => Object.keys(ENDS).find((ax) => ENDS[ax].includes(wall));
const EDIT_MAX = 500;            // cm: rotation radius and offsets, as EDIT_LIMITS in mcc/room/survey.py

/** Room coordinate of a point `cm` from `wall` along `axis`. */
const atOf = (room, axis, wall, cm) => (FAR.has(wall) ? room[axis] - cm : cm);

/**
 * cart: the survey's cart; survey: the survey (room size, rules); focus: a section to scroll to
 * ("speakers"); height: the speaker height typed in the Speakers block (for its worked example).
 */
export function openCartSettings({ cart, survey, focus = '', height = 130 }) {
  const { room } = survey;
  const unit = getUnits();
  const measured = Object.entries(cart.axes).filter(([, a]) => a.points?.length);
  const stack = cart.model === 'speakers' ? Object.keys(STACK_FIELDS).filter((k) => cart.offsets[k]) : [];
  // offsets pointing to a wall go with the first section along that wall's axis (strip key -> names)
  const stripAxes = [...measured.map(([n, a]) => [`axis:${n}`, a.room_axis]), ...Object.keys(cart.fixed || {}).map((k) => [`fixed:${k}`, k])];
  const onStrip = Object.fromEntries(stripAxes.map(([key]) => [key, []]));
  const others = [];
  for (const k of Object.keys(cart.offsets || {}).filter((name) => !stack.includes(name))) {
    const strip = stripAxes.find(([, ax]) => ax === axisOfWall(cart.offsets[k].toward));
    if (strip) onStrip[strip[0]].push(k); else others.push(k);
  }
  const places = Object.entries(cart.choices || {}).filter(([, c]) => Object.keys(c.at || {}).length);

  // what is saved, and what is typed (same shape)
  const saved = {
    points: Object.fromEntries(measured.map(([n, a]) => [n, a.points.map((p) => ({ fw: p.fw, cm: p.cm, from: p.from }))])),
    fixed: Object.fromEntries(Object.entries(cart.fixed || {}).map(([k, f]) => [k, { cm: f.cm, from: f.from }])),
    places: Object.fromEntries(places.map(([n, c]) => [n, Object.fromEntries(Object.entries(c.at).map(([o, p]) =>
      [o, Object.fromEntries(Object.entries(p).map(([k, v]) => [k, { cm: v.cm, from: v.from }]))]))])),
    rotation_radius: cart.rotation_radius,
    offsets: Object.fromEntries(Object.entries(cart.offsets || {}).map(([k, o]) => [k, o.value])),
  };
  const typed = structuredClone(saved);

  const est = (flag, basis = '') => (flag ? ` <span class="est" title="${esc(basis)}">estimated</span>` : '');
  const cmInput = (key, v, min = 0, max = EDIT_MAX) =>
    `<input type="number" step="any" data-k="${esc(key)}" data-min="${min}" data-max="${max}" value="${fromCm(v)}"><i>${unit}</i>`;
  /** The rows of the offsets drawn on a strip: "<label> [cm] from the reference point, toward the <wall>" */
  const offsetRows = (key) => onStrip[key].map((k) => `
    <div class="csrow" title="${esc(cart.offsets[k].basis || '')}"><span><b>${esc(cart.offsets[k].label || k)}</b></span>
      ${cmInput(`offsets.${k}`, cart.offsets[k].value)}<span>from the reference point, toward the ${WALL[cart.offsets[k].toward]}</span>${
      est(cart.offsets[k].estimated, cart.offsets[k].basis)}</div>`).join('');
  /** "from the [wall]": the walls of room axis `ax` to measure from (the floor alone along Z) */
  const wallPick = (key, ax, wall) => {
    const walls = ENDS[ax].filter((w) => w !== 'ceiling');
    return `<span>from the</span> ${walls.length > 1
      ? `<select data-k="${esc(key)}">${walls.map((w) => `<option value="${w}"${w === wall ? ' selected' : ''}>${WALL[w]}</option>`).join('')}</select>`
      : `<span>${WALL[walls[0]]}</span>`}`;
  };

  // ── the sections ──
  const sections = [];
  for (const [name, a] of measured) {
    const ax = a.room_axis;
    const rows = a.points.map((p, i) => `
      <div class="csrow" title="${esc(p.basis || '')}">
        <span>At firmware</span>
        <input type="number" step="any" data-k="points.${name}.${i}.fw" value="${p.fw}"><i>${esc(a.firmware_unit || '')}</i>
        <span>the point is</span> ${cmInput(`points.${name}.${i}.cm`, p.cm, 0, room[ax])}
        ${wallPick(`points.${name}.${i}.from`, ax, p.from)}
        <span class="cshome" data-home="${name}.${i}"></span>${est(p.estimated, p.basis)}
      </div>`).join('');
    sections.push({ id: `axis-${name}`, html: `
      <h4>${esc(a.label)} <span>${ALONG[ax]} · firmware ${esc(a.ch)}</span></h4>
      <svg class="csstrip" data-strip="axis:${name}"></svg>
      ${rows}${offsetRows(`axis:${name}`)}
      <div class="csnote" data-note="axis:${name}"></div>` });
  }
  for (const [k, f] of Object.entries(cart.fixed || {})) {
    sections.push({ id: `fixed-${k}`, html: `
      <h4>${k.toUpperCase()} <span>${ALONG[k]} · fixed: no axis moves it</span></h4>
      <svg class="csstrip" data-strip="fixed:${k}"></svg>
      <div class="csrow" title="${esc(f.basis || '')}"><span>It stands</span> ${cmInput(`fixed.${k}.cm`, f.cm, 0, room[k])}
        ${wallPick(`fixed.${k}.from`, k, f.from)}${est(f.estimated, f.basis)}</div>${offsetRows(`fixed:${k}`)}
      <div class="csnote" data-note="fixed:${k}"></div>` });
  }
  for (const [n, c] of places) {
    const axesOf = [...new Set(Object.values(c.at).flatMap((p) => Object.keys(p)))];
    for (const k of axesOf) {
      sections.push({ id: `place-${n}-${k}`, html: `
        <h4>${k.toUpperCase()} <span>${esc(c.label)}: where each option puts it</span></h4>
        <svg class="csstrip" data-strip="place:${n}:${k}"></svg>
        ${Object.entries(c.at).filter(([, p]) => p[k]).map(([o, p]) => `
          <div class="csrow" title="${esc(p[k].basis || '')}"><span><b>${esc(o)}</b>: at</span>
            ${cmInput(`places.${n}.${o}.${k}.cm`, p[k].cm, 0, room[k])} ${wallPick(`places.${n}.${o}.${k}.from`, k, p[k].from)}${
            est(p[k].estimated, p[k].basis)}</div>`).join('')}` });
    }
  }
  if (cart.rotation_radius != null) {
    sections.push({ id: 'rotation', html: `
      <h4>Rotation <span>how close to a wall it may turn</span></h4>
      <div class="csrow"><span>Rotation radius</span> ${cmInput('rotation_radius', cart.rotation_radius)}
        ${est(cart.rotation_estimated)}</div>
      <div class="csnote">It must not turn where its reference point is this close to a wall, or closer (red on the X and Y strips).</div>` });
  }
  if (stack.length) {
    sections.push({ id: 'speakers', html: `
      <h4>Speakers <span>how the rows are stacked</span></h4>
      <div class="spkbody">
        <svg class="spkdia" viewBox="0 0 400 340" role="img" aria-label="The speaker array seen from the front"></svg>
        <div class="spkform">
          ${stack.map((k) => `<label class="spkf" title="${esc(cart.offsets[k].basis || '')}"><span>${esc(cart.offsets[k].label || k)}${
            est(cart.offsets[k].estimated, cart.offsets[k].basis)}</span>${cmInput(`offsets.${k}`, cart.offsets[k].value, STACK_FIELDS[k])}</label>`).join('')}
          <div class="spkcalc"></div>
        </div>
      </div>
      <div class="csnote spknote"></div>` });
  }
  if (others.length) {
    sections.push({ id: 'offsets', html: `
      <h4>Other numbers <span>as measured</span></h4>
      ${others.map((k) => `<div class="csrow" title="${esc(cart.offsets[k].basis || '')}"><span>${esc(cart.offsets[k].label || k)}</span>
        ${cmInput(`offsets.${k}`, cart.offsets[k].value)}${est(cart.offsets[k].estimated, cart.offsets[k].basis)}</div>`).join('')}` });
  }

  const { box, close } = openBox(`
    <h3>${esc(cart.label)} · Settings</h3>
    <div class="csref">${esc(cart.device)} · reference point: <b>${esc(cart.reference)}</b>. Every distance below is
      to that point, as measured with a tape.</div>
    ${sections.map((s) => `<section class="cssec" data-sec="${s.id}">${s.html}</section>`).join('')}
    <div class="bxnote warn">Save writes these numbers to <code>mcc/rig_survey.json</code> on the control center
      (commit it to keep them) and reloads the page. They decide where every axis goes for real: after a change, a setup at the same cm sends a
      different firmware position. A changed number is no longer marked estimated. Nothing moves now.</div>
    <div class="err" hidden></div>
    <div class="acts">
      <button class="ghost" data-a="no">Cancel</button>
      <button class="primary" data-a="yes">Save and reload</button>
    </div>`, 'wide');
  const err = box.querySelector('.err');

  // ── typing ──
  const setPath = (obj, path, v) => {
    const keys = path.split('.');
    let host = obj;
    for (const key of keys.slice(0, -1)) host = host[key];
    host[keys[keys.length - 1]] = v;
  };
  box.querySelectorAll('[data-k]').forEach((input) => {
    input.oninput = input.onchange = () => {
      const key = input.dataset.k;
      let v;
      let bad = false;
      if (input.tagName === 'SELECT') v = input.value;
      else if (key.endsWith('.fw')) { v = parseFloat(input.value); bad = !Number.isFinite(v); }
      else {
        v = toCm(parseFloat(input.value));
        bad = !Number.isFinite(v) || v < Number(input.dataset.min) || v > Number(input.dataset.max);
        if (!bad) v = Math.round(v * 100) / 100;
        input.title = bad ? `${length(Number(input.dataset.min))} … ${length(Number(input.dataset.max))}` : '';
      }
      input.classList.toggle('bad', bad);
      if (!bad) { setPath(typed, key, v); paint(); }
    };
  });

  // ── drawing ──
  /** The no-rotation zones along a room axis: [from, to] in room cm. */
  function zones(ax) {
    return (cart.no_rotation || []).filter((z) => ENDS[ax].includes(z.wall)).map((z) => {
      // a rule "from: walls" is at the rotation radius: it follows what is typed
      const cm = survey.rules.find((r) => r.id === z.rule)?.from === 'walls' ? typed.rotation_radius : z.cm;
      return FAR.has(z.wall) ? [room[ax] - cm, room[ax]] : [0, cm];
    });
  }

  function paint() {
    for (const [name, a] of measured) {
      const ax = a.room_axis;
      const pts = typed.points[name];
      const ats = pts.map((p) => atOf(room, ax, p.from, p.cm));
      const fws = pts.map((p) => p.fw);
      const homeFw = a.home === 'min' ? Math.min(...fws) : a.home === 'max' ? Math.max(...fws) : null;
      const marks = pts.map((p, i) => ({ at: ats[i], label: `fw ${p.fw}${p.fw === homeFw ? ' · Home' : ''}`,
        wall: p.from, cm: p.cm, est: a.points[i].estimated && same(p, a.points[i]) }));
      const at = ats[Math.max(0, fws.indexOf(homeFw))];         // offsets drawn from Home (or the first point)
      draw(`axis:${name}`, ax, [...marks, ...offsetMarks(`axis:${name}`, at)], [Math.min(...ats), Math.max(...ats)], ax === 'z' ? [] : zones(ax));
      markBeyond(`axis:${name}`, ax, ats);
      pts.forEach((p, i) => {
        const el = box.querySelector(`[data-home="${name}.${i}"]`);
        if (el) el.textContent = p.fw === homeFw ? '⌂ Home' : '';
      });
      const span = (fws[1] - fws[0]) ? (ats[1] - ats[0]) / (fws[1] - fws[0]) : NaN;
      box.querySelector(`[data-note="axis:${name}"]`).innerHTML = [[
        `Travel ${esc(length(Math.min(...ats)))} – ${esc(length(Math.max(...ats)))}`,
        Number.isFinite(span) ? `${esc(length(Math.abs(span)))} per firmware ${esc(a.firmware_unit || 'unit')}` : '<span class="bad">two points need two firmware positions</span>',
        a.home ? `Home drives to the ${a.home === 'min' ? 'lowest' : 'highest'} firmware position` : 'No Home: the firmware knows where it is',
      ].join(' · '), ...offsetNotes(`axis:${name}`, ax, at, 'at Home')].join('<br>');
    }
    for (const [k, f] of Object.entries(cart.fixed || {})) {
      const p = typed.fixed[k];
      const at = atOf(room, k, p.from, p.cm);
      draw(`fixed:${k}`, k, [{ at, label: 'here', wall: p.from, cm: p.cm, est: f.estimated && samePos(p, saved.fixed[k]) },
        ...offsetMarks(`fixed:${k}`, at)], null, []);
      markBeyond(`fixed:${k}`, k, [at]);
      box.querySelector(`[data-note="fixed:${k}"]`).innerHTML = k === 'z' ? ''
        : [`It stands ${bothWalls(k, at)}`, ...offsetNotes(`fixed:${k}`, k, at)].join('<br>');
    }
    for (const [n, c] of places) {
      for (const k of new Set(Object.values(c.at).flatMap((p) => Object.keys(p)))) {
        const marks = Object.keys(c.at).filter((o) => c.at[o][k]).map((o) => {
          const p = typed.places[n][o][k];
          return { at: atOf(room, k, p.from, p.cm), label: o, wall: p.from, cm: p.cm,
                   est: c.at[o][k].estimated && samePos(p, saved.places[n][o][k]) };
        });
        draw(`place:${n}:${k}`, k, marks, null, []);
      }
    }
    if (stack.length) {
      const overlaps = stackOverlaps(cart, typed.offsets);
      stack.forEach((k) => box.querySelector(`[data-k="offsets.${k}"]`).classList.toggle('overlap', overlaps.includes(k)));
      const view = stackView(cart, typed.offsets, height ?? 130);
      box.querySelector('.spkdia').innerHTML = view.svg;
      box.querySelector('.spkcalc').innerHTML = view.calc;
      box.querySelector('.spknote').innerHTML = view.note;
    }
  }
  /** The offsets on a strip, drawn from the reference point at `at` (room cm) */
  const offsetMarks = (key, at) => onStrip[key].map((k) => {
    const v = typed.offsets[k];
    return { at: at + (FAR.has(cart.offsets[k].toward) ? v : -v), label: cart.offsets[k].label || k, dimAt: at, cm: v,
             toward: cart.offsets[k].toward, est: cart.offsets[k].estimated && v === saved.offsets[k] };
  });
  /** How far an offset typed `v` toward `wall` ends beyond that wall from the reference point at `ats` (> 0: beyond). */
  const beyondWall = (ax, wall, v, ats) => v - (FAR.has(wall) ? room[ax] - Math.max(...ats) : Math.min(...ats));
  /** The offsets of a strip that end beyond their wall from anywhere in `ats` (room cm): marked red, not saved. */
  const markBeyond = (key, ax, ats) => onStrip[key].forEach((k) => box.querySelector(`[data-k="offsets.${k}"]`)
    .classList.toggle('beyond', beyondWall(ax, cart.offsets[k].toward, typed.offsets[k], ats) > 1e-9));
  const bothWalls = (ax, at) => `${esc(length(at))} from the ${WALL[ENDS[ax][0]]} · ${esc(length(room[ax] - at))} from the ${WALL[ENDS[ax][1]]}`;
  const offsetNotes = (key, ax, at, where = '') => offsetMarks(key, at).map((m) => {
    const beyond = beyondWall(ax, m.toward, m.cm, [at]);
    const name = `${esc(m.label)}${where ? ` ${where}` : ''}`;
    return beyond > 1e-9 ? `<span class="bad">${name}: ${esc(length(beyond))} beyond the ${WALL[m.toward]}</span>`
      : `${name}: ${bothWalls(ax, m.at)}`;
  });
  const samePos = (p, q) => p.cm === q.cm && p.from === q.from;
  const same = (p, q) => p.fw === q.fw && samePos(p, q);

  /**
   * One axis between its two walls, to scale: the walls, the travel, the no-rotation zones, each
   * mark with its label above and below its distance to the wall it is measured from (or, for an
   * offset, to the reference point: dimAt).
   */
  function draw(key, ax, marks, travel, zs) {
    const svg = box.querySelector(`[data-strip="${key}"]`);
    const W = 680, M = 96, inner = W - 2 * M, bar = 34, row = 16;
    const X = (cm) => M + (Math.max(0, Math.min(room[ax], cm)) / room[ax]) * inner;
    const H = bar + 22 + row * marks.length;
    const [a, b] = ENDS[ax];
    const out = [`<defs><marker id="csar" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="6" markerHeight="6"
      orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z"/></marker></defs>`];
    for (const [z0, z1] of zs) out.push(`<rect class="zone" x="${X(z0)}" y="${bar - 9}" width="${Math.max(0, X(z1) - X(z0))}" height="18"/>`);
    out.push(`<line class="wall" x1="${X(0)}" y1="6" x2="${X(0)}" y2="${H - 2}"/>`,
      `<line class="wall" x1="${X(room[ax])}" y1="6" x2="${X(room[ax])}" y2="${H - 2}"/>`,
      `<text class="wl" x="${X(0) - 8}" y="${bar}" text-anchor="end" dominant-baseline="central">${cap(WALL[a])}</text>`,
      `<text class="wl" x="${X(room[ax]) + 8}" y="${bar}" dominant-baseline="central">${cap(WALL[b])}</text>`,
      `<text x="${(X(0) + X(room[ax])) / 2}" y="${H - 3}" text-anchor="middle">room ${esc(length(room[ax]))}</text>`,
      `<line class="bar" x1="${X(0)}" y1="${bar}" x2="${X(room[ax])}" y2="${bar}"/>`);
    if (travel) out.push(`<line class="travel" x1="${X(travel[0])}" y1="${bar}" x2="${X(travel[1])}" y2="${bar}"/>`);
    const order = marks.map((m, i) => i).sort((i, j) => marks[i].at - marks[j].at);
    marks.forEach((m, i) => {
      const x = X(m.at);
      const near = order.length > 1 && Math.abs(X(marks[order[0]].at) - X(marks[order[order.length - 1]].at)) < 90;
      const anchor = !near ? 'middle' : order.indexOf(i) === 0 ? 'end' : 'start';
      const y = bar + 10 + row * i + row / 2;
      const w = X(m.dimAt ?? atOf(room, ax, m.wall, 0));   // the dimension: from its wall, or from dimAt
      out.push(`<line class="guide" x1="${x}" y1="${bar}" x2="${x}" y2="${y}"/>`,
        `<circle class="pt${m.est ? ' est' : ''}" cx="${x}" cy="${bar}" r="4.5"/>`,
        `<text class="ml" x="${x + (anchor === 'end' ? -4 : anchor === 'start' ? 4 : 0)}" y="${bar - 13}" text-anchor="${anchor}">${esc(m.label)}</text>`);
      if (Math.abs(x - w) > 1) {
        // a short one: its number beside it, on the room's side
        const short = Math.abs(x - w) < 44;
        const tx = !short ? (x + w) / 2 : w > x ? x - 4 : x + 4;
        out.push(`<line class="dim${m.est ? ' est' : ''}" x1="${x}" y1="${y}" x2="${w}" y2="${y}" marker-start="url(#csar)" marker-end="url(#csar)"/>`,
          `<text class="dl" x="${tx}" y="${short ? y + 4 : y - 3}" text-anchor="${!short ? 'middle' : w > x ? 'end' : 'start'}">${esc(length(m.cm))}</text>`);
      }
    });
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.innerHTML = out.join('');
  }
  const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

  // ── saving ──
  function changes() {
    const body = {};
    const pts = Object.fromEntries(Object.entries(typed.points).filter(([n, list]) => list.some((p, i) => !same(p, saved.points[n][i]))));
    if (Object.keys(pts).length) body.points = pts;
    const fixed = Object.fromEntries(Object.entries(typed.fixed).filter(([k, v]) => !samePos(v, saved.fixed[k])));
    if (Object.keys(fixed).length) body.fixed = fixed;
    const pl = {};
    for (const [n, opts] of Object.entries(typed.places)) {
      for (const [o, p] of Object.entries(opts)) {
        for (const [k, v] of Object.entries(p)) if (!samePos(v, saved.places[n][o][k])) (((pl[n] ||= {})[o] ||= {})[k] = v);
      }
    }
    if (Object.keys(pl).length) body.places = pl;
    if (typed.rotation_radius !== saved.rotation_radius) body.rotation_radius = typed.rotation_radius;
    const off = Object.fromEntries(Object.entries(typed.offsets).filter(([k, v]) => v !== saved.offsets[k]));
    if (Object.keys(off).length) body.offsets = off;
    return body;
  }

  box.querySelector('[data-a=no]').onclick = close;
  box.querySelector('[data-a=yes]').onclick = async () => {
    if (box.querySelector('.bad, .beyond, .overlap')) { err.textContent = 'Fix the numbers marked red first'; err.hidden = false; return; }
    const body = changes();
    if (!Object.keys(body).length) { close(); return; }
    let r;
    try {
      r = await jsonFetch(`/api/room/survey/carts/${encodeURIComponent(cart.id)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    } catch (e) { r = { error: String(e.message || e) }; }
    if (!isOk(r)) { err.textContent = errorText(r, 'The control center did not save it'); err.hidden = false; return; }
    close();
    toast(`Saved: ${cart.label} settings. Reloading…`);
    setTimeout(() => window.location.reload(), 700);
  };

  paint();
  if (focus) box.querySelector(`[data-sec="${focus}"]`)?.scrollIntoView({ block: 'start' });
}
