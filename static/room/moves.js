/**
 * Moves (the Setups tab, next to Load): what Apply sends for a setup, in its order (axis-table
 * order, one axis at a time), per cart: the axis value (the cart's reference point, as the setup
 * keeps it), the firmware position and the exact command. Nothing moves: it is the list to check a
 * setup against, or to move the rig by hand from the Devices page in the same order.
 *
 * The same steps and commands as Apply (live.js setupSteps / moveCommand: an option done by
 * another axis is that axis's move, a table folded leaves its height out). Apply also turns a cart
 * of a facing rule before it gets closer to a cart with its back to it: that depends on where the
 * carts are then, so the box only says it may.
 */
import { esc, fmt, openBox } from './ui.js';
import { ruleCarts } from './roomcoords.js';
import { setupTargets, setupSteps, firmwareValue, moveCommand, choicesSetBy } from './live.js';

/** setup: {name, axes, problems}; axes: id -> axis view in axis-table order; cartName(id); rules: the survey's. */
export function showMoves(setup, { axes, cartName, rules = [] }) {
  const has = (id) => !!axes[id];
  const targets = setupTargets(axes, setup.axes || {}, has);
  const steps = setupSteps(axes, setup.axes || {}, has);
  const turns = rules.filter((r) => r.kind === 'facing' && steps.some(([id]) => ruleCarts(r).includes(axes[id].cart)))
    .map((r) => `${esc(cartName(r.cart))} may also turn first, to face a cart it gets closer to (${esc(r.label)}).`);

  let n = 0;
  let cart = null;
  const rows = steps.map(([id, v]) => {
    const ax = axes[id];
    const head = ax.cart === cart ? '' : `<tr class="mvt-cart"><td colspan="5"><b>${esc(cartName(ax.cart))}</b> · ${esc(ax.device)}</td></tr>`;
    cart = ax.cart;
    const fw = firmwareValue(ax, v);
    const sets = choicesSetBy(axes, id).filter(([c, option]) => targets[c.id] === option)
      .map(([c, option]) => `${esc(c.short)}: ${esc(option)}`);
    return `${head}<tr>
      <td class="mvt-n">${++n}</td>
      <td>${esc(ax.short)}${ax.verified ? '' : ' <span class="est" title="Not measured at both ends: Live does not move it on the real rig">estimated</span>'}</td>
      <td>${esc(fmt.by(ax.unit)(v))}${sets.length ? ` <em>· ${sets.join(', ')}</em>` : ''}</td>
      <td>${fw === null ? '—' : `${fw} <em>${esc(ax.firmware_unit)}</em>`}</td>
      <td><code>${esc(moveCommand(ax, v) || '—')}</code></td></tr>`;
  }).join('');

  const { box, close } = openBox(`
    <div class="vm-head"><h3>${esc(setup.name)} · Moves</h3><button class="ghost x" data-act="close" title="Close (Esc)">×</button></div>
    <div class="bxnote">Apply sends them one at a time, top to bottom.${turns.map((t) => `<br>${t}`).join('')}</div>
    ${steps.length ? `<table class="mvt">
      <thead><tr><th>#</th><th>Axis</th><th>To (reference point)</th><th>Firmware</th><th>Command</th></tr></thead>
      <tbody>${rows}</tbody></table>` : '<div class="ovnone">No axes</div>'}
    ${setup.problems?.length ? `<div class="bxnote warn">${setup.problems.map(esc).join('<br>')}</div>` : ''}`,
  'mv-box', { outside: true });
  box.querySelector('[data-act="close"]').onclick = close;
}
