/**
 * The Show box (the Show button at the top left of the 3D view): tick what to see. One row per
 * object (each cart with a key point, then the setup's points), one column per thing to see:
 *
 *   Point      the cart's key point drawn in the 3D view with its room coordinates (x, y, z), so
 *              things can be placed by it (a setup's point: its marker); the camera lift's is one
 *              of its speakers, picked in its row
 *   From / To  distance lines from one object to every ticked one; "while adjusting" adds a
 *              short-lived line from a moving object
 *   Circle     a quick white dashed circle around a cart (own radii)
 *
 * Under the setup's points: its own circles and pinned distances, each on / off. Then numbers-only
 * labels. Only changes what this viewer sees (kept in the browser), never the setup itself. The
 * view stays visible behind the box: a tick shows at once.
 */
import { itemKey, QUICK_RADIUS } from './overlays.js';
import { esc, openBox } from './ui.js';
import { getUnits, onUnits, toCm, fromCm, length } from './units.js';

const tick = (attrs, on) => `<input type="checkbox" ${attrs}${on ? ' checked' : ''}>`;
const check = (attrs, on, text, swatch = '') => `<label class="vm-ck">${tick(attrs, on)}${
  swatch ? `<i class="sw ${swatch}"></i>` : ''}<span>${text}</span></label>`;
const SWATCH = { dut: 'dut', ghost: 'ghost' };      // a setup point's marker style -> its swatch (else 'pt')

/** Radii typed in the page's units -> cm (5 cm to 10 m, at most 6) */
export const parseRadii = (text) => text.split(/[,\s/]+/).map(parseFloat).filter(Number.isFinite).map(toCm)
  .filter((r) => r >= 5 && r <= 1000).slice(0, 6);

/** button opens the box; overlays: createOverlays' answer. */
export function createViewPanel(button, overlays) {
  const OBJECTS = overlays.objects;
  let box = null;
  let closeBox = null;

  function render() {
    if (!box) return;
    const v = overlays.getView();
    const cfg = overlays.getConfig();
    const focusKey = document.activeElement?.dataset?.qr;   // keep typing in a radius field
    const from = (ref) => `<input type="radio" name="vm-from" data-from="${esc(ref)}"${ref === v.from ? ' checked' : ''}>`;
    const to = (ref) => (ref === v.from ? '' : tick(`data-to="${esc(ref)}"`, v.to.includes(ref)));
    const shown = (hide) => tick(`data-hide="${esc(hide)}"`, !v.hidden[hide]);

    const carts = overlays.measured.map((key) => {
      const o = OBJECTS[key];
      const q = v.quick[key] || { on: false, radii: [QUICK_RADIUS] };
      const pick = o.points.length > 1 ? `<select data-pick="${key}" title="The point to place things by">${
        o.points.map((p, i) => `<option value="${i}"${i === o.pick ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select>` : '';
      return `<tr data-row="${key}"><th title="${esc(o.point)}"><i class="sw kp"></i>${esc(o.label)}${pick}</th>
        <td>${shown(itemKey.keyPoint(key))}</td><td>${from(key)}</td><td>${to(key)}</td>
        <td class="vm-q">${tick(`data-q="${key}"`, q.on)}<input class="vm-r" data-qr="${key}"
          value="${esc(q.radii.map(fromCm).join(', '))}" title="Radii, comma separated"></td></tr>`;
    }).join('');

    const points = cfg.points.map((p) => `<tr data-row="${esc(p.id)}"><th><i class="sw ${SWATCH[p.style] || 'pt'}"></i>${esc(p.label || p.id)}</th>
        <td>${shown(itemKey.point(p))}</td><td>${from(p.id)}</td><td>${to(p.id)}</td><td></td></tr>`).join('');
    const marks = [
      ...cfg.circles.map((c) => check(`data-hide="${esc(itemKey.circle(c))}"`, !v.hidden[itemKey.circle(c)],
        `${esc(overlays.refLabel(c.at))} · ${c.radii.map(length).join(' / ')}${c.label ? ` · ${esc(c.label)}` : ''}`, 'circ')),
      ...cfg.distances.map((d) => check(`data-hide="${esc(itemKey.distance(d))}"`, !v.hidden[itemKey.distance(d)],
        `${esc(overlays.refLabel(d.from))} → ${esc(overlays.refLabel(d.to))}`, 'line')),
    ].join('');
    const setup = points || marks ? `<tr class="vm-sep"><td colspan="5">This setup</td></tr>${points}${
      marks ? `<tr class="vm-marks"><td colspan="5">${marks}</td></tr>` : ''}` : '';

    box.innerHTML = `
      <div class="vm-head"><h3>Show</h3><button class="ghost x" data-act="close" title="Close (Esc)">×</button></div>
      <table class="vm-t">
        <thead>
          <tr><th rowspan="2"></th><th rowspan="2">Point</th><th colspan="2">Distance</th><th rowspan="2">Circle (${getUnits()})</th></tr>
          <tr><th>From</th><th>To</th></tr>
        </thead>
        <tbody>${carts}${setup}</tbody>
      </table>
      <div class="vm-sub">Point (x, y, z): x from the left wall · y from the Dixie wall · z from the floor</div>
      <div class="vm-opts">
        ${check('data-v="whileAdjusting"', v.whileAdjusting, `While adjusting an object${v.to.length ? '' : ` (to ${esc(overlays.refLabel(v.from))})`}`, 'measure')}
        ${check('data-v="short"', v.short, 'Short labels (numbers only)')}
      </div>`;

    if (focusKey) {
      const el = box.querySelector(`[data-qr="${focusKey}"]`);
      if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
    }
  }

  function onChange(e) {
    const el = e.target;
    const v = overlays.getView();
    if (el.dataset.pick) {
      overlays.pick(el.dataset.pick, Number(el.value));
    } else if (el.dataset.from) {
      overlays.setView({ from: el.dataset.from, to: v.to.filter((r) => r !== el.dataset.from) });
    } else if (el.dataset.v) {
      overlays.setView({ [el.dataset.v]: el.checked });
    } else if (el.dataset.to) {
      const to = el.checked ? [...v.to, el.dataset.to] : v.to.filter((r) => r !== el.dataset.to);
      overlays.setView({ to });
    } else if (el.dataset.hide) {
      overlays.setView({ hidden: { ...v.hidden, [el.dataset.hide]: !el.checked } });
    } else if (el.dataset.q || el.dataset.qr) {
      const key = el.dataset.q || el.dataset.qr;
      const radii = parseRadii(box.querySelector(`[data-qr="${key}"]`).value);
      const prev = v.quick[key] || { on: false, radii: [QUICK_RADIUS] };
      const on = el.dataset.q ? el.checked : (prev.on || radii.length > 0);
      overlays.setView({ quick: { ...v.quick, [key]: { on: on && radii.length > 0, radii: radii.length ? radii : prev.radii } } });
    }
  }

  button.addEventListener('click', () => {
    if (box) return;
    ({ box, close: closeBox } = openBox('', 'vm', { outside: true, light: true, onClose: () => { box = null; } }));
    box.addEventListener('change', onChange);
    box.addEventListener('click', (e) => { if (e.target.closest('[data-act="close"]')) closeBox(); });
    render();
  });

  overlays.onChange(render);
  onUnits(render);
  return { render };
}
