/**
 * Live mode: the 3D view follows the rig, and a control proposes a target instead of moving the view.
 *
 *   Setup mode  a control edits the 3D view. It is a drawing; nothing moves.
 *   Live mode   a control proposes a target. The 3D view only shows what the control center
 *               reports and never moves because someone touched a slider.
 *
 * Letting go of a slider (or picking a choice's option) first asks the control center whether it
 * would accept the move ("check": true, nothing moves): when it would not (not homed, out of the
 * order of an order rule, a device offline, ...) a dialog says why and nothing else happens. Then a
 * confirmation: from where to where, how far, how long, which firmware command. Nothing in the
 * view moves before OK is pressed.
 *
 * Moves and setups run as jobs on the control center (POST /api/room/move | apply), one axis
 * at a time. Nothing is homed automatically, on the rig or in simulation: an axis that is not homed
 * since its Arduino restarted is locked (and refused by the server) until its cart is homed (the
 * Home button on its card: homeCart, or Home on the Devices page). An axis whose numbers in
 * rig_survey.json are still estimated never moves for real.
 *
 * Choices (a table folded / open, a camera on the left / right): an option is its own command, or is
 * done by another axis (a table opens by setting its height: TO). Setting that axis therefore sets
 * the option as well, on the rig as in the view.
 *
 * Smoothing: the server estimates the position of a moving axis, but the page polls only every
 * 350 ms, so each frame eases the drawn position towards the last report (see tick). Numbers in
 * the panel always show the reported value, never the eased one.
 */
import { confirmBox, alertBox, fmt, esc, toast, jsonFetch, isOk, errorText } from './ui.js';

const GET = (u) => jsonFetch(u);
const POST = (u, body) => jsonFetch(u, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}),
});

/** Device status -> [badge class, text], same words as the Devices page. */
const DEV_TEXT = {
  online: ['ok', 'Online'],
  busy: ['warn', 'Busy'],
  'no-arduino': ['warn', 'No Arduino'],
  checking: ['warn', 'Checking'],
  offline: ['bad', 'Offline'],
  'no-ip': ['bad', 'No IP yet'],
  missing: ['bad', 'Not in the device list'],
};

/** Python's round(): halves go to the even neighbour. The server converts with it, so the
 *  command shown before moving must use it too (Math.round(130.5) = 131, Python says 130). */
