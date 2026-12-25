// The one switch of self-repair (hub/repair.py), under the rules on Machines, Jobs: on, a failed job is tried again and
// then an agent looks; off, the ordinary alarms speak. Only the owner's own login may flip it (POST /api/repairs/switch).
import { api, h, showError } from './shared.js';

/**
 * @param {{id: string, on?: boolean | null}[] | undefined} limits  the cards of hub/limits.py; self-repair's says `on`
 * @param {() => void} reload  reads the page's data again, so card and switch show what the hub really did
 */
export function repairSwitch(limits, reload) {
  const card = limits?.find((l) => l.id === 'self-repair');
  if (!card || typeof card.on !== 'boolean') return null;
  const on = card.on;
  const flip = async (/** @type {MouseEvent} */ e) => {
    const button = /** @type {HTMLButtonElement} */ (e.currentTarget);
    button.disabled = true;
    try {
      await api('/api/repairs/switch', { on: !on });
      reload();
    } catch (err) {
      button.disabled = false;
      showError(err);
    }
  };
  return h('div', { class: 'limit-switch' },
    h('span', {}, on ? 'Failed jobs are repaired by themselves' : 'Failed jobs only raise an alarm'),
    h('button', { class: `switch${on ? ' on' : ''}`, type: 'button', role: 'switch', 'aria-checked': String(on), 'aria-label': 'Self-repair', onclick: flip },
      h('span', { class: 'knob' }), h('span', { class: 'slabel' }, on ? 'On' : 'Off')));
}
