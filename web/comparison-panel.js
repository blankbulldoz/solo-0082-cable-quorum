import { element, find, note, table } from './dom.js';
import { badge, carriers, sideNames } from './labels.js';

function summary(title, data) {
  const box = element('div', null, 'trial-summary');
  box.append(element('h3', title), badge(...carriers[data.status]));
  box.append(element('p', `组 ${data.group ?? '—'} · ${data.members} 个成员 · 容量 ${data.capacity} Mbps`));
  box.append(element('p', `受阻 ${data.blocked} Mbps · 超额 ${data.excess} Mbps`));
  return box;
}

function scrollTable(headers, rows, className = '') {
  const wrap = element('div', null, `table-scroll ${className}`);
  wrap.append(table(headers, rows));
  return wrap;
}

const CARD_STATE = {
  draining: ['排空中 · 旧流保留', 'good'],
  interrupted: ['资格中断 · 已改道', 'warn'],
  closed: ['排空窗口已结束', 'neutral'],
  before: ['排空未开始', 'neutral'],
};

function cardBadge(win) {
  if (win.state === 'ready') {
    if (win.ready_basis === 'reroute') return ['原占用已释放 · 故障改道', 'warn'];
    if (win.ready_basis === 'empty') return ['进入时无旧流占用', 'neutral'];
    return ['原流已结束 · 可下线', 'good'];
  }
  return CARD_STATE[win.state] ?? [win.state, 'neutral'];
}

function drainDisposition(drain) {
  if (!drain) return '—';
  if (drain.role === 'pinned') return '钉住保留在排空成员';
  if (drain.role === 'rerouted') return `断裂改道：${drain.reason ?? '资格变化'}`;
  return '新路由 · 不分配给排空成员';
}

function drainCard(win) {
  const card = element('div', null, `drain-card drain-${win.state} basis-${win.ready_basis ?? 'none'}`);
  const [badgeText, tone] = cardBadge(win);
  const member = win.member ? `${win.member.west} ↔ ${win.member.east} · ${win.member.speed} Mbps` : '进入时不在获选组';
  const head = element('div', null, 'drain-head');
  head.append(element('h3', `排空台账 · ${win.side_text} ${win.port}（${member}）`), badge(badgeText, tone));
  card.append(head);
  card.append(element('p', `半开窗口 [${win.start}, ${win.end}) 秒：起点前已在该双端成员上的旧流钉住延续；起点同刻及以后的新流、因其他故障改道的流都不得进入该成员。`));
  if (win.ready_at != null) {
    const ready = element('p', `成员可下线时刻：第 ${win.ready_at} 秒 —— ${win.ready_basis_text ?? '原占用已释放'}。`);
    ready.className = 'drain-ready';
    card.append(ready);
  } else if (win.state === 'draining') {
    card.append(element('p', '仍有钉住旧流占用；最后一条原流释放后即标出可下线时刻。', 'drain-wait'));
  }

  if (win.events.length) {
    const log = element('ul', null, 'drain-events');
    for (const event of win.events) {
      const line = element('li', null, `drain-event event-${event.kind}`);
      line.append(element('span', `第 ${event.tick} 秒`, 'drain-event-tick'), element('span', event.text));
      log.append(line);
    }
    card.append(log);
  }

  if (win.pins.length) {
    card.append(element('h4', '入口钉住的旧流（保留 / 退出 / 改道）'));
    const rows = win.pins.map((pin) => [
      pin.id, sideNames[pin.side], `${pin.egress} → ${pin.peer}`, pin.rate,
      pin.outcome_text, pin.release_tick != null ? `第 ${pin.release_tick} 秒` : '—',
      pin.current_port ?? (pin.current_status === 'blocked' ? '受阻' : '—'),
      pin.reason ?? '—',
    ]);
    card.append(scrollTable(['原流', '方向', '入口出口', 'Mbps', '结局', '释放时刻', '当刻出口', '原因'], rows, 'drain-table'));
  }

  if (win.new_flows.length) {
    card.append(element('h4', '窗口内开始的新流（一律不钉住）'));
    const rows = win.new_flows.map((flow) => [
      flow.id, sideNames[flow.side],
      `第 ${flow.start} 秒${flow.start === win.start ? '（恰为窗口起点）' : ''}`,
      flow.rate, flow.status === 'blocked' ? '受阻' : (flow.port ?? '—'),
      drainDisposition(flow.drain),
    ]);
    card.append(scrollTable(['新流', '方向', '开始时刻', 'Mbps', '当刻出口', '排空处置'], rows, 'drain-table'));
  }
  return card;
}

export function drawComparison(result) {
  const target = find('trial-result');
  const controls = element('div', null, 'trial-choices');
  const label = element('label', '观测边界');
  label.htmlFor = 'trial-tick';
  const picker = element('select');
  picker.id = 'trial-tick';
  for (const row of result) {
    const drainBreak = row.drain?.windows?.some((win) => win.events.some((event) => event.kind === 'break' && event.tick === row.tick));
    const tag = drainBreak ? ' · 排空资格中断' : (row.flows.length ? ` · ${row.flows.length} 条流改变` : '');
    const option = element('option', `第 ${row.tick} 秒${tag}`);
    option.value = row.tick;
    picker.append(option);
  }
  controls.append(label, picker);
  const body = element('div');
  const render = () => {
    const row = result.find((entry) => entry.tick === Number(picker.value));
    const cards = element('div', null, 'trial-summaries');
    cards.append(summary('录制策略', row.base), summary('检修候选', row.candidate));

    const sections = [cards];
    if (row.drain?.windows?.length) {
      const ledger = element('div', null, 'drain-ledger');
      for (const win of row.drain.windows) ledger.append(drainCard(win));
      sections.push(ledger);
    }

    const changes = row.flows.map((flow) => [
      flow.id, sideNames[flow.side], flow.old.port ?? '受阻', flow.new.port ?? '受阻', flow.rate,
      drainDisposition(flow.new.drain),
    ]);
    const details = element('div', null, 'table-scroll');
    details.append(changes.length
      ? table(['流', '发送端', '录制出口', '候选出口', 'Mbps', '排空处置'], changes)
      : note('当刻普通哈希落点相同；排空台账中的钉住、改道与恢复不回迁仍逐项列出。'));
    sections.push(details);
    body.replaceChildren(...sections);
  };
  picker.addEventListener('change', render);
  const breakRow = result.find((row) => row.drain?.windows?.some(
    (win) => win.events.some((event) => event.kind === 'break' && event.tick === row.tick)));
  const changed = breakRow ?? result.find((row) => row.flows.length);
  if (changed) picker.value = changed.tick;
  render();
  target.replaceChildren(controls, body);
}
