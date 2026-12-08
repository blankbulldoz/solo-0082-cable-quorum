import { element, find } from './dom.js';
import { sideNames } from './labels.js';

const MODE_OPTIONS = [
  ['isolate', '限用 · 立即换口'],
  ['drain', '排空 · 钉住入口旧流'],
];

export function populatePlan(capture, raw = capture) {
  find('min-links').value = raw.min_links;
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

  const modeChoice = element('select');
  modeChoice.className = 'window-mode';
  for (const [value, label] of MODE_OPTIONS) {
    const option = element('option', label);
    option.value = value;
    modeChoice.append(option);
  }
  modeChoice.value = window?.mode ?? 'isolate';
  modeChoice.title = '限用：区间内端口判隔离、流马上换口；排空：入口旧流钉住延续，新流与改道流不得进入。';

  const fields = [element('label', '端口'), element('label', '处置方式')];
  fields[0].append(portChoice);
  fields[1].append(modeChoice);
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
  const remove = element('button', '移除', 'remove-window');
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
    hash: { west: find('hash-west').value, east: find('hash-east').value },
    disabled: [...document.querySelectorAll('.window-row')].map((row) => {
      const [side, port] = row.querySelector('.window-port').value.split('/');
      return {
        side, port,
        mode: row.querySelector('.window-mode').value,
        start: row.querySelector('.window-start').valueAsNumber,
        end: row.querySelector('.window-end').valueAsNumber,
      };
    }),
  };
}
