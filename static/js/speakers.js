'use strict';

// Camera lift cart: the 8-speaker array. One button per speaker brings its centre to the middle of
// the room at the height typed in: its column to the middle (SXML / SXMR), then the elevator (ESP).
// The plans come from GET /api/pi/<id>/speakers (logic and numbering: mcc/speakers.py; the
// elevator's numbers: rig_survey.json, the same as the 3D room).

const SPEAKER_CART = 'camera-lift';
const hasSpeakers = (id) => !!state.devices[id] && state.devices[id].cart === SPEAKER_CART;

/** Fetch the plans for the height in the input (or the saved target). Resolves to the body or null. */
async function loadSpeakers(id) {
  const input = $('#spk-h');
  const typed = input && $('#speakers').dataset.id === id ? input.value.trim() : '';
  const query = typed ? `?height_cm=${encodeURIComponent(typed)}` : '';
  const res = await api('GET', `/api/pi/${encodeURIComponent(id)}/speakers${query}`);
  if (!res.ok) {
    state.speakers[id] = { error: res.error };
  } else {
    state.speakers[id] = res.data;
  }
  if (id === state.selected) renderSpeakers();
  return res.ok ? res.data : null;
}

/** The panel above Controls; only for the camera lift cart. The height input is kept while typing. */
function renderSpeakers() {
  const el = $('#speakers');
  if (!el) return;
  const id = state.selected;
  if (!hasSpeakers(id)) { el.hidden = true; el.innerHTML = ''; el.dataset.id = ''; return; }
  el.hidden = false;
  if (el.dataset.id !== id) {                 // new device: build the shell once
    el.dataset.id = id;
    el.innerHTML = `
      <div class="sh">
        <span class="pk">Speakers</span>
        <span class="pv">to the middle at</span>
        <input type="number" id="spk-h" step="1" min="0" max="400" placeholder="cm" data-enter="spk-plan">
        <span class="pv">cm</span>
        <button class="sm" id="spk-plan" data-action="speaker-plan">Update</button>
        <span class="sp"></span>
        <button class="sm" data-action="open-speakers">Settings</button>
      </div>
      <div class="sbody" id="spk-body"><div class="empty">Loading…</div></div>`;
    loadSpeakers(id);
    return;
  }
  const data = state.speakers[id];
  if (!data) return;
  const input = $('#spk-h');
  if (input && !input.value && data.height_cm != null) input.value = data.height_cm;
  const html = data.error ? `<div class="empty">${esc(data.error)}</div>` : speakerGridHtml(data);
  const body = $('#spk-body');
  if (body.dataset.html !== html) { body.innerHTML = html; body.dataset.html = html; renderLock(); }
}

function speakerGridHtml(data) {
  const byNumber = Object.fromEntries(data.plans.map((p) => [p.speaker, p]));
  const cells = data.layout.flat().map((n) => {
    const p = byNumber[n];
    const what = p.commands.map((c) => c.replace(',', ' ')).join(' · ');
    const title = p.problem || `${p.name}: row ${p.row}, ${p.column} column. Sends ${p.commands.join(', ')}`;
    return `
      <button class="cmd spk" data-action="speaker" data-n="${n}" title="${esc(title)}"${p.problem ? ' disabled data-out="1"' : ''}>
        <b>${n}</b><small>${esc(p.problem ? `${p.reach_cm[0]} … ${p.reach_cm[1]} cm` : what)}</small>
      </button>`;
  }).join('');
  const common = data.common_reach_cm
    ? `All 8 reach ${data.common_reach_cm[0]} … ${data.common_reach_cm[1]} cm`
    : 'No height all 8 speakers reach';
  const lift = data.lift;
  return `
    <div class="sgrid">${cells}</div>
    <div class="snote">
      <div>Seen from the front: 1 = top left … 8 = bottom right. Heights are of the speaker's centre.</div>
      <div>${esc(common)} (ESP ${lift.esp[0]} … ${lift.esp[1]} puts the bottom of speakers 7 and 8
        ${lift.reference_cm[0]} … ${lift.reference_cm[1]} cm above the floor).</div>
      <div class="faint">Rows' centres above the bottom of speakers 7 and 8: ${lift.rows_above_cm.join(' / ')} cm
        (rig_survey.json${lift.estimated ? ', estimated from the 3D model' : ''})</div>
    </div>`;
}

