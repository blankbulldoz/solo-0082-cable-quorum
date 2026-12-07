import { element, find, note } from './dom.js';
import { badge, carriers, ports as portStatus, sideNames } from './labels.js';

const HASH_NAMES = { l2: '二层键', l3: '三层键', l4: '四层键' };

const CLASS_TITLES = {
  isolated: '检修限用/隔离', unseen: '未见观测', down: '本端载波中断',
  waiting: '同步或收发待就绪', peer_unknown: '对端系统未确认', peer_down: '对端载波或限用',
  peer_waiting: '对端待就绪', peer_mismatch: '对端未互指', key_mismatch: '双端聚合键不一致',
  speed_mismatch: '双端速率不同', ready: '双端就绪', no_group: '无可选聚合组',
  below_min: '获选组低于最少成员数', egress_overload: '关键流出口超额', key_blocked: '关键流无合法出口',
};

function classTitle(code) {
  return CLASS_TITLES[code] ?? carriers[code]?.[0] ?? portStatus[code] ?? code;
}

function classTone(code) {
  if (code === 'ready' || code === 'up') return 'good';
  if (['below_min', 'waiting', 'peer_waiting', 'isolated'].includes(code)) return 'warn';
  return 'bad';
}

let record = null;
let probeOrders = [];

function activeAt(flow, tick) {
  return flow.start <= tick && tick < flow.end;
}

function renderFlowChecks() {
  if (!record) return;
  const tick = Number(find('cutover-tick').value);
  const box = find('cutover-flows');
  box.replaceChildren();
  for (const flow of record.flows) {
    const label = element('label', null, 'flow-check');
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.value = flow.id;
    const active = activeAt(flow, tick);
    checkbox.checked = active;
    checkbox.disabled = !active;
    label.append(checkbox, document.createTextNode(
      `${flow.id} · ${sideNames[flow.side]}发送 · ${flow.rate} Mbps · 活动区间 [${flow.start}, ${flow.end})` +
      (active ? '' : ' · 该刻不活动')));
    box.append(label);
  }
}

function fieldLabel(text, control) {
  const label = element('label', text);
  label.append(control);
  return label;
}

export function addActionRow(action = null) {
  if (!record) {
    find('cutover-result').replaceChildren(
      note('请先在「端口复核」页载入演示录制或导入录制，再录入切换动作。'));
    return;
  }
  const box = find('cutover-actions');
  const row = element('div', null, 'action-row');

  const idInput = element('input');
  idInput.type = 'text';
  idInput.className = 'act-id';
  idInput.placeholder = '动作标识，如 w1-rekey';
  idInput.required = true;
  if (action) idInput.value = action.id;
  row.append(fieldLabel('动作标识', idInput));

  const sideSelect = element('select');
  sideSelect.className = 'act-side';
  for (const [value, text] of [['west', '西端设备'], ['east', '东端设备']]) {
    const option = element('option', text);
    option.value = value;
    sideSelect.append(option);
  }
  if (action) sideSelect.value = action.side;
  row.append(fieldLabel('执行设备端', sideSelect));

  const portSelect = element('select');
  portSelect.className = 'act-port';
  for (const port of record.ports) {
    const option = element('option', `${sideNames[port.side]} ${port.port}`);
    option.value = `${port.side}/${port.port}`;
    portSelect.append(option);
  }
  if (action) portSelect.value = `${action.side}/${action.port}`;
  row.append(fieldLabel('本端端口', portSelect));

  const opSelect = element('select');
  opSelect.className = 'act-op';
  const keyOption = element('option', '改聚合键');
  keyOption.value = 'set_key';
  const carrierOption = element('option', '载波停用/恢复');
  carrierOption.value = 'set_carrier';
  opSelect.append(keyOption, carrierOption);
  if (action) opSelect.value = action.op;
  row.append(fieldLabel('配置动作', opSelect));

  const keyFields = element('div', null, 'act-key-fields');
  const keyInput = element('input');
  keyInput.type = 'number';
  keyInput.className = 'act-key';
  keyInput.min = '0';
  keyInput.max = '65535';
  keyInput.required = true;
  keyInput.value = action?.key ?? 11;
  const peerKeyInput = element('input');
  peerKeyInput.type = 'number';
  peerKeyInput.className = 'act-peer-key';
  peerKeyInput.min = '0';
  peerKeyInput.max = '65535';
  peerKeyInput.required = true;
  peerKeyInput.value = action?.peer_key ?? 21;
  keyFields.append(fieldLabel('新本端聚合键', keyInput), fieldLabel('新对端键声明', peerKeyInput));
  row.append(keyFields);

  const carrierFields = element('div', null, 'act-carrier-fields');
  const carrierSelect = element('select');
  carrierSelect.className = 'act-carrier';
  const upOption = element('option', '恢复载波（可收发）');
  upOption.value = 'true';
  const downOption = element('option', '停用载波（隔离）');
  downOption.value = 'false';
  carrierSelect.append(upOption, downOption);
  carrierSelect.value = String(action?.carrier ?? true);
  carrierFields.append(fieldLabel('动作后载波', carrierSelect));
  row.append(carrierFields);

  const afterInput = element('input');
  afterInput.type = 'text';
  afterInput.className = 'act-after';
  afterInput.placeholder = '前置动作标识，逗号分隔，如 w1-rekey';
  if (action?.after?.length) afterInput.value = action.after.join(', ');
  const afterLabel = fieldLabel('先后依赖（必须先完成的动作）', afterInput);
  afterLabel.className = 'act-after-label';
  row.append(afterLabel);

  const remove = element('button', '移除', 'text-button act-remove');
  remove.type = 'button';
  remove.addEventListener('click', () => row.remove());
  row.append(remove);

  const syncOp = () => {
    const isKey = opSelect.value === 'set_key';
    keyFields.hidden = !isKey;
    carrierFields.hidden = isKey;
    keyInput.required = isKey;
    peerKeyInput.required = isKey;
  };
  opSelect.addEventListener('change', syncOp);
  syncOp();
  box.append(row);
}