export function roundHalfEven(x) {
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

/** The firmware position the control center sends for this target (Axis.to_device); null for a choice. */
export function firmwareValue(ax, target) {
  if (ax?.unit === 'choice' || !ax?.move_key) return null;
  // same floating-point operations as Axis.to_device, so the same result
  return roundHalfEven((target - ax.origin) * ax.scale);
}

/** The exact firmware command the control center sends for this target (see Axis.view()). */
export function moveCommand(ax, target) {
  if (ax?.unit === 'choice') return ax.options[target] || null;
  const fw = firmwareValue(ax, target);
  return fw === null ? null : `${ax.move_key},${fw}`;
}

/**
 * A setup's targets in the order Apply moves them (axis-table order), as the server does: an option
 * done by another axis keeps that axis's target, an option with its own command (a table folded)
 * drops it. axes: id -> axis view (GET /api/room/axes); has(id): the axes to keep.
 */
export function setupTargets(axes, values, has = () => true) {
  const targets = Object.fromEntries(Object.keys(axes).filter((id) => id in values && has(id)).map((id) => [id, values[id]]));
  for (const [id, v] of Object.entries(targets)) {
    const ax = axes[id];
    if (ax.unit === 'choice' && ax.options[v]) Object.values(ax.by || {}).forEach((other) => delete targets[other]);
  }
  return targets;
}

/** [[id, target]]: the moves Apply sends for a setup, in its order (a choice done by another axis,
 *  a table open, is that axis's move: no step of its own). */
export function setupSteps(axes, values, has = () => true) {
  return Object.entries(setupTargets(axes, values, has)).filter(([id, v]) => !(axes[id].unit === 'choice' && !axes[id].options[v]));
}

/** The choices an axis sets when it moves: [choice axis, option] (a table's height opens it). */
export function choicesSetBy(axes, id) {
  return Object.values(axes).flatMap((c) => Object.entries(c.by || {})
    .filter(([, other]) => other === id).map(([option]) => [c, option]));
}

const ACTIVE = ['running', 'aborting'];
const STEP_TEXT = { homing: 'Homing', moving: 'Moving' };
const same = (a, b) => (typeof a === 'number' && typeof b === 'number' ? Math.abs(a - b) < 1e-3 : a === b);

/** Easing rate (1/s): about 2/3 of the gap closes every 110 ms. */
const EASE = 9;
/** Snap to the target inside this distance (finer than the firmware's resolution). */
const SNAP = { cm: 0.05, deg: 0.1 };

/** Why the control center refused: its error and its per-axis problems, for a dialog. */
const refusal = (r, fallback) => `<div class="bxnote warn">${esc((r && r.error) || fallback)}</div>${
  r?.problems?.length ? `<ul class="probs">${r.problems.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}`;

/**
 * axes: axis id -> the axis table's entry (GET /api/room/axes).
 * moveWarnings(id) / moveNotes(id, target): lines the move dialog adds (warnings; plain notes).
 * onPaint(snapshot | null): after every repaint (null when live mode is switched off).
 */
export function createLive({ controls, axes, applyToScene, moveWarnings = () => [], moveNotes = () => [],
  onPaint = () => {}, statusHost }) {
  let on = false;
  let notesOpen = false;           // the status's notes are folded unless someone opened them
  let timer = null;
  let snap = null;                 // last /api/room/live
  // Poll generation: a manual poll() bumps it so the older chain stops after its request returns
  // (clearTimeout cannot cancel a request in flight; two chains would double the request rate).
  let gen = 0;
  const wanted = {};               // id -> position reported by the control center
  const shown = {};                // id -> where the 3D view draws it now (eased)
  let pendingId = null;            // axis whose confirmation dialog is open

  const busyJob = () => !!(snap?.job && ACTIVE.includes(snap.job.state));
  const real = () => !snap?.simulation;

  // ── Polling (setTimeout chain, never setInterval: slow answers must not pile up) ──
  async function poll() {
    if (!on) return;
    const mine = ++gen;
    try {
      const s = await GET('/api/room/live');
      if (!on || mine !== gen) return;
      if (!isOk(s)) throw new Error(errorText(s, 'Could not read positions'));
      snap = s;
      for (const [id, a] of Object.entries(s.axes || {})) {
        if (!controls[id]) continue;
        wanted[id] = a.value;
        if (shown[id] === undefined) {                    // first report: jump there
          shown[id] = a.value;
          applyToScene(id, a.value);
        }
      }
      paint();
    } catch (e) {
      if (!on || mine !== gen) return;
      snap = { error: String(e.message || e) };
      paint();
    }
    if (!on || mine !== gen) return;
    clearTimeout(timer);
    timer = setTimeout(poll, busyJob() ? 350 : 1800);
  }

  /** Ease every drawn position towards its reported value (a choice switches at once). dt in s. */
  function tick(dt) {
    if (!on) return;
    const k = Math.min(1, dt * EASE);
    for (const id of Object.keys(wanted)) {
      const w = wanted[id];
      const s = shown[id] ?? w;
      let next = w;
      if (typeof w === 'number' && typeof s === 'number') {
        next = Math.abs(w - s) < (SNAP[controls[id].unit] ?? SNAP.cm) ? w : s + (w - s) * k;
      }
      if (next !== s || shown[id] === undefined) {
        shown[id] = next;
        applyToScene(id, next);
      }
    }
  }

  // ── Panel ───────────────────────────────────────
  function paint() {
    if (!on) return;
    paintStatus();
    const busy = busyJob();
    const job = snap?.job;
    const movingAxis = busy ? job.steps[job.index]?.axis : null;

    for (const [id, c] of Object.entries(controls)) {
      const a = snap?.axes?.[id];
      if (!a) continue;
      // "~" marks a value that is estimated (moving), "?" one that is not known (not homed yet).
      c.readout((a.known ? (a.estimated ? '~' : '') : '? ') + c.format(a.value), {
        estimated: !!a.estimated,
        title: a.known ? (a.estimated ? 'Estimated while moving' : 'Last position sent')
          : a.homed ? 'Not known yet: nothing sent to it since its Arduino started'
            : 'Not known: not homed since the Arduino restarted (press Home on the Devices page)',
      });
      c.wrap.classList.toggle('moving', id === movingAxis);
      // Estimated in rig_survey.json: never moves for real. Not homed (rig or simulation): locked
      // until its cart is homed; nothing homes by itself.
      const unready = real() && !a.ready;
      const locked = unready || !a.homed;
      c.disable(busy || pendingId !== null || locked);
      c.wrap.classList.toggle('locked', locked);
      const home = axes[id]?.home_command;
      c.wrap.title = !locked ? ''
        : unready ? 'Not measured on the real rig yet: its numbers in rig_survey.json are estimated (3D view and simulation only)'
          : `Not homed since its Arduino restarted: press Home on this cart's card first${home ? ` (${home})` : ''}`;
      // Keep the control on the rig position, except while a hand is on it: the poll would
      // otherwise snatch it back mid-drag.
      if (id !== pendingId && !c.touching()) c.show(a.value);
    }
    onPaint(snap);
  }

  /**
   * The status on top of the side panel: a banner (real rig or simulation), the devices, the job
   * running now, and the notes (why controls are locked), folded.
   */
  function paintStatus() {
    if (!statusHost) return;
    if (snap?.error) {
      statusHost.innerHTML = `<div class="lv bad"><b>Cannot read positions</b>
        <div class="sub">${esc(snap.error)}</div></div>`;
      return;
    }
    const sim = !!snap?.simulation;
    const parts = [`<div class="lvbanner ${sim ? 'sim' : 'rig'}"><i></i><div>
      <b>${sim ? 'Live · Simulation' : 'Live · Real rig'}</b>
      <div class="sub">${sim ? 'Nothing is sent to the Pis; homing and moves are simulated'
        : 'Moves really happen. Each one is checked, then asks you first'}</div></div></div>`];

    if (snap?.config?.error) {
      parts.push(`<div class="lv bad"><b>rig_survey.json problem</b><div class="sub">${esc(snap.config.error)}</div></div>`);
    }

    const devs = Object.entries(snap?.devices || {});
    if (devs.length) {
      parts.push(`<div class="devs">${devs.map(([id, d]) => {
        const [cls, text] = DEV_TEXT[d.status] || ['warn', d.status];
        return `<span class="dev ${cls}" title="${esc(id)} — ${esc(text)}${
          d.note ? ' · ' + esc(d.note) : ''}">${esc(id.replace(/^pi-/, ''))}</span>`;
      }).join('')}</div>`);
    }

    const job = snap?.job;
    if (job && ACTIVE.includes(job.state)) {
      const step = job.steps[job.index] || job.steps[job.steps.length - 1];
      const pct = Math.round((job.index / Math.max(1, job.steps.length)) * 100);
      const show = (v) => esc((controls[step.axis]?.format || fmt.by(step.unit))(v));
      const doing = !step ? '' : step.kind === 'home'
        ? `${STEP_TEXT[step.state] || 'Waiting'}: ${esc(step.label)} <code>${esc(step.command)}</code>`
        : `${STEP_TEXT[step.state] || 'Waiting'}: ${esc(step.label)} ${show(step.from)} → ${show(step.to)}`;
      parts.push(`<div class="lv job">
        <b>${job.state === 'aborting' ? 'Finishing the current step' : esc(job.name)}</b>
        <div class="sub">${job.mode === 'manual' ? 'Simulated: waiting for “Mark as done” in the job window' : doing}</div>
        <div class="pb"><i style="width:${pct}%"></i></div>
        <div class="sub">${job.steps.length > 1 ? `Step ${job.index + 1} of ${job.steps.length} · ` : ''}
          about ${fmt.secs(job.eta)} in total</div>
        <button class="wide danger" id="lv-stop">Stop after this step</button>
        <div class="sub">Stopping skips the steps not started yet. <b>The one running now finishes</b>:
          the firmware has no stop command.</div>
      </div>`);
    } else if (job && job.state === 'error') {
      parts.push(`<div class="lv bad"><b>Failed: ${esc(job.name)}</b>
        <div class="sub">${esc(job.error || '')}</div></div>`);
    } else if (job && job.state === 'aborted') {
      parts.push(`<div class="lv warn"><b>Stopped: ${esc(job.name)}</b>
        <div class="sub">${job.steps.filter((x) => x.state === 'skipped').length} steps were not run</div></div>`);
    }

    const notes = [];
    const bad = devs.filter(([, d]) => d.status !== 'online');
    if (!sim && bad.length) {
      notes.push(`${bad.length} of ${devs.length} devices are not online: their axes cannot move. See the Devices page for why.`);
    }
    const allAxes = Object.values(snap?.axes || {});
    const notReady = allAxes.filter((a) => !a.ready).length;
    if (notReady && !sim) {
      notes.push(`${notReady} of ${allAxes.length} axes are not measured on the real rig yet (greyed out): their
        numbers in <code>rig_survey.json</code> are estimated, so they never move for real.`);
    }
    const unhomed = allAxes.filter((a) => !a.homed).length;
    if (unhomed) {
      notes.push(`${unhomed} axes are not homed since their Arduino last started (locked, "?", their cart glows
        red). Nothing homes by itself: press <b>Home</b> on the cart's card (or on the Devices page).`);
    }
    if (sim) notes.push('The chip at the top shows how simulated setups run (automatic or waiting for you) and changes it.');
    if (notes.length) {
      parts.push(`<details class="lvmore"${notesOpen ? ' open' : ''}><summary>${unhomed ? '⚠ ' : ''}${notes.length}
        note${notes.length > 1 ? 's' : ''}</summary>${notes.map((n) => `<div class="lvnote">${n}</div>`).join('')}</details>`);
    }

    statusHost.innerHTML = parts.join('');
    const stop = statusHost.querySelector('#lv-stop');
    if (stop) stop.onclick = doStop;
    const more = statusHost.querySelector('.lvmore');
    if (more) more.ontoggle = () => { notesOpen = more.open; };
  }

  /** Ask the control center whether it would accept this (nothing moves). When it would not, a
   *  dialog says why and the answer is null; otherwise the job it would run. */
  async function check(url, body, title) {
    let r;
    try { r = await POST(url, { ...body, check: true }); } catch (e) { r = { error: String(e.message || e) }; }
    if (isOk(r)) return r.job;
    await alertBox({ title, html: refusal(r, 'Not accepted') });
    return null;
  }

  // ── A control was let go ────────────────────────
  /** What one move sends: {axes, steps: [[id, from, to]]}. An option done by another axis sends
   *  that axis's target too (the table opens by moving to the height its slider shows). */
  function plan(id, target) {
    const ax = axes[id];
    const by = ax.unit === 'choice' ? ax.by?.[target] : null;
    if (by) return { axes: { [id]: target, [by]: controls[by].value }, steps: [[id, wanted[id], target], [by, wanted[by], controls[by].value]] };
    return { axes: { [id]: target }, steps: [[id, wanted[id], target]] };
  }

  /** Ask before moving one axis. Nothing in the view moves; Cancel puts the control back. */
  async function requestMove(id, target) {
    const c = controls[id];
    const ax = axes[id];
    const cur = wanted[id];
    if (cur === undefined) { toast('No position read for this axis yet', 'bad'); return; }
    const known = snap?.axes?.[id]?.known;
    if (known && same(target, cur)) return;          // not known: the option shown is only a guess
    if (busyJob()) {
      toast('An axis is moving: wait for it to finish', 'warn');
      c.show(cur); paint(); return;
    }

    const p = plan(id, target);
    pendingId = id;
    paint();
    const accepted = p.steps.length > 1
      ? await check('/api/room/apply', { name: `${ax.label}: ${target}`, axes: p.axes, source: '3d' }, 'This move is not possible now')
      : await check('/api/room/move', { axis: id, target, source: '3d' }, 'This move is not possible now');
    if (!accepted) { pendingId = null; c.show(cur); paint(); return; }
    const commands = accepted.steps.map((x) => x.command).filter(Boolean);    // what runs, turns included
    const secs = accepted.steps.reduce((acc, x) => acc + (x.seconds || 0), 0);
    const turns = accepted.steps.filter((x) => x.why);
    const sets = choicesSetBy(axes, id).filter(([cax, option]) => wanted[cax.id] !== option);
    const dist = ax.unit === 'choice' ? null : Math.abs(target - cur);

    const yes = await confirmBox({
      title: 'Move this axis?',
      html: `
        <div class="mv">
          <div class="mvname">${esc(ax.label)}</div>
          <div class="mvrow">
            <span class="from">${known ? '' : '? '}${esc(c.format(cur))}</span>
            <span class="arrow">→</span>
            <span class="to">${esc(c.format(target))}</span>
          </div>
          <div class="mvmeta">
            ${dist !== null ? `Distance <b>${esc(fmt.by(ax.unit)(dist))}</b> · ` : ''}about <b>${fmt.secs(secs)}</b>
            · device <b>${esc(ax.device)}</b>
          </div>
          ${p.steps.length > 1 ? `<div class="mvmeta">By setting <b>${esc(axes[p.steps[1][0]].label)}</b>
            to <b>${esc(controls[p.steps[1][0]].format(p.steps[1][2]))}</b></div>` : ''}
          ${commands.length ? `<div class="mvcmd">Firmware command: ${commands.map((x) => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}
        </div>
        ${turns.map((x) => `<div class="bxnote"><b>${esc(x.label)}</b> ${esc(x.why)}: to <b>${esc(controls[x.axis].format(x.to))}</b></div>`).join('')}
        ${moveNotes(id, target).map((n) => `<div class="bxnote">${esc(n)}</div>`).join('')}
        ${moveWarnings(id).map((w) => `<div class="bxnote warn">⛔ ${esc(w)}</div>`).join('')}
        ${sets.map(([cax, option]) => `<div class="bxnote">This also sets <b>${esc(cax.label)}</b>
          to <b>${esc(option)}</b> (now ${esc(String(wanted[cax.id] ?? '?'))}).</div>`).join('')}
        ${snap?.simulation ? '<div class="bxnote">Simulation: nothing is sent to the Pi.</div>'
          : `<div class="bxnote warn">The rig will really move, and <b>it cannot be stopped halfway</b>:
          the firmware has no stop command. Make sure nobody and no cable is in the way.</div>`}`,
      ok: 'Move',
      cancel: 'Do not move',
    });
    pendingId = null;

    if (!yes) { c.show(cur); paint(); return; }

    const r = p.steps.length > 1
      ? await POST('/api/room/apply', { name: `${ax.label}: ${target}`, axes: p.axes, source: '3d' })
      : await POST('/api/room/move', { axis: id, target, source: '3d' });
    if (!isOk(r)) {
      toast(errorText(r, 'The move was not accepted'), 'bad', 6000);
      c.show(cur);
    }
    poll();     // refresh now so the progress bar shows up immediately
  }

  async function doStop() {
    const yes = await confirmBox({
      title: 'Stop after this axis?',
      html: `<div class="bxnote warn">Only the axes <b>not started yet</b> are skipped.
        <b>The axis moving now finishes its move</b>: the firmware has no stop command.
        To stop it at once, cut the power.</div>`,
      ok: 'Stop after this axis', danger: true, cancel: 'Keep moving',
    });
    if (!yes) return;
    const r = await POST('/api/room/stop');
    toast(isOk(r) ? 'The remaining axes are skipped (the moving one finishes)' : errorText(r, 'Could not stop'),
      isOk(r) ? 'warn' : 'bad');
    poll();
  }

  /**
   * Send a whole setup ({id: value}) to the rig, after a confirmation listing every axis.
   * As the server does: an option done by another axis keeps that axis's target, an option with
   * its own command (a table folded) drops it. On the real rig, axes not measured yet are left out.
   */
  /** notes: the setup's problems on the rig as measured now (shown in the confirmation). */
  async function applySetup(values, label, notes = []) {
    const targets = setupTargets(axes, values, (id) => !!controls[id]);
    const skipped = real() ? Object.keys(targets).filter((id) => snap?.axes?.[id]?.ready === false) : [];
    skipped.forEach((id) => delete targets[id]);

    const rows = Object.entries(targets)
      .map(([id, v]) => ({ id, v, c: controls[id], cur: wanted[id], known: snap?.axes?.[id]?.known }))
      .filter((r) => !r.known || r.cur === undefined || !same(r.v, r.cur));
    const skippedText = skipped.length ? `<div class="bxnote warn">Left out, not measured on the real rig yet:
      ${skipped.map((id) => esc(axes[id].label)).join(', ')}</div>` : '';

    if (!rows.length) {
      if (skipped.length) toast(`Nothing to move: ${skipped.length} axes are not measured on the real rig yet`, 'warn', 6000);
      else toast('Every axis is already in place');
      return;
    }

    // Not homed, out of order, a device offline...: the control center says why before asking.
    // Its plan is what runs: the axis table's order, plus the turns a facing rule needs.
    const job = await check('/api/room/apply', { name: label, axes: targets, source: '3d' }, `"${label}" cannot be applied now`);
    if (!job) return;
    if (!job.steps.length) { toast('Every axis is already in place'); return; }
    const total = job.steps.reduce((acc, x) => acc + (x.seconds || 0), 0);

    const yes = await confirmBox({
      title: `Apply "${label}" to the rig?`,
      html: `
        <div class="bxnote">Makes the ${job.steps.length} moves below <b>one at a time</b>, in the order of the
          axis table. About ${fmt.secs(total)}.</div>
        <div class="mvlist">${job.steps.map((x) => `<div>
          <span>${esc(x.label)}${x.why ? `<em>${esc(x.why)}</em>` : ''}</span>
          <span>${x.known_from ? esc(controls[x.axis].format(x.from)) : '?'} → <b>${esc(controls[x.axis].format(x.to))}</b></span>
        </div>`).join('')}</div>
        ${skippedText}
        ${notes.length ? `<div class="bxnote warn">${notes.map(esc).join('<br>')}</div>` : ''}
        ${snap?.simulation ? '<div class="bxnote">Simulation: nothing is sent to the Pis.</div>'
          : '<div class="bxnote warn">The rig will really move. Make sure nobody is in the room.</div>'}`,
      ok: `Make ${job.steps.length} moves`, cancel: 'Do not move',
    });
    if (!yes) return;

    const r = await POST('/api/room/apply', { name: label, axes: targets, source: '3d' });
    if (!isOk(r)) { toast(errorText(r, 'The setup was not accepted'), 'bad', 7000); return; }
    if (!r.job.steps.length) { toast('Every axis is already in place'); return; }
    poll();
  }

  /**
   * Home one cart: its device's Home sequence (with the cart's before-home rules), after a
   * confirmation listing every command. Afterwards its position is known and its controls unlock.
   */
  async function homeCart(cartId, label) {
    if (busyJob()) { toast('The rig is moving: wait for it to finish', 'warn'); return; }
    const url = `/api/room/carts/${encodeURIComponent(cartId)}/home`;
    const p = await GET(url);
    if (!isOk(p)) { await alertBox({ title: `Cannot home ${label}`, html: refusal(p, 'No Home sequence') }); return; }
    const total = p.steps.reduce((acc, x) => acc + (x.seconds || 0), 0);
    const yes = await confirmBox({
      title: `Home ${label}?`,
      html: `
        <div class="bxnote">Sends the Home sequence of <b>${esc(p.device)}</b>, one command at a time
          (about ${fmt.secs(total)}). Afterwards its position is known and its controls unlock.</div>
        <div class="mvlist">${p.steps.map((x, i) => `<div><span>${i + 1}. ${esc(x.label)}</span>
          <code>${esc(x.command)}</code></div>`).join('')}</div>
        ${p.simulated ? '<div class="bxnote">Simulation: nothing is sent to the Pi.</div>'
          : `<div class="bxnote warn">The rig will really move: <b>every axis of this cart runs to its home
            switch</b>, and it cannot be stopped halfway. Make sure nobody and no cable is in the way.</div>`}`,
      ok: 'Home', cancel: 'Do not move',
    });
    if (!yes) return;
    const r = await POST(url, { source: '3d' });
    if (!isOk(r)) await alertBox({ title: `${label} was not homed`, html: refusal(r, 'Home was not accepted') });
    poll();
  }

  /** Read the rig once without starting the poll (for the mode-switch dialog). */
  async function probe() {
    try {
      const s = await GET('/api/room/live');
      if (!isOk(s)) throw new Error(errorText(s));
      const found = Object.entries(s.axes || {}).filter(([id]) => controls[id]);
      const devs = Object.values(s.devices || {});
      return {
        state: 'live',
        total: found.length,
        unknown: found.filter(([, a]) => !a.known).length,
        offline: s.simulation ? 0 : devs.filter((d) => d.status !== 'online').length,
        devices: devs.length,
        busy: !!(s.job && ACTIVE.includes(s.job.state)),
      };
    } catch (e) {
      return { state: 'error', error: String(e.message || e) };
    }
  }

  // ── On / off ────────────────────────────────────
  async function enable() {
    if (on) return;
    on = true;
    await poll();
  }

  function disable() {
    on = false;
    gen++;
    clearTimeout(timer);
    timer = null;
    pendingId = null;
    if (statusHost) statusHost.innerHTML = '';
    onPaint(null);
    for (const c of Object.values(controls)) {
      c.refresh();
      c.wrap.classList.remove('moving', 'locked');
      c.wrap.title = '';
      c.tgt.hidden = true;
      c.disable(false);
    }
  }

  return { enable, disable, tick, requestMove, applySetup, homeCart, poll, probe,
           get snapshot() { return snap; },
           get positions() { return { ...wanted }; },
           get busy() { return busyJob(); } };
}
