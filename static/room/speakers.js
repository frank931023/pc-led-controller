/**
 * The speaker buttons of the camera lift cart (the cart whose model is "speakers"), as on the
 * Devices page: one button per speaker brings its centre to the middle of the room at the height
 * typed in. The plans are the Devices page's (GET /api/pi/<device>/speakers, mcc/speakers.py: the
 * elevator numbers from rig_survey.json, the column commands from the device's speaker settings).
 *
 * Here a plan becomes axis targets: the cart's height (its reference point, the bottom of speakers
 * 7 and 8) and the option of the cart's choice that sends the column command (SXML / SXMR).
 *   Setup mode  the 3D view goes there.
 *   Live mode   the rig goes there, after the confirmation that lists every axis (as a setup).
 * The height typed in is not saved: the default is the device's (Settings on the Devices page).
 */
import { esc, jsonFetch, isOk, errorText } from './ui.js';
import { getUnits, length, lengthRange, toCm, fromCm } from './units.js';

/**
 * cart: the survey's cart; go(values, label): move to {axis id: target}.
 * Returns {el, render}: render() redraws it (after the units change).
 */
export function createSpeakers({ cart, go }) {
  const el = document.createElement('div');
  el.className = 'spk';
  const heightAxis = Object.values(cart.axes).find((a) => a.room_axis === 'z');
  let data = null;               // the last answer
  let error = '';
  let typed = null;              // cm, null = the device's default

  /** The cart's choice option that sends this column command: {choice, option}, or null. */
  function optionFor(command) {
    for (const choice of Object.values(cart.choices || {})) {
      const option = Object.keys(choice.options).find((o) => choice.options[o] === command);
      if (option) return { choice, option };
    }
    return null;
  }

  /** The axis targets of one plan, or a reason it cannot be used. */
  function targets(p) {
    if (p.problem) return { problem: p.problem };
    const values = { [heightAxis.id]: p.reference_cm };
    if (p.column_command) {
      const found = optionFor(p.column_command);
      if (!found) return { problem: `${p.column_command} is not an option of any of this cart's choices (rig_survey.json)` };
      values[found.choice.id] = found.option;
    }
    return { values };
  }

  async function load() {
    const query = typed === null ? '' : `?height_cm=${encodeURIComponent(typed)}`;
    try {
      const r = await jsonFetch(`/api/pi/${encodeURIComponent(cart.device)}/speakers${query}`);
      if (isOk(r)) { data = r; error = ''; typed = r.height_cm; } else { error = errorText(r, 'Could not read the speaker plans'); }
    } catch (e) {
      error = String(e.message || e);
    }
    render();
  }

  function button(p) {
    const t = targets(p);
    const found = p.column_command ? optionFor(p.column_command) : null;
    const title = t.problem || `Speaker ${p.speaker}: row ${p.row}, ${p.column} column. `
      + `Height ${length(p.reference_cm)}${found ? `, ${found.choice.label}: ${found.option}` : ''}`;
    return `<button data-n="${p.speaker}" title="${esc(title)}"${t.problem ? ' disabled' : ''}>
      <b>${p.speaker}</b><small>${esc(p.problem ? lengthRange(...p.reach_cm)
        : t.problem ? 'No column option' : `Height ${length(p.reference_cm)}`)}</small></button>`;
  }

  function render() {
    const unit = getUnits();
    const shown = typed === null ? '' : fromCm(typed);
    const head = `
      <div class="spkh">
        <span>To the middle at</span>
        <input type="number" step="${unit === 'm' ? 0.01 : 1}" value="${shown}" aria-label="Speaker centre height above the floor">
        <span>${unit}</span>
        <button class="spkgo">Update</button>
      </div>`;
    if (!data || error) {
      el.innerHTML = head + `<div class="note">${esc(error || 'Loading…')}</div>`;
    } else {
      const byNumber = Object.fromEntries(data.plans.map((p) => [p.speaker, p]));
      const { lift } = data;
      el.innerHTML = head + `
        <div class="spkgrid">${data.layout.flat().map((n) => button(byNumber[n])).join('')}</div>
        <div class="note">Seen from the front: 1 = top left … 8 = bottom right. The height is of the
          speaker's centre above the floor; a button sets Height (the bottom of speakers 7 and 8) and
          puts the speaker's column in the middle.</div>
        <div class="note">${data.common_reach_cm ? `All 8 reach ${lengthRange(...data.common_reach_cm)}` : 'No height all 8 speakers reach'}</div>
        <div class="note">Rows' centres above the bottom of speakers 7 and 8: ${lift.rows_above_cm.map(length).join(' / ')}${
          lift.estimated ? ' · <span class="est">estimated</span>' : ''}</div>`;
      el.querySelectorAll('.spkgrid button').forEach((b) => {
        b.onclick = () => {
          const t = targets(byNumber[b.dataset.n]);
          if (t.values) go(t.values, `Speaker ${b.dataset.n} to the middle at ${length(data.height_cm)}`);
        };
      });
    }
    const input = el.querySelector('input');
    const update = () => {
      const v = parseFloat(input.value);
      typed = Number.isFinite(v) ? toCm(v) : null;
      load();
    };
    el.querySelector('.spkgo').onclick = update;
    input.onkeydown = (e) => { if (e.key === 'Enter') update(); };
  }

  render();
  load();
  return { el, render };
}