export function populateCutover(rec, ticks) {
  record = rec;
  probeOrders = [];
  find('cutover-min').value = rec.min_links;
  find('cutover-hash-west').value = rec.hash.west;
  find('cutover-hash-east').value = rec.hash.east;
  const tickSelect = find('cutover-tick');
  const values = [...new Set([0, ...ticks.map((row) => row.tick)])].sort((a, b) => a - b);
  tickSelect.replaceChildren(...values.map((tick) => {
    const option = element('option', `第 ${tick} 秒`);
    option.value = String(tick);
    return option;
  }));
  tickSelect.value = String(ticks[0]?.tick ?? 0);
  renderFlowChecks();
  find('cutover-actions').replaceChildren();
  addActionRow();
  resetCutoverResult();
}

export function fillCutoverPlan(rec, plan) {
  record = rec;
  probeOrders = plan.probes ?? [];
  find('cutover-tick').value = String(plan.tick ?? 0);
  renderFlowChecks();
  const wanted = new Set(plan.key_flows ?? []);
  find('cutover-flows').querySelectorAll('input[type=checkbox]').forEach((checkbox) => {
    checkbox.checked = wanted.has(checkbox.value);
  });
  find('cutover-min').value = plan.min_links ?? rec.min_links;
  if (plan.hash) {
    find('cutover-hash-west').value = plan.hash.west ?? rec.hash.west;
    find('cutover-hash-east').value = plan.hash.east ?? rec.hash.east;
  }
  const box = find('cutover-actions');
  box.replaceChildren();
  for (const action of plan.actions ?? []) addActionRow(action);
  resetCutoverResult();
}

export function readCutoverRequest() {
  const tick = Number(find('cutover-tick').value);
  const keyFlows = [...find('cutover-flows').querySelectorAll('input[type=checkbox]:checked')]
    .map((checkbox) => checkbox.value);
  const actions = [...find('cutover-actions').querySelectorAll('.action-row')].map((row) => {
    const [side, port] = row.querySelector('.act-port').value.split('/');
    const op = row.querySelector('.act-op').value;
    const after = row.querySelector('.act-after').value
      .split(',').map((token) => token.trim()).filter(Boolean);
    const action = {
      id: row.querySelector('.act-id').value.trim(),
      side, port, op,
    };
    if (op === 'set_key') {
      action.key = Number(row.querySelector('.act-key').value);
      action.peer_key = Number(row.querySelector('.act-peer-key').value);
    } else {
      action.carrier = row.querySelector('.act-carrier').value === 'true';
    }
    if (after.length) action.after = after;
    return action;
  });
  const request = {
    tick,
    min_links: Number(find('cutover-min').value),
    hash: { west: find('cutover-hash-west').value, east: find('cutover-hash-east').value },
    key_flows: keyFlows,
    actions,
  };
  if (probeOrders.length) request.probes = probeOrders;
  return request;
}

