import { element, find, note } from './dom.js';
import { carriers } from './labels.js';

export function drawTimeline(rows, tick, select, reveal = false) {
  const marked = rows.findIndex((r) => r.tick === tick);
  const container = find('boundary-list');
  const previousScroll = container.scrollLeft;
  const active = document.activeElement;
  const oldTick = container.contains(active) ? active.textContent : null;
  const buttons = rows.map((row) => {
    const tone = row.excess && row.status === 'up' ? 'warn' : carriers[row.status][1];
    const button = element('button', row.tick, tone);
    button.type = 'button';
    button.title = `${row.tick} 秒 · ${carriers[row.status][0]}`;
    button.setAttribute('aria-pressed', row.tick === tick);
    button.addEventListener('click', () => select(row.tick));
    return button;
  });
  container.replaceChildren(...(buttons.length ? buttons : [note('等待录制')]));
  container.scrollLeft = previousScroll;
  if (reveal && marked >= 0) buttons[marked].scrollIntoView({ block: 'nearest', inline: 'nearest' });
  if (oldTick !== null) buttons.find((button) => button.textContent === oldTick)?.focus({ preventScroll: true });
  find('prev').disabled = marked <= 0;
  find('next').disabled = marked < 0 || marked >= rows.length - 1;
  find('tick-label').value = tick === null ? '—' : `第 ${tick} 秒`;
}
