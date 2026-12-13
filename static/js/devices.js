'use strict';

// Devices page: list, selected device panel, controls, command log, device actions.

// ===== Rendering =====

function renderList() {
  const ids = Object.keys(state.devices);
  $('#count').textContent = ids.length || '';
  if (!ids.length) {
    $('#list').innerHTML = inventoryNote()
      || '<div class="empty">No Pis in deploy/ansible/inventory.yml yet.<br>Add them there: the list follows that file.</div>';
    return;
  }
  $('#list').innerHTML = inventoryNote() + ids.map((id) => {
    const d = state.devices[id];
    const s = statusOf(id);
    const indicator = busyCmd(id) ? '<span class="spin" title="Running a command"></span>' : `<span class="dot ${s}"></span>`;
    return `
      <div class="dv ${id === state.selected ? 'on' : ''}" data-action="select" data-id="${esc(id)}">
        ${indicator}
        <div class="t">
          <b>${esc(label(id))}</b>
          <small>${esc([addressOf(id), cartNote(id)].filter(Boolean).join(' · '))}</small>
          ${healthLine(d.health)}
          ${(d.same_address_as || []).length ? `<small class="dup" title="Two Pis in inventory.yml have the same address: fix the wrong ansible_host there">⚠ Same Pi as ${esc(d.same_address_as.join(', '))}</small>` : ''}
        </div>
        ${alertsFor(id).length ? `<span class="badge offline" title="${esc(alertsFor(id).map((a) => a.text).join('\n'))}">⚠ ${alertsFor(id).length}</span>` : ''}
        <span class="badge ${s}">${STATUS_TEXT[s]}</span>
      </div>`;
  }).join('') + unlinkedHtml();
}

/** What is wrong with inventory.yml (missing, unreadable, a bad entry), shown above the list. */
function inventoryNote() {
  const inv = state.inventory;
  if (!inv || (!inv.error && !(inv.problems || []).length)) return '';
  const lines = [inv.error, ...(inv.problems || [])].filter(Boolean);
  return `<div class="invnote"><b>inventory.yml</b>${lines.map((l) => `<div>${esc(l)}</div>`).join('')}</div>`;
}

/** Monitoring agents (Beszel systems) that belong to no device, listed under the devices. */
function unlinkedHtml() {
  const list = (state.beszel && state.beszel.unlinked) || [];
  if (!list.length) return '';
  return `
    <div class="unl">
      <h2>Unlinked agents <span class="n">${list.length}</span></h2>
      ${list.map((u) => `
        <div class="dv static">
          <span class="dot ${u.status === 'up' ? 'online' : 'offline'}"></span>
          <div class="t"><b>${esc(u.name)}</b><small>Monitoring agent · ${esc(u.status)}</small></div>
        </div>`).join('')}
      <p class="hint">Pis reporting health data that no device is linked to. Link one from a device's
        Health section, or add the Pi to deploy/ansible/inventory.yml (it links by itself).</p>
    </div>`;
}

/** A number input + button for one move ("Move to" / "Move by") of a group. */
function moveHtml(m) {
  const range = 'min' in m ? ` min="${m.min}" max="${m.max}"` : '';
  return `
    <div class="mv">
      <input type="number" step="1"${range} id="mv-${esc(m.prefix)}" placeholder="${esc(m.unit)}" data-enter="move-${esc(m.prefix)}">
      <button class="cmd primary" id="move-${esc(m.prefix)}" data-action="move"
        data-prefix="${esc(m.prefix)}" data-timeout="${m.timeout}" title="${esc(m.prefix)},&lt;value&gt;">${esc(m.label)}</button>
    </div>`;
}

/** The value typed for a move, or null (with a message) when it is missing or out of range. */
function moveValue(input) {
  const v = input.value.trim();
  if (v === '' || !Number.isFinite(Number(v))) { toast('Enter a number first', 'error'); input.focus(); return null; }
  if (input.min !== '' && (Number(v) < Number(input.min) || Number(v) > Number(input.max))) {
    toast(`The firmware accepts ${input.min} … ${input.max}`, 'error'); input.focus(); return null;
  }
  return v;
}

