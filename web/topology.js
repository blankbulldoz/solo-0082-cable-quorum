import { element, find } from './dom.js';
import { badge, carriers, ports } from './labels.js';

function endpoint(port, side, detail) {
  const node = element('div', port || '—', `endpoint ${side}`);
  if (detail) node.append(element('span', detail, 'endpoint-detail'));
  return node;
}

function pairRow(west, east, mark, tone, detail, selected) {
  const row = element('div', null, selected ? 'link-line selected' : 'link-line');
  row.append(endpoint(west, 'west', detail), badge(mark, tone), endpoint(east, 'east', detail));
  return row;
}

export function drawPorts(record, frame) {
  const aggregate = frame.aggregate;
  const carrier = find('carrier');
  const [title, tone] = carriers[aggregate.status];
  const wait = aggregate.status === 'holding' ? ` · 第 ${aggregate.recover_at} 秒恢复` : '';
  carrier.className = `badge ${tone}`;
  carrier.textContent = `${title}${wait} · ${aggregate.selected?.members.length ?? 0}/${aggregate.min_links}`;
  const systems = element('div', null, 'system-line');
  systems.append(
    element('span', `西端 · ${record.systems.west}`), element('span', ''),
    element('span', `东端 · ${record.systems.east}`, 'east'),
  );
  const rows = [systems];
  for (const group of aggregate.groups) {
    const selected = group.id === aggregate.selected?.id;
    for (const pair of group.members) {
      const detail = `${pair.speed} Mbps · ${group.id.split(':').slice(0, 2).join('/')}`;
      rows.push(pairRow(pair.west, pair.east, selected ? '获选成员' : '候补成员', selected ? 'good' : 'neutral', detail, selected));
    }
  }
  for (const entry of frame.pairs.filter((port) => port.status !== 'ready')) {
    const row = pairRow(entry.side === 'west' ? entry.port : null, entry.side === 'east' ? entry.port : null,
      ports[entry.status], 'warn');
    if (entry.observed) row.title = `第 ${entry.observed.tick} 秒观测 · 对端 ${entry.observed.peer_port ?? '未知'}`;
    rows.push(row);
  }
  find('port-board').replaceChildren(...rows);
}
