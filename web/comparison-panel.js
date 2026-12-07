import { element, find, note, table } from './dom.js';
import { badge, carriers, sideNames } from './labels.js';

function summary(title, data) {
  const box = element('div', null, 'trial-summary');
  box.append(element('h3', title), badge(...carriers[data.status]));
  box.append(element('p', `组 ${data.group ?? '—'} · ${data.members} 个成员 · 容量 ${data.capacity} Mbps`));
  box.append(element('p', `受阻 ${data.blocked} Mbps · 超额 ${data.excess} Mbps`));
  return box;
}

export function drawComparison(result) {
  const target = find('trial-result');
  const controls = element('div', null, 'trial-choices');
  const label = element('label', '观测边界');
  label.htmlFor = 'trial-tick';
  const picker = element('select');
  picker.id = 'trial-tick';
  for (const row of result) {
    const label = `第 ${row.tick} 秒${row.flows.length ? ` · ${row.flows.length} 条流改变` : ''}`;
    const option = element('option', label);
    option.value = row.tick;
    picker.append(option);
  }
  controls.append(label, picker);
  const body = element('div');
  const render = () => {
    const row = result.find((entry) => entry.tick === Number(picker.value));
    const cards = element('div', null, 'trial-summaries');
    cards.append(summary('录制策略', row.base), summary('检修候选', row.candidate));
    const changes = row.flows.map((flow) => [flow.id, sideNames[flow.side], flow.old.port ?? '受阻', flow.new.port ?? '受阻', flow.rate]);
    const details = element('div', null, 'table-scroll');
    details.append(changes.length ? table(['流', '发送端', '录制出口', '候选出口', 'Mbps'], changes) : note('当刻流落点相同。'));
    body.replaceChildren(cards, details);
  };
  picker.addEventListener('change', render);
  const changed = result.find((row) => row.flows.length);
  if (changed) picker.value = changed.tick;
  render();
  target.replaceChildren(controls, body);
}