function groupHtml(g) {
  const buttons = g.actions.map((a) => `
    <button class="cmd" data-action="cmd" data-cmd="${esc(a.cmd)}" data-timeout="${a.timeout}" title="${esc(a.cmd)}">${esc(a.label)}</button>`).join('');
  return `
    <div class="grp">
      <div class="gh"><b>${esc(g.title)}</b><span>${esc(g.range)}</span></div>
      <div class="btns">${buttons}</div>
      ${[g.move, g.move_by].filter(Boolean).map(moveHtml).join('')}
    </div>`;
}

/** Fill the Controls area of the selected device from its catalog. */
function renderControls() {
  const el = $('#groups');
  if (!el) return;
  const catalog = shownCatalog(state.selected);
  const html = catalog ? catalog.groups.map(groupHtml).join('')
    : `<div class="empty">No buttons: inventory.yml gives this Pi no known cart (cart: ${esc((state.devices[state.selected] || {}).cart || 'none')})</div>`;
  if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  renderLock();
}

/**
 * The buttons a device shows: its Pi's own catalog, else the copy for the cart inventory.yml gives
 * it, so every button is on screen even before the Pi answers (locked until it does, see controlsLock).
 */
function shownCatalog(id) {
  const d = state.devices[id];
  return state.catalogs[id] || (d && state.cartCatalogs[d.cart]) || null;
}

/** Load the catalog copies once (static/catalogs.json). */
async function loadCartCatalogs() {
  try {
    state.cartCatalogs = await (await fetch(document.body.dataset.catalogs)).json();
  } catch {
    state.cartCatalogs = {};       // the Pi's own catalog still shows once it answers
  }
  renderControls();
  renderPark();
}

/**
 * Why a device's controls cannot be used right now, or null when nothing is wrong. Until then
 * everything that sends to the cart is locked — buttons, inputs, Send, speakers, Home & park — and
 * the reason shows above them. A command running is not a lock: only its own wait (see renderLock).
 */
function controlsLock(id) {
  const d = state.devices[id];
  if (!state.serverUp) return 'No connection to the control server.';
  if (!d) return 'This Pi is not in inventory.yml.';
  if ((d.same_address_as || []).length) {
    return `inventory.yml gives this Pi the same address as ${d.same_address_as.join(', ')}: `
      + 'a command could reach the wrong cart. Fix its ansible_host.';
  }
  switch (statusOf(id)) {
    case 'no-ip': return 'No IP address yet: fill in ansible_host in inventory.yml and run Ansible.';
    case 'checking': return 'Checking the connection to the Pi…';
    case 'offline': return `Cannot reach the Pi at ${d.host}:${d.port}: check that it is on and on the network, then press Test.`;
    case 'no-arduino': return 'The Pi answers, but its Arduino does not: check the Arduino\'s USB cable and power, then press Test.';
    default: break;
  }
  if (d.cart_problem) return d.cart_problem;
  if (!state.catalogs[id]) {
    const error = state.catalogErrors[id];
    return error ? `Cannot load the buttons from the Pi: ${error}` : 'Loading the buttons from the Pi…';
  }
  return null;
}

/** Fetch a device's command catalog once it is reachable. Resolves to the catalog or null. */
async function loadCatalog(id) {
  if (state.catalogs[id]) return state.catalogs[id];
  if (state.loading[id] || ['no-ip', 'offline'].includes(statusOf(id))) return null;   // nobody to ask
  state.loading[id] = true;
  const res = await api('GET', `/api/pi/${encodeURIComponent(id)}/commands`);
  delete state.loading[id];
  if (res.ok) {
    state.catalogs[id] = res.data;
    delete state.catalogErrors[id];
  } else {
    state.catalogErrors[id] = res.error;
  }
  if (id === state.selected) { renderControls(); renderPark(); }   // parking row now knows axis names
  return state.catalogs[id] || null;
}

