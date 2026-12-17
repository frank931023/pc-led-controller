'use strict';

// Preview of the Devices page (/preview): pretend devices, one per cart, plus a "Test cart" that
// has every button of every cart. Every API call is answered here, in the browser: nothing reaches
// the control center's API and no command reaches a Pi. Loaded right after core.js: it replaces api().
//
// The command catalogs are static/catalogs.json, a copy of the Pi project's commands.py
// (tests/test_homing.py checks the copy when the Pi project is next to this one). The speaker
// elevator's numbers (rig_survey.json) come with the page (body data-speaker-lift); the plans
// are worked out as mcc/speakers.py does (tests/test_homing.py compares them).

const PREVIEW_DEVICES = [
  // id, label, cart, address
  ['test-cart', 'Test cart (every button)', 'camera-lift', '192.168.1.250'],
  ['pi-01', 'Camera lift cart', 'camera-lift', '192.168.1.58'],
  ['pi-02', 'Front ceiling cart', 'ceiling', '192.168.1.33'],
  ['pi-04', 'Dixie cart', 'dixie', '192.168.1.212'],
  ['pi-05', 'HAT cart', 'hat', '192.168.1.185'],
  ['pi-06', 'Front table cart', 'table', '192.168.1.102'],
];

const PREVIEW_SPEAKERS = { target_cm: 130, column_commands: ['SXML', 'SXMR'] };
// The same rules as mcc/room/axes.py home_needed (absolute moves and fixed positions)
const PREVIEW_CHANNELS = {
  SX: ['X rail', 'SXH'], SY: ['Y rail', 'SYH'], SZ: ['Z rail', 'SZH'], R: ['Rotation', 'RH'], T: ['Table height', 'TH'],
};
const PREVIEW_FIXED = { SXML: 'SX', SXMR: 'SX', RT: 'R', RB: 'R' };
// The position queries (mcc/room/axes.py CHANNELS[...].query): channel, unit, whether the number is
// the position (TP's is not). Homed: a number (Dixie's rotation: "Rotation: B"); else what the
// firmware says. The elevator needs no Home; the camera slider answers 0 or its far end always.
const PREVIEW_QUERIES = { SXP: ['SX', 'mm', true], SYP: ['SY', 'mm', true], SZP: ['SZ', 'mm', true], RP: ['R', '°', true],
                          EGP: ['E', 'cm', true], TP: ['T', 'mm', false] };

const preview = { catalogs: null, devices: null, homed: {}, logs: {} };

function previewHomeNeeded(cmd) {
  const m = /^(S[XYZ])MA,-?\d+$/.exec(cmd);
  if (m) return m[1];
  if (/^RM,-?\d+$/.test(cmd)) return 'R';
  if (/^TO,-?\d+$/.test(cmd)) return 'T';
  return PREVIEW_FIXED[cmd] || null;
}

/** Every group of every cart once (the Test cart); a title used by two carts gets the cart's name. */
function previewAllGroups(catalogs) {
  const seen = new Set();
  const groups = [];
  for (const cat of Object.values(catalogs)) {
    for (const g of cat.groups) {
      const key = JSON.stringify(g);
      if (seen.has(key)) continue;
      seen.add(key);
      groups.push({ ...g, _cart: cat.cart_label });
    }
  }
  const count = {};
  for (const g of groups) count[g.title] = (count[g.title] || 0) + 1;
  return groups.map(({ _cart, ...g }) => (count[g.title] > 1 ? { ...g, title: `${g.title} (${_cart})` } : g));
}

