/**
 * "Check all positions", on the Devices page and in the 3D room: every device with an IP is asked
 * where each of its axes is (POST /api/pi/<id>/positions, mcc/positions.py). Homing is done by
 * hand; an axis that answers a position is homed, and the control center records it there. Any
 * other answer means it still needs a Home. Nothing moves.
 *
 * The answers fill a panel that stays open beside the page, not a dialog: everything else stays
 * usable while the devices answer. Any element with data-check-positions starts a check (each
 * page's button) and says "Checking…" meanwhile.
 *
 * Plain script (no modules) so both pages can include it. The <script> tag's data-theme="dark|light"
 * fits it to the page, data-right / data-top move it clear of a side panel or a bar, data-devices is where the Devices
 * page is (a device's name opens it there; empty: this page). Requests go through the page's api()
 * when it has one: the Devices page asks for the API token there, and /preview answers in the
 * browser, so nothing reaches a Pi from the preview.
 */
(function () {
  'use strict';

  // ===== Config =====

  const tag = document.currentScript;
  const THEME = tag.dataset.theme === 'dark' ? 'dark' : 'light';
  const RIGHT = tag.dataset.right || '14px';
  const TOP = tag.dataset.top || '14px';
  const DEVICES_PAGE = tag.dataset.devices || '';
  const TOKEN_KEY = 'mcc-api-token';                  // same key as the rest of the UI
  const TIMEOUT_MS = 60000;                           // one device: every axis, one after another
  const LABEL = 'Check all positions';
  const STATES = {
    known: { chip: 'Known', tip: 'It answered a position: homed (or absolute). The control center counts it as homed, there.' },
    needs_home: { chip: 'Needs Home', tip: 'It answered without a position: press its Home' },
    no_answer: { chip: 'No answer', tip: 'It could not be asked' },
  };

  // ===== State =====

  const ui = { ids: [], names: {}, results: {}, running: false, error: '' };

  // ===== Helpers =====

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /** fetch that never throws: { ok, data, error } */
  async function fetchJson(method, url, timeoutMs) {
    const headers = {};
    try { const t = localStorage.getItem(TOKEN_KEY); if (t) headers.Authorization = `Bearer ${t}`; } catch { /* no storage */ }
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), timeoutMs);
    try {
      const res = await fetch(url, { method, headers, signal: abort.signal });
      const data = await res.json().catch(() => ({}));
      const ok = res.ok && data.status === 'success';
      const error = ok ? '' : (res.status === 401
        ? 'API token needed: enter it on the dashboard first' : data.error || `HTTP ${res.status}`);
      return { ok, data, error };
    } catch {
      return { ok: false, data: {}, error: abort.signal.aborted ? 'No answer in time' : 'Cannot reach the control server' };
    } finally {
      clearTimeout(timer);
    }
  }

  const request = (method, url, timeoutMs = 10000) => (typeof window.api === 'function'
    ? window.api(method, url, method === 'POST' ? {} : undefined, timeoutMs)
    : fetchJson(method, url, timeoutMs));

  // ===== Checking =====

  async function check() {
    if (ui.running) return;
    Object.assign(ui, { ids: [], names: {}, results: {}, running: true, error: '' });
    root.hidden = false;
    render();
    const list = await request('GET', '/api/pis');
    const pis = (list.ok && list.data.pis) || {};
    ui.ids = Object.keys(pis).filter((id) => pis[id].host);       // a Pi without an IP is not deployed yet
    ui.names = Object.fromEntries(ui.ids.map((id) => [id, pis[id].alternative_name || pis[id].name || id]));
    if (!list.ok) ui.error = list.error;
    else if (!ui.ids.length) ui.error = 'No Pi has an IP address yet';
    render();
    // Devices answer in parallel; one device's queries go one after another on the server.
    await Promise.all(ui.ids.map(async (id) => {
      const res = await request('POST', `/api/pi/${encodeURIComponent(id)}/positions`, TIMEOUT_MS);
      ui.results[id] = res.ok ? { axes: res.data.axes } : { error: res.error };
      render();
    }));
    ui.running = false;
    render();
  }

  /** Counts of every axis answered so far, by state. */
  function counts() {
    const c = { total: 0, known: 0, needs_home: 0, no_answer: 0 };
    for (const r of Object.values(ui.results)) {
      for (const a of r.axes || []) { c.total++; c[a.state]++; }
    }
    return c;
  }

  // ===== Render =====

  function answerCell(a) {
    if (!a.answer) return '—';
    if (a.state !== 'known') return esc(a.answer);
    if (!a.reads) return `${esc(a.answer)} <small>homed (${esc(a.command)} does not say where)</small>`;
    const value = typeof a.value === 'number' ? `${esc(a.answer)} ${esc(a.unit)}` : esc(a.answer);
    return a.absolute ? `${value} <small>absolute: needs no Home</small>` : value;
  }

  function deviceBlock(id) {
    const r = ui.results[id];
    const head = (right) => `<div class="p-dev"><a class="p-nm" href="${esc(DEVICES_PAGE)}#device=${esc(encodeURIComponent(id))}"
        title="Open this device on the Devices page">${esc(ui.names[id])}</a><span class="p-sp"></span>${right}</div>`;
    if (!r) return head('<span class="p-asking">Asking…</span>');
    if (r.error) return head('<span class="p-chip no_answer">No answer</span>') + `<div class="p-err">${esc(r.error)}</div>`;
    const known = r.axes.filter((a) => a.state === 'known').length;
    const rows = r.axes.map((a) => `<tr class="${a.state}">
        <td>${esc(a.axis)}</td><td><code>${esc(a.command)}</code></td><td class="p-ans">${answerCell(a)}</td>
        <td><span class="p-chip ${a.state}" title="${esc(STATES[a.state].tip)}">${STATES[a.state].chip}</span></td></tr>`).join('');
    return head(`<span class="p-n${known === r.axes.length ? ' all' : ''}">${known} of ${r.axes.length}</span>`)
      + `<table><tbody>${rows}</tbody></table>`;
  }

  function render() {
    for (const b of document.querySelectorAll('[data-check-positions]')) {
      b.disabled = ui.running;
      b.textContent = ui.running ? 'Checking…' : LABEL;
    }
    if (root.hidden) return;
    const c = counts();
    const failed = ui.ids.filter((id) => ui.results[id] && ui.results[id].error).length;
    const waiting = ui.ids.length - Object.keys(ui.results).length;
    const done = !waiting && !ui.error && c.total > 0 && c.known === c.total && !failed;
    const notDone = c.total ? Math.round(((c.total - c.known) / c.total) * 100) : 0;

    let headline;
    if (ui.error) headline = ui.error;
    else if (ui.running && !ui.ids.length) headline = 'Asking the control server…';
    else if (waiting) headline = `Asking ${waiting} of ${ui.ids.length} devices…`;
    else if (done) headline = `All ${c.total} axes know their position`;
    else headline = `${c.known} of ${c.total} axes know their position · ${notDone}% not done`;
    const parts = [];
    if (c.needs_home) parts.push(`${c.needs_home} need${c.needs_home === 1 ? 's' : ''} a Home`);
    if (c.no_answer) parts.push(`${c.no_answer} no answer`);
    if (failed) parts.push(`${failed} device${failed === 1 ? '' : 's'} not checked`);

    root.innerHTML = `
      <div class="p-top">
        <h3>Positions</h3><span class="p-sp"></span>
        <button data-pos="again" ${ui.running ? 'disabled' : ''}>${ui.running ? 'Checking…' : 'Check again'}</button>
        <button class="p-x" data-pos="close" title="Close">×</button>
      </div>
      <div class="p-sum${done ? ' ok' : ''}">${esc(headline)}</div>
      <div class="p-bar" title="${c.known} of ${c.total} known"><i style="width:${c.total ? (c.known / c.total) * 100 : 0}%"></i></div>
      ${parts.length ? `<div class="p-parts">${esc(parts.join(' · '))}</div>` : ''}
      <p class="p-note">A position means the axis is homed, and the control center records it.
        Homing is done by hand on each device. Nothing moves here.</p>
      <div class="p-list">${ui.ids.map(deviceBlock).join('')}</div>`;
  }

  // ===== Panel =====

  const root = document.createElement('aside');
  root.className = `mpos ${THEME}`;
  root.id = 'pos-panel';
  root.hidden = true;
  root.style.right = RIGHT;
  root.style.top = TOP;
  root.style.maxHeight = `calc(100vh - ${TOP} - 14px)`;
  document.body.appendChild(root);

  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-check-positions]')) check();
  });
  root.addEventListener('click', (e) => {
    const act = e.target.closest('[data-pos]')?.dataset.pos;
    if (act === 'again') check();
    if (act === 'close') root.hidden = true;
  });
  // keep the 3D view from orbiting / zooming while using the panel
  for (const type of ['pointerdown', 'wheel', 'keydown']) root.addEventListener(type, (e) => e.stopPropagation());

  // ===== Styles (self-contained: the two pages have different style sheets) =====

  const style = document.createElement('style');
  style.textContent = `
  .mpos{--b:#fff;--fg:#18201f;--mu:#5f6b6a;--fa:#93a09e;--ln:#e2e8e7;--sk:#f0f3f3;--br:#009B85;--am:#b7791f;--bad:#d1493f;
        position:fixed;z-index:150;width:min(480px,94vw);display:flex;flex-direction:column;
        background:var(--b);color:var(--fg);border:1px solid var(--ln);border-radius:14px;padding:14px 16px;
        box-shadow:0 18px 56px #00302a2e;font:13px/1.5 'Segoe UI',system-ui,sans-serif;box-sizing:border-box}
  .mpos.dark{--b:#161b22;--fg:#e6e9ef;--mu:#8b93a1;--fa:#6d7683;--ln:#30363d;--sk:#0d1116;--am:#e3a008;--bad:#f85149;box-shadow:0 18px 56px #0009}
  .mpos[hidden]{display:none}
  .mpos .p-top,.mpos .p-dev{display:flex;align-items:center;gap:6px}
  .mpos .p-sp{flex:1}
  .mpos h3{margin:0;font-size:15px;font-weight:600}
  .mpos button{font:inherit;font-size:12px;padding:5px 11px;border-radius:7px;border:1px solid var(--ln);background:var(--sk);color:var(--fg);cursor:pointer}
  .mpos button:disabled{opacity:.45;cursor:default}
  .mpos button.p-x{border-color:transparent;background:transparent;color:var(--mu);font-size:16px;line-height:1;padding:2px 9px}
  .mpos .p-sum{margin-top:10px;font-weight:600;color:var(--am)}
  .mpos .p-sum.ok{color:var(--br)}
  .mpos .p-bar{margin-top:6px;height:6px;border-radius:3px;background:color-mix(in srgb,var(--bad) 18%,transparent);overflow:hidden}
  .mpos .p-bar i{display:block;height:100%;background:var(--br);transition:width .2s}
  .mpos .p-parts{margin-top:5px;font-size:12px;color:var(--mu)}
  .mpos .p-note{margin:8px 0 0;font-size:11px;color:var(--fa)}
  .mpos .p-list{margin-top:8px;overflow:auto;min-height:0}
  .mpos .p-dev{gap:8px;margin-top:10px;padding-top:8px;border-top:1px solid var(--ln)}
  .mpos .p-nm{font:inherit;color:var(--br);font-weight:600;text-decoration:none}
  .mpos .p-nm:hover{text-decoration:underline}
  .mpos .p-asking{font-size:11px;color:var(--fa);animation:mpos-pulse 1.2s ease-in-out infinite}
  @keyframes mpos-pulse{50%{opacity:.3}}
  .mpos .p-n{font-size:11px;color:var(--am)}
  .mpos .p-n.all{color:var(--br)}
  .mpos .p-err{margin-top:4px;font-size:12px;color:var(--bad)}
  .mpos table{width:100%;margin-top:4px;border-collapse:collapse;font-size:12px;table-layout:fixed}
  .mpos td{padding:3px 6px 3px 0;vertical-align:top}
  .mpos td:nth-child(1){width:32%}
  .mpos td:nth-child(2){width:44px}
  .mpos td:nth-child(4){width:84px;text-align:right;padding-right:0;white-space:nowrap}
  .mpos code{font-family:Consolas,"Cascadia Mono",monospace;font-size:11px;color:var(--mu)}
  .mpos .p-ans{word-break:break-word}
  .mpos .p-ans small{color:var(--fa)}
  .mpos .p-chip{font-size:10px;padding:1px 8px;border-radius:20px;border:1px solid var(--ln);white-space:nowrap}
  .mpos .p-chip.known{color:var(--br);border-color:color-mix(in srgb,var(--br) 35%,transparent);background:color-mix(in srgb,var(--br) 8%,transparent)}
  .mpos .p-chip.needs_home{color:var(--bad);border-color:color-mix(in srgb,var(--bad) 40%,transparent);background:color-mix(in srgb,var(--bad) 8%,transparent)}
  .mpos .p-chip.no_answer{color:var(--mu);border-style:dashed}`;
  document.head.appendChild(style);
}());