/** Timeout (s) the Pi's catalog gives a command, falling back to its default. */
function timeoutFor(catalog, cmd) {
  const actions = catalog.groups.flatMap((g) => g.actions);
  const action = actions.find((a) => a.cmd === cmd);
  return action ? action.timeout : catalog.default_timeout;
}

/** Full re-render of the right panel. Only on device switch / add / remove. */
function renderDetail() {
  const id = state.selected;
  if (!id || !state.devices[id]) {
    $('#detail').innerHTML = '<div class="empty" style="margin:auto">Select a device on the left, or add one.</div>';
    return;
  }
  state.renaming = false;
  $('#detail').dataset.id = id;
  $('#detail').innerHTML = `
    <div class="head">
      <div class="t">
        <div id="d-title-box"><h1 data-action="rename" title="Click to rename"><span id="d-title"></span><span class="pen">✎</span></h1></div>
        <small id="d-sub"></small>
      </div>
      <span class="badge" id="d-badge"></span>
      <button id="d-page" data-action="pi-page">Pi page ↗</button>
      <button id="d-test" data-action="test">Test</button>
    </div>
    <div class="lock" id="lock" hidden></div>
    <div class="health" id="health"></div>
    <div class="park" id="park"></div>
    <div class="spkp" id="speakers" hidden></div>
    <h2>Controls</h2>
    <div class="grow"><div class="groups" id="groups"></div></div>
    <div class="custom">
      <input type="text" id="custom" placeholder="Custom command" maxlength="64" data-enter="custom-send">
      <button class="cmd" id="custom-send" data-action="custom">Send</button>
    </div>
    <div class="hist" id="hist"></div>`;
  updateHeader();
  renderHealth();
  renderPark();
  renderSpeakers();
  renderHistory();
  loadLog(id);
  loadCatalog(id);      // marks the device as loading before the first paint
  renderControls();
}

/** Patch name / address / badge in place (keeps inputs and the rename box alive). */
function updateHeader() {
  const id = state.selected;
  const d = state.devices[id];
  if (!d || !$('#d-badge')) return;
  if (!state.renaming) $('#d-title').textContent = label(id);
  $('#d-sub').textContent = [d.name, addressOf(id), cartNote(id), d.app_version]
    .filter(Boolean).join(' · ');
  const s = statusOf(id);
  $('#d-badge').className = `badge ${s}`;
  $('#d-badge').textContent = STATUS_TEXT[s];
  // Usable whenever there is an address, even offline: looking moves nothing.
  const page = piPageUrl(id);
  $('#d-page').disabled = !page;
  $('#d-page').title = page ? `Open ${page} in a new tab: this Pi's status and recent commands (read only)`
                            : 'No IP address yet';
}

/** Open the selected Pi's own page in a new tab. It only shows; nothing is sent. */
function openPiPage() {
  const page = piPageUrl(state.selected);
  if (page) window.open(page, '_blank', 'noopener');
}

function renderHistory() {
  const el = $('#hist');
  if (!el) return;
  const log = state.logs[state.selected];
  const note = log && log.note ? `<div class="note">${esc(log.note)}</div>` : '';
  const items = historyItems(state.selected);
  if (!items.length) {
    el.innerHTML = `${note}<div class="empty">No commands yet</div>`;
    return;
  }
  el.innerHTML = note + items.map((h) => {
    const result = h.pending
      ? `<span class="spin"></span><span class="res idle" data-elapsed="${h.startedAt}">Running…</span>`
      : `<span class="res ${h.cls}">${esc(h.text)}</span>`;
    return `
      <div class="it">
        <div class="lh"><code>${esc(h.cmd)}</code><span class="sp"></span>${result}<time>${clock(h.at)}</time></div>
        ${linesHtml(h.lines)}
      </div>`;
  }).join('');
  tickElapsed();
}