export function resetCutoverResult() {
  find('cutover-status').className = 'badge neutral';
  find('cutover-status').textContent = '待计算';
  find('cutover-result').replaceChildren(
    note('选择交接时刻、勾选关键流、录入两端动作与依赖后计算；也可直接载入两份演示计划查看次序对照与不可行分类。'));
}

function keyFlowTable(step) {
  const grid = element('table');
  const head = grid.createTHead().insertRow();
  for (const name of ['关键流', '发送端', '出口', '出口负载/容量', '超额', '换口']) {
    const cell = element('th', name);
    cell.scope = 'col';
    head.append(cell);
  }
  const body = grid.createTBody();
  for (const flow of step.key_flows) {
    const line = body.insertRow();
    if (!flow.ok) line.className = flow.reason === 'egress_overload' ? 'cut-kf-row over' : 'cut-kf-row blocked';
    else if (flow.switched) line.className = 'cut-kf-row switch';
    const cells = [
      flow.id,
      sideNames[flow.side],
      flow.port ?? '无出口',
      flow.load_rate === null || flow.load_rate === undefined ? '—' : `${flow.load_rate} / ${flow.capacity}`,
      flow.excess ? `+${flow.excess}` : '0',
      flow.switched ? `${flow.switched_from ?? '—'} → ${flow.port}` : '不变',
    ];
    for (const value of cells) line.insertCell().textContent = value;
  }
  return grid;
}

function pairChips(step) {
  const chips = element('div', null, 'cut-pair-chips');
  const entries = Object.entries(step.pair_counts ?? {}).filter(([status]) => status !== 'ready');
  if (!entries.length) {
    chips.append(badge('双端配对全部就绪', 'good'));
    return chips;
  }
  for (const [status, count] of entries) {
    chips.append(badge(`${portStatus[status] ?? status} ×${count}`,
      ['key_mismatch', 'peer_mismatch', 'speed_mismatch', 'down', 'peer_down'].includes(status) ? 'bad' : 'warn'));
  }
  return chips;
}

export function renderStepCard(step, { compact = false } = {}) {
  const card = element('div', null, 'cut-step');
  card.dataset.safe = String(step.safe);
  const head = element('div', null, 'cut-step-head');
  const title = step.action
    ? `第 ${step.index} 步 · ${step.action.id}（${sideNames[step.action.side]} ${step.action.port} · ${step.action.label ?? step.action.op}）`
    : '第 0 步 · 交接时刻现场快照（动作应用前）';
  head.append(element('strong', title));
  head.append(badge(step.safe ? '关键流全程承载' : '出现中断', step.safe ? 'good' : 'bad'));
  const agg = step.aggregate;
  const carrier = carriers[agg.status] ?? [agg.status, 'neutral'];
  head.append(badge(`${carrier[0]} · ${agg.selected?.id ?? '无获选组'} · ${agg.selected?.members.length ?? 0}/${agg.min_links} 成员`,
    carrier[1]));
  if (step.switch_count) head.append(badge(`本步换口 ${step.switch_count} 条关键流`, 'warn'));
  card.append(head);
  card.append(pairChips(step));
  const tableWrap = element('div', null, 'table-scroll cut-table');
  tableWrap.append(keyFlowTable(step));
  card.append(tableWrap);
  if (!compact && step.violations?.length) {
    const list = element('ul', null, 'cut-violations');
    for (const violation of step.violations) {
      const item = element('li', null, violation.code === 'egress_overload' ? 'over' : 'blocked');
      item.textContent = violation.code === 'egress_overload'
        ? `关键流 ${violation.flow} 有出口 ${violation.port}，但该出口 ${violation.load_rate}/${violation.capacity} Mbps，超额 ${violation.excess} Mbps，计为中断`
        : `关键流 ${violation.flow} 无合法出口（${violation.title}）`;
      list.append(item);
    }
    card.append(list);
  }
  return card;
}