async function previewSetup() {
  if (preview.devices) return;
  const resp = await fetch(document.body.dataset.catalogs);
  const catalogs = await resp.json();
  preview.catalogs = {};
  preview.devices = {};
  for (const [id, name, cart, host] of PREVIEW_DEVICES) {
    preview.catalogs[id] = id === 'test-cart'
      ? { ...catalogs['camera-lift'], cart_label: 'Test cart', groups: previewAllGroups(catalogs),
          home_sequence: ['SXH', 'SYH', 'SZH', 'RH', 'TH'] }
      : catalogs[cart];
    preview.devices[id] = {
      host, port: 5000, name, alternative_name: '', cart, status: 'online', running: null,
      app_version: 'preview', park: {}, speakers: {}, beszel_system_id: `preview-${id}`,
      health: { status: 'up', cpu: 3, mem: 12, disk: 40, temp: 45, load: 0.26, uptime: 3 * 3600 + 59 * 60 },
    };
    preview.homed[id] = new Set();
    preview.logs[id] = [];
  }
}

/** What mcc/positions.py answers, from the pretend homed axes (nothing is sent). */
function previewPositions(id) {
  const cart = preview.devices[id].cart;
  const axes = [];
  for (const g of preview.catalogs[id].groups) {
    for (const a of g.actions || []) {
      if (!a.query || !(a.cmd in PREVIEW_QUERIES)) continue;
      const [ch, unit, reads] = PREVIEW_QUERIES[a.cmd];
      const homed = ch === 'E' || (cart === 'camera-lift' && ch === 'SX') || preview.homed[id].has(ch);
      const dixie = cart === 'dixie' && ch === 'R';
      const answer = homed ? (dixie ? 'Rotation: B' : (ch === 'E' ? '120' : '0'))
        : (dixie ? 'Rotation: U' : `${ch[0] === 'S' ? `Slider_${ch[1]}` : PREVIEW_CHANNELS[ch][0].split(' ')[0]} needs homing`);
      axes.push({ axis: g.title, command: a.cmd, channel: ch, unit, absolute: ch === 'E', reads,
                  state: homed ? 'known' : 'needs_home', answer, value: homed ? (dixie ? 'RB' : Number(answer)) : null });
    }
  }
  return { pi_id: id, cart, axes };
}

/** Python's round(): halves go to the even neighbour (mcc/speakers.py rounds with it). */
const previewRound = (x) => { const r = Math.round(x); return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r; };

function previewSpeakers(id, query) {
  const lift = JSON.parse(document.body.dataset.speakerLift || 'null');
  if (!lift) return { error: 'The speaker elevator is not known: rig_survey.json could not be read' };
  const cfg = { ...PREVIEW_SPEAKERS, ...(preview.devices[id].speakers || {}) };
  const raw = query.get('height_cm');
  const height = raw === null || raw === '' ? cfg.target_cm : Number(raw);
  if (!Number.isFinite(height) || height < 0 || height > 400) return { error: 'height_cm: must be a number 0 – 400' };
  const toCm = (esp) => lift.offset + lift.slope * esp;
  const plans = [];
  for (let n = 1; n <= 8; n++) {
    const row = Math.floor((n - 1) / 2), col = (n - 1) % 2;
    const above = lift.rows_above_cm[row];
    const esp = previewRound((height - above - lift.offset) / lift.slope);
    const reach = lift.esp.map((e) => Math.round((toCm(e) + above) * 10) / 10);
    plans.push({
      speaker: n, name: `Speaker ${n}`, row: row + 1, column: col ? 'right' : 'left', esp,
      reference_cm: Math.round(toCm(esp) * 100) / 100, column_command: cfg.column_commands[col], reach_cm: reach,
      commands: [cfg.column_commands[col], `ESP,${esp}`].filter(Boolean),
      problem: esp >= lift.esp[0] && esp <= lift.esp[1] ? null
        : `Speaker ${n} reaches ${reach[0]} … ${reach[1]} cm, not ${height} cm`,
    });
  }
  const low = Math.max(...plans.map((p) => p.reach_cm[0]));
  const high = Math.min(...plans.map((p) => p.reach_cm[1]));
  return {
    pi_id: id, height_cm: height, settings: cfg, saved: preview.devices[id].speakers, plans,
    common_reach_cm: low <= high ? [low, high] : null, lift,
    layout: [[1, 2], [3, 4], [5, 6], [7, 8]],
  };
}