/** The Arduino's answer, at most LOG_LINES_SHOWN lines (a long dump stays one scroll away). */
function linesHtml(lines) {
  if (!lines || !lines.length) return '';
  const more = lines.length - LOG_LINES_SHOWN;
  const shown = more > 0 ? lines.slice(0, LOG_LINES_SHOWN) : lines;
  return `<pre>${esc(shown.join('\n'))}${more > 0 ? `\n… ${more} more lines` : ''}</pre>`;
}

/**
 * Enable the selected device's controls only when nothing is wrong (controlsLock) and no command
 * runs; say why they are locked; mark the running command's button.
 */
function renderLock() {
  const id = state.selected;
  const lock = controlsLock(id);
  const cmd = busyCmd(id);
  const waiting = !!cmd || statusOf(id) === 'busy';     // busy: the Pi runs something, maybe not ours
  const prefix = cmd ? cmd.split(',')[0] : null;
  $$('#detail .cmd').forEach((b) => {
    b.disabled = !!lock || waiting || b.dataset.out === '1';     // speaker out of reach stays off
    b.classList.toggle('running', !!cmd && (b.dataset.cmd === cmd || b.dataset.prefix === prefix));
  });
  $$('#groups input, #custom').forEach((input) => { input.disabled = !!lock; });
  const note = $('#lock');
  if (note) {
    note.hidden = !lock;
    note.textContent = lock ? `Controls locked: ${lock}` : '';
  }
  // Test stays usable when the Pi or its Arduino is down: it is how you check again.
  const test = $('#d-test');
  if (test && test.textContent === 'Test') test.disabled = waiting || !state.serverUp || statusOf(id) === 'no-ip';
}

function tickElapsed() {
  $$('[data-elapsed]').forEach((el) => {
    const s = Math.floor((Date.now() - Number(el.dataset.elapsed)) / 1000);
    el.textContent = `Running… ${s}s`;
  });
}

function setServerUp(up) {
  $('#nav-dot').className = 'st ' + (up ? 'ok' : 'dead');
  if (up === state.serverUp) return;
  state.serverUp = up;
  renderLock();
  toast(up ? 'Connection to the control server restored' : 'Lost connection to the control server', up ? 'info' : 'error');
}

// ===== Command list =====
// The Pi keeps its own log of its last commands (GET /api/pi/<id>/log): every command it ran,
// sent from here, a Live / ACQUA job, the Pi's own page or another tab, with the Arduino's
// answer (the lines so far while one runs). That is what the list shows. This page's own list
// is the fallback, for a Pi that cannot be asked right now or runs an older version.

const NO_ANSWER = {
  TIMEOUT_NO_TERMINAL: 'No answer (timed out)',
  DESYNC_RECOVERY_TIMEOUT: 'Still waiting for the previous answer',
  SERIAL_DISCONNECTED: 'Arduino not connected',
};

async function loadLog(id) {
  if (!id || state.logLoading[id] || ['offline', 'no-ip'].includes(statusOf(id))) return;
  state.logLoading[id] = true;
  const res = await api('GET', `/api/pi/${encodeURIComponent(id)}/log`, null, 8000);
  state.logLoading[id] = false;
  const before = state.logs[id];
  if (res.ok) {
    // The Pi's clock may differ from this computer's: place entries by their age instead.
    const offset = Date.now() - res.data.now * 1000;
    state.logs[id] = { entries: res.data.log.map((e) => logItem(e, offset)), note: null };
  } else {
    const keep = !res.data.outdated && before ? before.entries : null;
    state.logs[id] = { entries: keep, note: keep
      ? `Not updated: ${res.error}`
      : `${res.error}. Showing only the commands sent from this page.` };
  }
  if (id === state.selected) renderHistory();
}

function logItem(e, offset) {
  const at = new Date(e.at * 1000 + offset);
  if (e.running) return { cmd: e.command, at, lines: e.lines, pending: true, startedAt: at.getTime() };
  return { cmd: e.command, at, lines: e.lines, ...entryLabel(e) };
}

/** The result of a finished log entry. */
function entryLabel(e) {
  if (e.error) return { text: NO_ANSWER[e.error] || e.error, cls: 'fail' };
  return resultLabel(e.result, e.lines);
}

