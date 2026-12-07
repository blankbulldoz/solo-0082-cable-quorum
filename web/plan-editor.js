import { element, find } from './dom.js';
import { sideNames } from './labels.js';

export function populatePlan(capture, raw = capture) {
  find('min-links').value = raw.min_links;
  find('recover-wait').value = raw.recover_wait ?? capture.recover_wait ?? 0;
  find('hash-west').value = raw.hash.west;
  find('hash-east').value = raw.hash.east;
  find('windows').replaceChildren();
  for (const window of raw.disabled ?? []) addWindow(capture, window);
}

export function addWindow(capture, window) {
  const row = element('div', null, 'window-row');
  const portChoice = element('select');
  portChoice.className = 'window-port';
  for (const port of capture.ports) {
    const option = element('option', `${sideNames[port.side]} ${port.port}`);
    option.value = `${port.side}/${port.port}`;
    portChoice.append(option);
  }
  if (window) portChoice.value = `${window.side}/${window.port}`;
  const fields = [element('label', '端口')];
  fields[0].append(portChoice);
  for (const [name, title, fallback] of [['start', '起秒', 0], ['end', '止秒', capture.horizon]]) {
    const label = element('label', title);
    const input = element('input');
    input.className = `window-${name}`;
    input.type = 'number';
    input.required = true;
    input.min = String(name === 'end' ? 1 : 0);
    input.max = String(capture.horizon);
    input.value = window?.[name] ?? fallback;
    label.append(input);
    fields.push(label);
  }
  const remove = element('button', '移除');
  remove.type = 'button';
  remove.addEventListener('click', () => {
    row.remove();
    find('trial-form').dispatchEvent(new Event('input'));
  });
  row.append(...fields, remove);
  find('windows').append(row);
}

export function readPlan() {
  return {
    min_links: find('min-links').valueAsNumber,
    recover_wait: find('recover-wait').valueAsNumber,
    hash: { west: find('hash-west').value, east: find('hash-east').value },
    disabled: [...document.querySelectorAll('.window-row')].map((row) => {
      const [side, port] = row.querySelector('.window-port').value.split('/');
      return { side, port, start: row.querySelector('.window-start').valueAsNumber, end: row.querySelector('.window-end').valueAsNumber };
    }),
  };
}