function sequenceStrip(sequence, failingIndex = -1) {
  const strip = element('div', null, 'cut-seq-strip');
  sequence.forEach((id, index) => {
    const chip = element('span', `${index + 1}. ${id}`, 'cut-seq-chip');
    if (index + 1 === failingIndex) chip.classList.add('bad');
    strip.append(chip);
    if (index < sequence.length - 1) strip.append(element('span', '→', 'cut-seq-arrow'));
  });
  return strip;
}

function renderProbe(probe) {
  const card = element('div', null, 'cut-probe');
  const head = element('div', null, 'cut-step-head');
  head.append(element('strong', `次序对照 · ${probe.name}`));
  head.append(badge(probe.compliant ? '符合依赖' : '违反依赖', probe.compliant ? 'good' : 'bad'));
  head.append(badge(probe.safe ? '全程安全' : '中途中断', probe.safe ? 'good' : 'bad'));
  head.append(badge(`累计换口 ${probe.cost}`, 'neutral'));
  card.append(head);
  card.append(sequenceStrip(probe.order, probe.first_failure?.at_step ?? -1));
  if (probe.first_failure) {
    const ff = probe.first_failure;
    const box = element('div', null, 'cut-failure-line');
    box.append(document.createTextNode(`首个中断：第 ${ff.at_step} 步动作 ${ff.action}；状态类别 `));
    for (const code of ff.class_codes) box.append(badge(classTitle(code), classTone(code)));
    card.append(box);
  }
  const details = element('details');
  details.append(element('summary', `查看 ${probe.steps.length} 个中间状态逐步证据`));
  for (const step of probe.steps) details.append(renderStepCard(step, { compact: true }));
  card.append(details);
  return card;
}

function renderInfeasible(inf) {
  const wrap = element('div');
  const classGrid = element('div', null, 'cut-class-grid');
  for (const item of inf.blocker_classes) {
    const card = element('div', null, 'cut-class-card');
    card.append(element('strong', item.title));
    card.append(element('p', `${item.code} · 观测计数 ${item.count}`));
    classGrid.append(card);
  }
  wrap.append(classGrid);

  const sigHead = element('h3', '各失败签名覆盖的合规顺序');
  wrap.append(sigHead);
  const sigTable = element('table');
  const headRow = sigTable.createTHead().insertRow();
  for (const name of ['合规顺序数', '首失败状态类别', '代表顺序与断点']) {
    const th = element('th', name);
    th.scope = 'col';
    headRow.append(th);
  }
  const body = sigTable.createTBody();
  for (const summary of inf.order_failure_summary) {
    const line = body.insertRow();
    line.insertCell().textContent = String(summary.order_count);
    const codeCell = line.insertCell();
    for (const code of summary.class_codes) codeCell.append(badge(classTitle(code), classTone(code)));
    const example = summary.example;
    const cell = line.insertCell();
    cell.append(document.createTextNode(`${example.at_step} 步 ${example.action} ：`));
    cell.append(element('code', example.sequence.join(' > '), 'cut-code-line'));
  }
  const sigScroll = element('div', null, 'table-scroll cut-table');
  sigScroll.append(sigTable);
  wrap.append(sigScroll);

  wrap.append(element('h3', `死锁前沿（${inf.dead_ends.length} 个安全前缀，下一步全部封死）`));
  for (const frontier of inf.dead_ends) {
    const box = element('div', null, 'cut-frontier');
    const prefixText = frontier.prefix.length ? frontier.prefix.join(' > ') : '（交接初始状态，尚无动作）';
    const prefixLine = element('p');
    prefixLine.append(element('strong', '安全前缀：'));
    prefixLine.append(element('code', prefixText, 'cut-code-line'));
    box.append(prefixLine);
    const state = frontier.state;
    const stateLine = element('p', '当前仍安全：' +
      `${carriers[state.aggregate_status]?.[0] ?? state.aggregate_status} · 获选组 ${state.selected_group ?? '—'} · ` +
      `配对 ${JSON.stringify(state.pair_counts)}`);
    box.append(stateLine);
    const nextTable = element('table');
    const h = nextTable.createTHead().insertRow();
    for (const name of ['可执行下一步', '进入的状态类别', '关键流后果']) {
      const th = element('th', name);
      th.scope = 'col';
      h.append(th);
    }
    const tb = nextTable.createTBody();
    for (const nxt of frontier.blocked_next) {
      const line = tb.insertRow();
      line.insertCell().textContent = nxt.action_id;
      const codeCell = line.insertCell();
      for (const code of nxt.result.class_codes) {
        codeCell.append(badge(classTitle(code), classTone(code)));
      }
      const consequence = line.insertCell();
      const overs = nxt.result.violations.filter((v) => v.code === 'egress_overload');
      const blocked = nxt.result.violations.filter((v) => v.code === 'key_blocked');
      if (overs.length) {
        const v = overs[0];
        consequence.textContent = `出口 ${v.port} ${v.load_rate}/${v.capacity} Mbps，超额 ${v.excess}（${overs.length} 条关键流受影响）`;
      } else if (blocked.length) {
        consequence.textContent = `${blocked.length} 条关键流无合法出口（${nxt.result.aggregate_status}）`;
      } else {
        consequence.textContent = '配对/组状态不满足承载';
      }
    }
    const scroll = element('div', null, 'table-scroll cut-table');
    scroll.append(nextTable);
    box.append(scroll);
    wrap.append(box);
  }
  wrap.append(element('p', inf.explanation, 'muted cut-explanation'));
  return wrap;
}