/** What the list shows: the Pi's log, plus a command sent from here a moment ago that is not in it yet. */
function historyItems(id) {
  const log = state.logs[id];
  const local = state.history[id] || [];
  if (!log || !log.entries) return local;
  const waiting = local.filter((h) => h.pending && !log.entries.some((e) => e.pending && e.cmd === h.cmd));
  return [...waiting, ...log.entries];
}

function pushHistory(id, entry) {
  const list = state.history[id] || (state.history[id] = []);
  list.unshift({ ...entry, startedAt: entry.at.getTime() });
  if (list.length > HISTORY_MAX) list.length = HISTORY_MAX;
  if (id === state.selected) renderHistory();
  return list[0];
}

function finishHistory(id, entry, fields) {
  Object.assign(entry, fields, { pending: false });
  if (id === state.selected) renderHistory();
}

/** The firmware's last line (OK / ERROR) as a label; for ERROR, why, as far as the answer tells. */
function resultLabel(result, lines) {
  if (result === 'OK') return { text: 'Done', cls: 'ok', ok: true };
  if (result == null) {
    // "?" answered with the rig name but no OK / ERROR line: an answer all the same
    return lines.length ? { text: 'Answered, no OK', cls: 'warn', ok: true } : { text: 'No answer', cls: 'fail', ok: false };
  }
  if (result !== 'ERROR') return { text: result, cls: 'idle', ok: false };
  const text = lines.join(' ');
  if (/max travel\s*=\s*-\d/i.test(text)) return { text: 'Not calibrated', cls: 'warn', ok: false };
  if (/range must be|exceeded max travel/i.test(text)) return { text: 'Out of range', cls: 'warn', ok: false };
  return { text: 'Error', cls: 'fail', ok: false };
}

/** A successful /command answer as a list entry. */
function interpretResult(piResponse) {
  const r = piResponse || {};
  const lines = Array.isArray(r.arduino_response) ? r.arduino_response : [];
  return { ...resultLabel(r.arduino_result, lines), lines };
}

async function runCommand(id, cmd, timeout) {
  if (busyCmd(id)) {
    toast(`${label(id)} is busy running ${busyCmd(id)}`, 'error');
    return false;
  }
  state.running[id] = { cmd, startedAt: Date.now() };
  const entry = pushHistory(id, { cmd, at: new Date(), pending: true });
  renderList();
  if (id === state.selected) renderLock();
  setTimeout(() => loadLog(id), 400);          // the Pi's log shows the answer as it comes in

  // Server waits up to timeout + 5 s for the Pi; give it a little more before giving up here.
  const res = await api('POST', `/api/pi/${encodeURIComponent(id)}/command`, { command: cmd, timeout }, (timeout + 15) * 1000);

  delete state.running[id];
  // The last poll may still say "running" for this device; clear it so the buttons
  // unlock now instead of on the next poll.
  if (state.devices[id] && state.devices[id].running === cmd) state.devices[id].running = null;
  let ok = false;
  if (res.ok) {
    const r = interpretResult(res.data.pi_response);
    finishHistory(id, entry, r);
    if (state.devices[id]) state.devices[id].status = 'online';
    ok = r.ok;
  } else {
    const text = res.status === 409 ? `Busy: ${res.error}` : res.error;
    finishHistory(id, entry, { text, cls: 'fail', lines: [] });
    if (res.data.pi_status && state.devices[id]) state.devices[id].status = res.data.pi_status;
  }
  renderList();
  if (id === state.selected) { updateHeader(); renderLock(); }
  loadLog(id);
  return ok;
}

const MOVE_WARNING = 'The rig moves for real. Make sure nothing and nobody is in its way.';

/**
 * A command that only asks something (a position, the cart type, "?"): it never moves anything.
 * The catalog marks its query buttons; anything else, a typed command included, may move.
 */
