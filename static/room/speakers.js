/**
 * The speaker buttons of the camera lift cart (the cart whose model is "speakers"): one button per
 * speaker brings its centre to the height typed in (above the floor), its column to the middle.
 * The plans come from the control center (GET /api/pi/<device>/speakers, mcc/speakers.py: the
 * elevator numbers and the speaker rows from rig_survey.json, the column commands from the
 * device's speaker settings), the same as the Devices page's buttons.
 *
 * Here a plan becomes axis targets: the cart's Height (its reference point, the bottom of speakers
 * 7 and 8) and the option of the cart's choice that sends the column command (SXML / SXMR).
 *   Setup mode  the 3D view goes there.
 *   Live mode   the rig goes there, after the confirmation that lists every axis (as a setup).
 * The height typed in is not saved: the default is the device's (Settings on the Devices page).
 *
 * How the rows are stacked (a speaker's height and how far apart two rows are, bottom to bottom:
 * rig_survey.json offsets, speakerStack in roomcoords.js) is set in the cart's Settings (cartsettings.js), which
 * shows it with stackView(): a drawing of the array and what Height is (floor to the bottom of
 * speakers 7 and 8, the lift's measured ends).
 */
import { esc, jsonFetch, isOk, errorText } from './ui.js';
import { getUnits, length, lengthRange, toCm, fromCm } from './units.js';
import { speakerStack, SPEAKER_PITCHES } from './roomcoords.js';

const ROW_NAMES = ['1-2', '3-4', '5-6', '7-8'];
/** The offsets that stack the rows: name -> lowest value (cm). A pitch is also at least the speaker
 *  height (stackOverlaps). */
export const STACK_FIELDS = { speaker_height: 0.1, ...Object.fromEntries(SPEAKER_PITCHES.map((k) => [k, 0.1])) };

/** The pitches (offset names) that are less than the speaker height in `values`: the rows would
 *  overlap (the control center refuses them, mcc/speakers.py stack_of). */
export function stackOverlaps(cart, values) {
  const st = speakerStack(cart, values);
  return SPEAKER_PITCHES.filter((k, i) => st.pitches[i] < st.height);
}

/**
 * cart: the survey's cart; go(values, label): move to {axis id: target};
 * settings(height cm typed in): open the cart's Settings at the speaker rows.
 * Returns {el, render}: render() redraws it (after the units change).
 */
export function createSpeakers({ cart, go, settings }) {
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
      + `Height (the bottom of speakers 7 and 8) goes to ${length(p.reference_cm)}${found ? `, ${found.choice.label}: ${found.option}` : ''}`;
    const small = p.problem ? `<small>${esc(lengthRange(...p.reach_cm))}</small>` : t.problem ? '<small>No column option</small>' : '';
    return `<button data-n="${p.speaker}" title="${esc(title)}"${t.problem ? ' disabled' : ''}><b>${p.speaker}</b>${small}</button>`;
  }

  function layoutLine() {
    const st = speakerStack(cart);
    return `Speaker height ${length(st.height)} · bottom to bottom ${st.pitches.map(length).join(' / ')}${
      st.estimated ? ' · <span class="est">estimated</span>' : ''}`;
  }

  function render() {
    const unit = getUnits();
    const shown = typed === null ? '' : fromCm(typed);
    const head = `
      <div class="spkt"><span>Speaker centre above the floor</span>
        <button class="spkset" title="The cart's Settings: how the speakers are stacked, and what Height is">⚙ Settings</button></div>
      <div class="spkh">
        <input type="number" step="${unit === 'm' ? 0.01 : 1}" value="${shown}" aria-label="Speaker centre height above the floor">
        <span>${unit}</span>
        <button class="spkgo">Update</button>
      </div>`;
    if (!data || error) {
      el.innerHTML = head + `<div class="note">${esc(error || 'Loading…')}</div>`;
    } else {
      const byNumber = Object.fromEntries(data.plans.map((p) => [p.speaker, p]));
      el.innerHTML = head + `
        <div class="spkgrid">${data.layout.flat().map((n) => button(byNumber[n])).join('')}</div>
        <div class="note">Press a speaker: the lift moves until that speaker's centre is ${esc(length(data.height_cm))}
          above the floor, and its column slides to the middle. Seen from the front: 1 = top left … 8 = bottom right.</div>
        <div class="note">${data.common_reach_cm ? `All 8 reach ${lengthRange(...data.common_reach_cm)}` : 'No height all 8 speakers reach'}</div>
        <div class="note">${layoutLine()}</div>`;
      el.querySelectorAll('.spkgrid button').forEach((b) => {
        b.onclick = () => {
          const t = targets(byNumber[b.dataset.n]);
          if (t.values) go(t.values, `Speaker ${b.dataset.n} centre to ${length(data.height_cm)} above the floor`);
        };
      });
    }
    const input = el.querySelector('.spkh input');
    const update = () => {
      const v = parseFloat(input.value);
      typed = Number.isFinite(v) ? toCm(v) : null;
      load();
    };
    el.querySelector('.spkgo').onclick = update;
    el.querySelector('.spkset').onclick = () => settings(data?.height_cm);
    input.onkeydown = (e) => { if (e.key === 'Enter') update(); };
  }

  render();
  load();
  return { el, render };
}