const previewWait = (ms) => new Promise((r) => setTimeout(r, ms));

// eslint-disable-next-line no-global-assign
api = async function previewApi(method, path, body) {
  await previewSetup();
  await previewWait(80);
  const url = new URL(path, location.origin);
  const parts = url.pathname.split('/').filter(Boolean);       // ['api', 'pi', '<id>', '<what>']
  const reply = (data) => ({ ok: true, status: 200, data: { status: 'success', ...data }, error: null });
  const refuse = (error, status = 400) => ({ ok: false, status, data: { status: 'error', error }, error });

  if (method === 'GET' && url.pathname === '/api/pis') {
    return reply({ pis: preview.devices, beszel: { enabled: true, connected: true, error: null, unlinked: [] }, alerts: [] });
  }
  if (parts[0] !== 'api' || parts[1] !== 'pi' || !parts[2]) return refuse('Not available in the preview');
  const id = decodeURIComponent(parts[2]);
  const device = preview.devices[id];
  if (!device) return refuse('Pi not found', 404);
  const what = parts[3] || '';

  if (method === 'GET' && what === 'commands') return reply({ pi_id: id, ...preview.catalogs[id] });
  if (method === 'GET' && what === 'speakers') {
    const data = previewSpeakers(id, url.searchParams);
    return data.error ? refuse(data.error) : reply(data);
  }
  if (method === 'GET' && what === 'home-check') {
    const unhomed = url.searchParams.getAll('command')
      .map((command) => ({ command, channel: previewHomeNeeded(command) }))
      .filter((c) => c.channel && !preview.homed[id].has(c.channel))
      .map((c) => ({ ...c, axis: PREVIEW_CHANNELS[c.channel][0], home_command: PREVIEW_CHANNELS[c.channel][1] }));
    return reply({ pi_id: id, unhomed });
  }
  if (method === 'GET' && what === 'log') return reply({ pi_id: id, log: preview.logs[id], running: null, now: Date.now() / 1000 });
  if (method === 'POST' && what === 'test') {
    preview.logs[id].unshift({ id: preview.logs[id].length + 1, command: '?', at: Date.now() / 1000,
      lines: ['Preview: ? was not sent to any Pi', 'OK'], result: 'OK', error: null, seconds: 0, running: false });
    return reply({ pi_id: id, pi_status: 'online', message: 'Connection successful (preview)' });
  }
  if (method === 'POST' && what === 'positions') {
    await previewWait(400);
    return reply(previewPositions(id));
  }
  if (method === 'POST' && what === 'command') {
    const cmd = String(body.command || '');
    const entry = { id: preview.logs[id].length + 1, command: cmd, at: Date.now() / 1000, lines: [],
      result: null, error: null, seconds: 0, running: true };
    preview.logs[id].unshift(entry);
    await previewWait(/H$|C$|MA,|MR,|^ESP,|^RM,|^TO,|^SXM[LR]$|^R[TB]$|^TF$/.test(cmd) ? 1200 : 300);
    const home = /^(S[XYZ]|R|T)[HC]$/.exec(cmd);
    if (home) preview.homed[id].add(home[1]);
    Object.assign(entry, { lines: [`Preview: ${cmd} was not sent to any Pi`, 'OK'], result: 'OK',
      running: false, seconds: Date.now() / 1000 - entry.at });
    return reply({ pi_id: id, command: cmd, pi_response: { arduino_result: 'OK', arduino_response: entry.lines } });
  }
  if (method === 'PATCH' && !what) {
    for (const key of ['alternative_name', 'park', 'speakers']) if (key in body) device[key] = body[key];
    return reply({ pi: device });
  }
  return refuse('Not available in the preview (nothing is saved or removed here)');
};