function isQuery(catalog, cmd) {
  const name = cmd.split(',')[0].trim();
  if (name === '?') return true;                                   // the rig-name query (Test)
  const actions = ((catalog && catalog.groups) || []).flatMap((g) => g.actions);
  return actions.some((a) => a.cmd === name && a.query);
}

/**
 * A command in the words of the cart's own buttons: "X Axis · Home", "Elevator · Move to 118 cm",
 * "Rotation · Camera to top". A command no button sends is a "Custom command".
 */
function describeCommand(catalog, cmd) {
  const [name, value] = cmd.split(',').map((part) => part.trim());
  for (const g of (catalog && catalog.groups) || []) {
    const action = g.actions.find((a) => a.cmd === name);
    if (action && value === undefined) return `${g.title} · ${action.label}`;
    const move = [g.move, g.move_by].find((m) => m && m.prefix === name);
    if (move && value !== undefined) {
      return `${g.title} · ${move.label} ${value}${move.unit === '°' ? '°' : ` ${move.unit}`}`;
    }
  }
  return 'Custom command';
}

/**
 * The axes that a plan's absolute moves (SXMA,500 / RM,90 / TO,750) or fixed positions
 * (SXML / SXMR / RT / RB) would move while not homed since their Arduino restarted. Nothing homes
 * by itself: before a Home the firmware counts from wherever the axis stood at power-on. A move is
 * fine when the same plan sends that axis's Home before it (Home & park). A Home pressed on the
 * Pi's own page is not seen here; if the check itself fails, nothing is reported.
 */
async function unhomedAxes(id, cmds) {
  const query = cmds.map((c) => `command=${encodeURIComponent(c)}`).join('&');
  const res = await api('GET', `/api/pi/${encodeURIComponent(id)}/home-check?${query}`);
  const unhomed = (res.ok && res.data.unhomed) || [];
  return unhomed.filter((u) => !cmds.slice(0, cmds.indexOf(u.command)).includes(u.home_command));
}

/**
 * The one confirmation for everything that moves the real rig — a button, a typed command, a
 * speaker, Home & park, Home all — so a slip of the mouse moves nothing. It lists every step of
 * every device in the words of its buttons, warns about axes that are not homed, and resolves true
 * to go ahead. Steps that only ask something are sent without asking.
 * plan: [{ id, cmds }]; intro: an optional first line saying what the action does.
 */
async function confirmMoves(title, plan, intro = null) {
  // The buttons are locked then anyway; this also stops a click that raced the lock.
  const locked = plan.find((p) => controlsLock(p.id));
  if (locked) { toast(`${label(locked.id)}: ${controlsLock(locked.id)}`, 'error'); return false; }
  const moving = plan.filter((p) => !p.cmds.every((c) => isQuery(state.catalogs[p.id], c)));
  if (!moving.length) return true;
  const unhomed = (await Promise.all(moving.map((p) => unhomedAxes(p.id, p.cmds)))).flat();
  const lines = intro ? [intro, ''] : [];
  for (const p of moving) {
    lines.push(`${label(p.id)}:`,
      ...p.cmds.map((c, i) => `${i + 1}. ${describeCommand(state.catalogs[p.id], c)} (${c})`), '');
  }
  lines.push(MOVE_WARNING);
  for (const u of unhomed) {
    lines.push('', `⚠ ${u.axis} is not homed since the Arduino last restarted, so ${u.command} `
      + `would start from an unknown zero and may end up anywhere. Press Home (${u.home_command}) first.`);
  }
  return confirmDialog(unhomed.length ? 'Axis not homed' : title, lines.join('\n'),
    unhomed.length ? 'Send anyway' : 'Move');
}

/** Confirm and send one command to the selected device. Resolves to true when it was sent. */
async function runOnSelected(cmd, timeout) {
  const id = state.selected;
  if (!id) return false;
  if (!(await confirmMoves(`Move ${label(id)}?`, [{ id, cmds: [cmd] }]))) return false;
  runCommand(id, cmd, timeout);
  return true;
}

