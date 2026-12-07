import { element, find, note, table } from './dom.js';
import { sideNames } from './labels.js';

export function drawLoads(frame) {
  const destination = find('loads');
  if (!frame.loads.length) {
    destination.replaceChildren(note('聚合未承载，暂无成员出口负载。'));
  } else {
    destination.replaceChildren();
    for (const side of Object.keys(sideNames)) {
      const block = element('div', null, 'direction');
      block.append(element('h3', `${sideNames[side]}发送`));
      for (const load of frame.loads.filter((entry) => entry.side === side)) {
        const row = element('div', null, 'load-row');
        const track = element('div', null, 'load-track');
        const fill = element('i', null, load.excess ? 'over' : null);
        fill.style.width = `${Math.min(100, load.rate / load.capacity * 100)}%`;
        track.append(fill);
        row.title = load.excess ? `超额 ${load.excess} Mbps` : `远端 ${load.peer}`;
        row.append(element('span', load.port), track, element('span', `${load.rate} / ${load.capacity}`));
        block.append(row);
      }
      destination.append(block);
    }
  }
  const flows = frame.flows.map((flow) => [flow.id, sideNames[flow.side], flow.port ?? '受阻', flow.peer, flow.rate]);
  find('flows').replaceChildren(flows.length ? table(['流', '方向', '出口', '对端', '流速'], flows) : note('当刻无活动流。'));
}