/** The lift as measured: Height at its ends (cm) and what the lift's display shows there. */
function liftOf(cart) {
  const a = Object.values(cart.axes).find((x) => x.room_axis === 'z');
  return { low: a.at_min, high: a.at_max ?? a.at_min, fwLow: a.fw_min, fwHigh: a.fw_max ?? a.fw_min, step: a.cm_per_unit };
}

/**
 * The speaker rows as `values` ({offset name: cm}, typed or saved) stack them: {svg (inner of a
 * 0 0 400 340 drawing), calc (each row's centre), note (what Height is and a worked example for
 * `target` cm)}.
 */
export function stackView(cart, values, target = 130) {
  const st = speakerStack(cart, values);
  const L = liftOf(cart);
  return {
    svg: drawing(st, L),
    calc: `Rows' centres above the bottom of speakers 7 and 8:<br>${
      st.rows.map((c, i) => `${ROW_NAMES[i]}: <b>${esc(length(c))}</b>`).join(' · ')}<br>Array ${esc(length(st.top))} tall`,
    note: `<b>Height</b> is the lift: from the floor to the bottom of speakers 7 and 8. It goes from
      <b>${esc(length(L.low))}</b> (the lift's display shows ${esc(L.fwLow)}) to <b>${esc(length(L.high))}</b>
      (display ${esc(L.fwHigh)}) and moves the whole array.<br>
      <b>A speaker button</b> brings that speaker's centre to the height typed in: Height = that height − its row's
      centre above the bottom of speakers 7 and 8. Speaker 1 to ${esc(length(target))}: Height ${esc(length(target))}
      − ${esc(length(st.rows[0]))} = <b>${esc(length(Math.round((target - st.rows[0]) * 100) / 100))}</b>
      (the lift moves in steps of about ${esc(length(L.step))}).`,
  };
}

/**
 * The array seen from the front, to scale: the floor, Height (floor to the bottom of speakers 7 and
 * 8, drawn at its lowest), the rows with their numbers, a speaker's height and how far apart the
 * rows are (bottom to bottom), and how far row 1's centre is above the bottom of speakers 7 and 8.
 * st: speakerStack.
 */