export function drawCutoverResult(result) {
  const status = find('cutover-status');
  const target = find('cutover-result');
  target.replaceChildren();

  const banner = element('div', null, `cut-banner ${result.feasible ? 'good' : 'bad'}`);
  if (result.feasible) {
    banner.textContent = `可以安全完成：最优顺序累计关键流换口 ${result.best.cost} 次（${result.summary.safe_complete_orders}/${result.summary.compliant_orders} 个合规序全程安全）`;
    status.className = 'badge good';
    status.textContent = '存在安全顺序';
  } else {
    banner.textContent = `所有 ${result.infeasible.total_compliant_orders} 个合规顺序都无法全程安全完成（已全量扫描 ${result.infeasible.orders_scanned} 个）`;
    status.className = 'badge bad';
    status.textContent = '全序不可行';
  }
  target.append(banner);

  const chips = element('div', null, 'cut-summary-chips');
  const stats = [
    ['配置动作', result.summary.action_count],
    ['关键流', result.summary.key_flow_count],
    ['合规拓扑序', result.summary.compliant_orders],
    ['全程安全序', result.summary.safe_complete_orders],
    ['最少累计换口', result.summary.best_switch_count ?? '—'],
  ];
  for (const [label, value] of stats) {
    const chip = element('div', null, 'cut-stat');
    chip.append(element('b', String(value)));
    chip.append(document.createTextNode(label));
    chips.append(chip);
  }
  target.append(chips);

  if (result.feasible) {
    const planHead = element('div', null, 'section-head line');
    planHead.append(element('h3', '可照着执行的最优顺序'));
    planHead.append(badge(result.summary.stable_tie_break, 'neutral'));
    target.append(planHead);
    target.append(sequenceStrip(result.best.sequence));
    for (const step of result.best.steps) target.append(renderStepCard(step));
  } else {
    const initHead = element('h3', '交接时刻初始状态证据');
    target.append(initHead);
    target.append(renderStepCard(result.initial));
    target.append(element('h3', '不可行分类与封死前沿'));
    target.append(renderInfeasible(result.infeasible));
  }

  if (result.probes?.length) {
    target.append(element('h3', '同一起点与终点的次序对照'));
    for (const probe of result.probes) target.append(renderProbe(probe));
  }
  target.append(element('p', '计算沿用所选交接时刻的冻结观测；换口次数按相邻状态间每条关键流发送出口变化累计，并列最优以动作标识字典序稳定裁决。', 'muted cut-explanation'));
}

// 静态控件绑定（模块随 app.js 以 defer 方式加载，DOM 已就绪）。
find('cutover-add-action').addEventListener('click', () => addActionRow());
find('cutover-tick').addEventListener('change', renderFlowChecks);
