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
  const catalog = state.catalogs[state.selected];
  if (catalog) {
    el.innerHTML = catalog.groups.map(groupHtml).join('');
  } else {
    const error = state.catalogErrors[state.selected];
    const text = state.loading[state.selected] ? 'Loading controls…'
      : error ? `Cannot load the controls from this Pi: ${esc(error)}`
      : 'Controls appear once this Pi is reachable.';
    el.innerHTML = `<div class="empty">${text}</div>`;
  }
  renderBusy();
}

/** Fetch a device's command catalog once it is reachable. Resolves to the catalog or null. */
async function loadCatalog(id) {
  if (state.catalogs[id]) return state.catalogs[id];
  if (state.loading[id]) return null;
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
      <button id="d-test" data-action="test">Test</button>
    </div>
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

/** Disable this device's command buttons while it is busy; highlight the running one. */
function renderBusy() {
  const id = state.selected;
  const cmd = busyCmd(id);
  const prefix = cmd ? cmd.split(',')[0] : null;
  $$('#detail .cmd').forEach((b) => {
    b.disabled = !!cmd || b.dataset.out === '1';     // speaker out of reach stays off
    b.classList.toggle('running', !!cmd && (b.dataset.cmd === cmd || b.dataset.prefix === prefix));
  });
  const test = $('#d-test');
  if (test && test.textContent === 'Test') test.disabled = !!cmd;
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
  const r = e.result ? resultLabel(e.result, e.lines) : { text: NO_ANSWER[e.error] || e.error || 'No answer', cls: 'fail' };
  return { cmd: e.command, at, lines: e.lines, ...r };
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
  if (result !== 'ERROR') return { text: result || 'No answer', cls: 'idle', ok: false };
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
  if (id === state.selected) renderBusy();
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
  if (id === state.selected) { updateHeader(); renderBusy(); }
  loadLog(id);
  return ok;
}

/**
 * Before an absolute move (SXMA,500 / RM,90 / TO,750) or a fixed position (SXML / SXMR / RT / RB)
 * on an axis that is not homed since its Arduino restarted: ask first. Nothing homes by itself,
 * and before a Home the firmware counts from wherever the axis stood at power-on.
 * Resolves true to go ahead. Only a warning: a Home pressed on the Pi's own page is not seen here,
 * and if the check itself fails the command goes ahead as before.
 */
async function confirmHomed(id, cmds) {
  const query = cmds.map((c) => `command=${encodeURIComponent(c)}`).join('&');
  const res = await api('GET', `/api/pi/${encodeURIComponent(id)}/home-check?${query}`);
  const first = res.ok && res.data.unhomed && res.data.unhomed[0];
  if (!first) return true;
  return confirmDialog(
    'Axis not homed',
    `${first.axis} is not homed since the Arduino last restarted, so ${first.command} would start from `
    + `an unknown zero and may end up anywhere. Press Home (${first.home_command}) first. Send anyway?`,
    'Send anyway');
}

async function runOnSelected(cmd, timeout) {
  const id = state.selected;
  if (!id) return;
  if (!(await confirmHomed(id, [cmd]))) return;
  runCommand(id, cmd, timeout);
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
  if (id === state.selected) updateHeader();
  return res.ok;
}

async function testAll() {
  const ids = deployedIds();                    // a Pi without an IP has nothing to test
  if (!ids.length) { toast('No Pi has an IP address yet', 'error'); return; }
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