function drawing(st, lift) {
  const W = 400, floor = 322, roof = 14;
  const k = (floor - roof) / (lift.low + st.top);         // px per cm
  const Y = (cm) => floor - cm * k;                        // cm above the floor -> svg y
  const ref = lift.low;                                    // the bottom of speakers 7 and 8
  const cols = [{ x: 124, w: 60 }, { x: 196, w: 60 }];
  const right = 268, left = 104;                           // where the dimension lines run
  const out = [`<defs><marker id="spkar" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="7" markerHeight="7"
    orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z"/></marker></defs>`];

  const dim = (x, from, to, lines, side) => {
    if (Math.abs(Y(from) - Y(to)) < 1) return '';
    const mid = (Y(from) + Y(to)) / 2;
    const tx = side === 'left' ? x - 7 : x + 7;
    const anchor = side === 'left' ? 'end' : 'start';
    const text = lines.map((t, i) => `<tspan x="${tx}" dy="${i ? 12 : -(lines.length - 1) * 6}">${t}</tspan>`).join('');
    return `<line class="dim" x1="${x}" y1="${Y(from)}" x2="${x}" y2="${Y(to)}" marker-start="url(#spkar)" marker-end="url(#spkar)"/>
      <line class="tick" x1="${x - 4}" y1="${Y(from)}" x2="${x + 4}" y2="${Y(from)}"/>
      <line class="tick" x1="${x - 4}" y1="${Y(to)}" x2="${x + 4}" y2="${Y(to)}"/>
      <text x="${tx}" y="${mid}" text-anchor="${anchor}" dominant-baseline="central">${text}</text>`;
  };
  const guide = (cm, x1, x2) => `<line class="guide" x1="${x1}" y1="${Y(cm)}" x2="${x2}" y2="${Y(cm)}"/>`;
  const v = (cm) => `<tspan class="v">${esc(length(cm))}</tspan>`;

  // floor, cart base and column
  out.push(`<line class="fl" x1="0" y1="${floor}" x2="${W}" y2="${floor}"/>`,
    `<text x="4" y="${floor + 13}">Floor</text>`,
    `<rect class="cart" x="150" y="${floor - 8}" width="80" height="8"/>`,
    `<rect class="cart" x="186" y="${Y(ref + st.top / 2)}" width="8" height="${Math.max(0, floor - 8 - Y(ref + st.top / 2))}"/>`);

  // the speakers, numbered as the buttons
  st.rows.forEach((c, r) => {
    const top = Y(ref + c + st.height / 2);
    const h = st.height * k;
    cols.forEach((b, col) => {
      out.push(`<rect class="drv" x="${b.x}" y="${top}" width="${b.w}" height="${h}" rx="3"/>`,
        `<text class="num" x="${b.x + b.w / 2}" y="${top + h / 2}" text-anchor="middle" dominant-baseline="central">${r * 2 + col + 1}</text>`);
    });
  });

  // left: Height, then row 1's centre above the bottom of 7 and 8
  out.push(guide(ref, left - 4, cols[0].x), guide(ref + st.rows[0], left - 4, cols[0].x),
    dim(left, 0, ref, ['Height', `${esc(length(lift.low))} – ${esc(length(lift.high))}`, `display ${esc(lift.fwLow)} – ${esc(lift.fwHigh)}`], 'left'),
    dim(left, ref, ref + st.rows[0], ['Row 1-2 centre', `${v(st.rows[0])} above`, 'the bottom of 7-8'], 'left'));

  // right: a speaker's height, then each row's bottom to the next row's bottom
  const edge = cols[1].x + cols[1].w;
  const bottom = (i) => ref + st.rows[i] - st.height / 2;    // the bottom of row i (0 = 1-2)
  out.push(guide(bottom(0) + st.height, edge, right + 4), guide(bottom(0), edge, right + 4),
    dim(right, bottom(0), bottom(0) + st.height, [`Speaker height ${v(st.height)}`], 'right'));
  st.pitches.forEach((p, i) => {
    out.push(guide(bottom(i + 1), edge, right + 4),
      dim(right, bottom(i + 1), bottom(i), [`${ROW_NAMES[i]} → ${ROW_NAMES[i + 1]} ${v(p)}`], 'right'));
  });
  return out.join('');
}