/** Timeout for one of the plan's commands, from the Pi's catalog. */
function speakerTimeout(catalog, cmd) {
  const prefix = cmd.split(',')[0];
  const move = catalog.groups.map((g) => g.move).find((m) => m && m.prefix === prefix);
  return move ? move.timeout : timeoutFor(catalog, cmd);
}

/** Bring speaker n to the middle: the plan's commands one after another, stop at the first failure. */
async function moveSpeaker(id, n) {
  if (busyCmd(id)) { toast(`${label(id)} is busy running ${busyCmd(id)}`, 'error'); return; }
  const catalog = await loadCatalog(id);
  if (!catalog) { toast('Controls not loaded yet: this Pi must be reachable', 'error'); return; }
  const data = await loadSpeakers(id);              // fresh plan for the height in the box
  if (!data) return;
  const plan = data.plans.find((p) => p.speaker === n);
  if (plan.problem) { toast(plan.problem, 'error'); return; }
  const intro = `Speaker ${n} to the middle at ${data.height_cm} cm.`;
  if (!(await confirmMoves(`Move ${label(id)}?`, [{ id, cmds: plan.commands }], intro))) return;
  for (const cmd of plan.commands) {
    if (!(await runCommand(id, cmd, speakerTimeout(catalog, cmd)))) {
      toast(`Speaker ${n}: stopped at ${cmd} — see the command log`, 'error');
      return;
    }
  }
  toast(`Speaker ${n} is in the middle at ${data.height_cm} cm`);
}

// ===== Settings =====

function openSpeakers() {
  const id = state.selected;
  const data = state.speakers[id];
  if (!data || data.error) { toast('Speaker settings not loaded yet', 'error'); return; }
  const s = data.settings;
  const option = (value, current) => `<option value="${value}"${value === current ? ' selected' : ''}>${
    value || 'Do not move sideways'}</option>`;
  const columnSelect = (i) => `<select id="spk-col-${i}">${['SXML', 'SXMR', ''].map((v) => option(v, s.column_commands[i])).join('')}</select>`;
  $('#spk-title').textContent = `${label(id)} · Speaker settings`;
  $('#spk-err').textContent = '';
  $('#spk-rows').innerHTML = `
    <label for="spk-target">Default height <span class="faint">cm above the floor of the speaker's centre ("the middle")</span></label>
    <input type="number" step="any" id="spk-target" value="${s.target_cm}">
    <label for="spk-col-0">Left column (1 3 5 7) to the middle</label>${columnSelect(0)}
    <label for="spk-col-1">Right column (2 4 6 8) to the middle</label>${columnSelect(1)}`;
  $('#spk-ov').classList.add('on');
}

function closeSpeakers() { $('#spk-ov').classList.remove('on'); }

async function saveSpeakers(e, reset = false) {
  if (e) e.preventDefault();
  const id = state.selected;
  let body = {};
  if (!reset) {
    const target = $('#spk-target').value.trim();
    if (target === '' || !Number.isFinite(Number(target))) { $('#spk-err').textContent = 'The height needs a number'; return; }
    body = {
      target_cm: Number(target),
      column_commands: [$('#spk-col-0').value, $('#spk-col-1').value],
    };
  }
  const res = await api('PATCH', `/api/pi/${encodeURIComponent(id)}`, { speakers: body });
  if (!res.ok) { $('#spk-err').textContent = res.error; return; }
  if (state.devices[id]) state.devices[id].speakers = res.data.pi.speakers;
  closeSpeakers();
  const input = $('#spk-h');
  if (input) input.value = '';                    // show the (new) default height
  await loadSpeakers(id);
  toast(reset ? 'Speaker settings back to the defaults' : 'Speaker settings saved');
}