/** Send what was typed in an input; empty the input once it was sent (kept when cancelled). */
async function sendTyped(input, cmd, timeout) {
  if (await runOnSelected(cmd, timeout)) input.value = '';
}

/** Explains what Test does before it runs. Resolves true to go ahead. */
function confirmTest(subject) {
  return confirmDialog(`Test ${subject}?`, [
    'Sends "?" to the Arduino (it asks for the rig name) and waits up to 3 seconds. Nothing moves.',
    '',
    '• If the Arduino answers: the status becomes Online, and "?" with the Arduino\'s answer '
    + '(the rig name, then OK) appears in the command list.',
    '• If not: the status shows why: No Arduino (the Pi answers, the Arduino does not) '
    + 'or Offline (the Pi itself cannot be reached).',
    '',
    `The status is also checked by itself every ${POLL_MS / 1000} seconds; Test checks it right now.`,
  ].join('\n'), 'Send ?');
}

async function testSelected() {
  const id = state.selected;
  if (id && await confirmTest(label(id))) testDevice(id);
}

async function testDevice(id, quiet = false) {
  const btn = id === state.selected ? $('#d-test') : null;
  if (btn) { btn.disabled = true; btn.textContent = 'Testing…'; }

  const res = await api('POST', `/api/pi/${encodeURIComponent(id)}/test`, null, 10000);
  if (state.devices[id] && res.data.pi_status) state.devices[id].status = res.data.pi_status;
  if (!quiet) {
    if (res.ok) toast(`${label(id)} connected`);
    else toast(`${label(id)}: ${res.error}`, 'error');
  }

  if (btn && btn.isConnected) { btn.textContent = 'Test'; btn.disabled = !!busyCmd(id); }
  renderList();
  if (id === state.selected) { updateHeader(); loadLog(id); }    // the "?" and its answer
  return res.ok;
}

async function testAll() {
  const ids = deployedIds();                    // a Pi without an IP has nothing to test
  if (!ids.length) { toast('No Pi has an IP address yet', 'error'); return; }
  if (!(await confirmTest(`all ${ids.length} devices with an IP`))) return;
  const btn = $('#btn-test-all');
  btn.disabled = true;
  btn.textContent = 'Testing…';
  const results = await Promise.all(ids.map((id) => testDevice(id, true)));
  btn.disabled = false;
  btn.textContent = 'Test all connections';
  const up = results.filter(Boolean).length;
  toast(`${up} of ${ids.length} online`, up === ids.length ? 'info' : 'error');
}

function startRename() {
  const id = state.selected;
  if (!id || state.renaming) return;
  state.renaming = true;
  const d = state.devices[id];
  const box = $('#d-title-box');
  box.innerHTML = `<input type="text" class="rn" maxlength="64" placeholder="${esc(d.name)}" value="${esc(d.alternative_name || '')}">`;
  const input = $('input', box);

  let finished = false;
  const finish = async (save) => {
    if (finished) return;
    finished = true;
    const previous = d.alternative_name || '';
    const alt = input.value.trim();

    // Optimistic: show the new name right away, roll back if the server refuses.
    if (save && alt !== previous) d.alternative_name = alt;
    state.renaming = false;
    restoreTitle();
    renderList();

    if (save && alt !== previous) {
      const res = await api('PATCH', `/api/pi/${encodeURIComponent(id)}`, { alternative_name: alt });
      if (!res.ok) {
        if (state.devices[id]) state.devices[id].alternative_name = previous;
        toast(`Rename failed: ${res.error}`, 'error');
        renderList();
        if (id === state.selected) updateHeader();
      }
    }
  };
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') finish(true);
    if (e.key === 'Escape') { e.stopPropagation(); finish(false); }
  });
  input.addEventListener('blur', () => finish(true));
  input.focus();
  input.select();

  function restoreTitle() {
    if (!box.isConnected) return;          // user already switched device
    box.innerHTML = '<h1 data-action="rename" title="Click to rename"><span id="d-title"></span><span class="pen">✎</span></h1>';
    updateHeader();
  }
}
