import { get, post } from './api.js';
import { element, find, note, table } from './dom.js';
import { badge, sideNames } from './labels.js';

const HASH_LABEL = { l2: '二层', l3: '三层', l4: '四层' };
const SIDE_OPTIONS = [['west', '西端发送'], ['east', '东端发送']];
const TIE_LABEL = {
  unique_top: '最高分唯一',
  current_continuity: '最高分并列 · 保留当前仍合格组',
  existing_order: '最高分并列 · 沿用现有容量序',
  no_eligible_group: '没有合格组',
};

const state = {
  key: null, record: null, ticks: [],
  scenarios: [], result: null, groupId: null, ticket: 0, hooks: {},
};

function cmNotify(message, isError = false) {
  const target = find('cm-notice');
  if (!target) return;
  target.textContent = message;
  target.hidden = !message;
  target.toggleAttribute('data-error', Boolean(isError));
}

function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// ---------------------------------------------------------------------------
// 表单小控件
// ---------------------------------------------------------------------------

function textInput(value, onInput, type = 'text') {
  const input = document.createElement('input');
  input.type = type;
  input.value = value == null ? '' : String(value);
  input.addEventListener('input', () => onInput(input.value));
  return input;
}

function numberInput(value, onInput, options = {}) {
  const input = textInput(value, (raw) => onInput(raw === '' ? null : Number(raw)), 'number');
  if (options.min != null) input.min = String(options.min);
  if (options.max != null) input.max = String(options.max);
  input.required = false;
  return input;
}

function selectInput(options, value, onChange) {
  const select = document.createElement('select');
  for (const [itemValue, label] of options) {
    const option = element('option', label);
    option.value = itemValue;
    select.append(option);
  }
  select.value = value;
  select.addEventListener('change', () => onChange(select.value));
  return select;
}

function field(labelText, control) {
  const label = element('label', null, 'cm-field');
  label.append(element('span', labelText), control);
  return label;
}

function splitIds(text) {
  return [...new Set(String(text || '').split(/[\s,，;；]+/).map((item) => item.trim()).filter(Boolean))];
}

// ---------------------------------------------------------------------------
// 限用区间编辑（与检修候选同构，端口来自当前录制）
// ---------------------------------------------------------------------------

function windowRow(window) {
  const win = window || { side: 'west', port: state.record?.ports[0]?.port || 'w01', start: 0, end: state.record?.horizon || 24 };
  const row = element('div', null, 'window-row');
  const portLabel = element('label', '端口');
  const portChoice = selectInput(
    (state.record?.ports || []).map((port) => [`${port.side}/${port.port}`, `${sideNames[port.side]} ${port.port}`]),
    `${win.side}/${win.port}`, () => {});
  portChoice.className = 'window-port';
  portLabel.append(portChoice);
  const startLabel = element('label', '起秒');
  const start = numberInput(win.start, () => {}, { min: 0, max: state.record?.horizon });
  start.className = 'window-start';
  startLabel.append(start);
  const endLabel = element('label', '止秒');
  const end = numberInput(win.end, () => {}, { min: 1, max: state.record?.horizon });
  end.className = 'window-end';
  endLabel.append(end);
  const remove = element('button', '移除', 'text-button');
  remove.type = 'button';
  remove.addEventListener('click', () => row.remove());
  row.append(portLabel, startLabel, endLabel, remove);
  return row;
}

function readWindows() {
  return [...document.querySelectorAll('#cm-windows .window-row')].map((row) => {
    const [side, port] = row.querySelector('.window-port').value.split('/');
    return {
      side, port,
      start: Number(row.querySelector('.window-start').value),
      end: Number(row.querySelector('.window-end').value),
    };
  });
}

// ---------------------------------------------------------------------------
// 负载份与流编辑
// ---------------------------------------------------------------------------

function newFlow() {
  const stamp = `${Date.now().toString(36)}-${Math.floor(Math.random() * 1000)}`;
  return {
    id: `flow-${stamp}`, side: 'west', rate: 100,
    src: '192.0.2.100', dst: '198.51.100.100', sport: 20000, dport: 443, protocol: 'tcp',
    src_mac: '02:00:00:00:00:10', dst_mac: '02:00:00:00:00:02',
  };
}

function newScenario() {
  return { id: `load-${Math.random().toString(36).slice(2, 7)}`, title: '新的可能负载', flows: [] };
}

function hashField(labelText, value, onInput) {
  return field(labelText, textInput(value, onInput));
}

function flowRow(scenario, flow, index, rerender) {
  const row = element('div', null, 'cm-flow');
  const main = element('div', null, 'cm-flow-main');
  const idControl = textInput(flow.id, (value) => { flow.id = value; });
  idControl.className = 'cm-f-id';
  const sideControl = selectInput(SIDE_OPTIONS, flow.side, (value) => { flow.side = value; });
  const rateControl = numberInput(flow.rate, (value) => { flow.rate = value; }, { min: 1, max: 800000 });
  const remove = element('button', '删除流', 'text-button cm-flow-del');
  remove.type = 'button';
  remove.addEventListener('click', () => {
    scenario.flows.splice(index, 1);
    rerender();
  });
  main.append(field('流标识', idControl), field('发送端', sideControl), field('速率 Mbps', rateControl), remove);

  const details = element('details', null, 'cm-hash-details');
  details.append(element('summary', '哈希键字段（默认二层用 MAC、三层用地址、四层含端口）'));
  const grid = element('div', null, 'cm-hash-grid');
  grid.append(
    hashField('源 IPv4/IPv6', flow.src, (v) => { flow.src = v; }),
    hashField('目的地址', flow.dst, (v) => { flow.dst = v; }),
    hashField('源 MAC', flow.src_mac, (v) => { flow.src_mac = v; }),
    hashField('目的 MAC', flow.dst_mac, (v) => { flow.dst_mac = v; }),
    field('协议', selectInput([['tcp', 'tcp'], ['udp', 'udp']], flow.protocol, (v) => { flow.protocol = v; })),
    field('源端口', numberInput(flow.sport, (v) => { flow.sport = v == null ? 0 : v; }, { min: 0, max: 65535 })),
    field('目的端口', numberInput(flow.dport, (v) => { flow.dport = v == null ? 0 : v; }, { min: 0, max: 65535 })),
  );
  details.append(grid);
  row.append(main, details);
  return row;
}

function scenarioCard(scenario, index) {
  const card = element('div', null, 'cm-scenario');
  const head = element('div', null, 'cm-sc-head');
  const idControl = textInput(scenario.id, (value) => { scenario.id = value; });
  idControl.className = 'cm-sc-id';
  const titleControl = textInput(scenario.title, (value) => { scenario.title = value; });
  titleControl.className = 'cm-sc-title';
  const remove = element('button', '移除该份', 'text-button');
  remove.type = 'button';
  remove.addEventListener('click', () => {
    state.scenarios.splice(index, 1);
    renderScenarios();
  });
  head.append(field('负载标识', idControl), field('标题', titleControl), remove);
  const flows = element('div', null, 'cm-flow-rows');
  scenario.flows.forEach((flow, flowIndex) => {
    flows.append(flowRow(scenario, flow, flowIndex, renderScenarios));
  });
  const addFlow = element('button', `+ 添加流（${scenario.flows.length}）`, 'text-button cm-add-flow');
  addFlow.type = 'button';
  addFlow.addEventListener('click', () => {
    scenario.flows.push(newFlow());
    renderScenarios();
  });
  card.append(head, flows, addFlow);
  return card;
}

function renderScenarios() {
  const container = find('cm-scenarios');
  container.replaceChildren(...state.scenarios.map((scenario, index) => scenarioCard(scenario, index)));
}

function refreshDatalist() {
  const ids = new Set(state.record?.flows.map((flow) => flow.id) || []);
  for (const scenario of state.scenarios) for (const flow of scenario.flows) ids.add(flow.id);
  find('cm-flow-options').replaceChildren(...[...ids].map((id) => element('option', id)));
}

function loadDocument(doc) {
  state.scenarios = JSON.parse(JSON.stringify(doc.scenarios || []));
  const tickSelect = find('cm-tick');
  const tick = String(doc.at ?? 0);
  if (![...tickSelect.options].some((option) => option.value === tick)) {
    const option = element('option', `第 ${tick} 秒（输入）`);
    option.value = tick;
    tickSelect.append(option);
  }
  tickSelect.value = tick;
  if (doc.plan) {
    find('cm-min').value = doc.plan.min_links ?? state.record?.min_links ?? 2;
    find('cm-hash-west').value = doc.plan.hash?.west ?? state.record?.hash?.west ?? 'l2';
    find('cm-hash-east').value = doc.plan.hash?.east ?? state.record?.hash?.east ?? 'l3';
  }
  find('cm-critical').value = (doc.critical || []).join(', ');
  find('cm-named').value = (doc.named || []).join(', ');
  find('cm-target').value = doc.bandwidth_target ?? '';
  find('cm-windows').replaceChildren();
  for (const window of doc.plan?.disabled || []) find('cm-windows').append(windowRow(window));
  renderScenarios();
  refreshDatalist();
}

function readPayload() {
  return {
    id: state.key,
    at: Number(find('cm-tick').value || 0),
    plan: {
      min_links: find('cm-min').valueAsNumber || 2,
      hash: { west: find('cm-hash-west').value, east: find('cm-hash-east').value },
      disabled: readWindows(),
    },
    critical: splitIds(find('cm-critical').value),
    named: splitIds(find('cm-named').value),
    bandwidth_target: find('cm-target').value === '' ? undefined : find('cm-target').valueAsNumber,
    scenarios: state.scenarios,
  };
}

// ---------------------------------------------------------------------------
// 结果渲染
// ---------------------------------------------------------------------------

function renderContext(result) {
  const box = element('div', null, 'cm-context');
  box.append(element('span', `复核时刻：第 ${result.tick} 秒`));
  box.append(element('span', `成员门槛：${result.context.min_links}`));
  box.append(element('span', `哈希：西 ${HASH_LABEL[result.plan.hash.west]} / 东 ${HASH_LABEL[result.plan.hash.east]}`));
  const current = result.context.current_group;
  const currentBadge = badge(current ? `基线当前组 ${current}` : '基线无承载组', current ? 'neutral' : 'bad');
  box.append(currentBadge);
  const seek = element('button', '在时间轴查看该时刻', 'text-button');
  seek.type = 'button';
  seek.addEventListener('click', () => {
    document.dispatchEvent(new CustomEvent('cq:seek-tick', { detail: { tick: result.tick } }));
  });
  box.append(seek);
  if (result.warnings?.length) {
    const warn = element('p', result.warnings.join('；'), 'cm-warnings');
    box.append(warn);
  }
  return box;
}

function renderContrast(result) {
  const contrast = result.contrast;
  const banner = element('div', null, `cm-banner ${contrast.same_choice ? 'good' : 'warn'}`);
  banner.append(element('strong', contrast.same_choice
    ? `两种承诺选择一致：${contrast.bandwidth_winner}`
    : `同一输入下两种承诺选择不同组：带宽 → ${contrast.bandwidth_winner}，点名 → ${contrast.named_winner}`));
  if (contrast.overturn) {
    const trace = contrast.overturn;
    banner.append(element('p', trace.explanation, 'cm-trace'));
    const locate = element('button', `定位推翻证据（${trace.scenario_id} · ${trace.direction} · ${trace.port}）`, 'text-button');
    locate.type = 'button';
    locate.addEventListener('click', () => {
      state.groupId = trace.group_id;
      drawResult(result);
      find(`cm-audit-${trace.scenario_id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    banner.append(locate);
  } else {
    banner.append(element('p', contrast.summary, 'cm-trace'));
  }
  return banner;
}

function choiceCard(title, selection, result, metricLabel) {
  const card = element('div', null, 'cm-choice');
  card.append(element('h3', title));
  const metric = element('div', null, 'cm-metric');
  metric.append(element('strong', `${selection.score}`), element('span', metricLabel));
  card.append(metric);
  card.append(element('p', `选中组：${selection.group_id ?? '—'}`));
  card.append(element('p', `同分裁决：${TIE_LABEL[selection.tie_rule] ?? selection.tie_rule}`));
  if (selection.tied) card.append(element('p', `并列最高分：${selection.tied_ids.join('、')}`));
  if (title.startsWith('带宽')) {
    const winner = result.groups.find((group) => group.id === selection.group_id);
    const target = winner?.bandwidth.target;
    if (target != null) {
      card.append(badge(winner.bandwidth.target_met ? `达到目标 ${target} Mbps` : `未达目标 ${target} Mbps`,
        winner.bandwidth.target_met ? 'good' : 'bad'));
    }
  } else {
    card.append(element('p', `指定流共 ${result.commitment.named.length} 条，逐条跨负载结论见下。`));
  }
  return card;
}

function renderChoices(result) {
  const grid = element('div', null, 'cm-choice-cards');
  grid.append(
    choiceCard('带宽承诺（应急带宽保底）', result.selection.bandwidth, result, 'Mbps · 任一份负载下至少可供的关键流速率'),
    choiceCard('点名承诺（交接单指定流）', result.selection.named, result, '条 · 在其出现的每份负载都通过'),
  );
  return grid;
}

function renderCandidateTable(result) {
  const grid = element('div', null, 'table-scroll cm-candidate-scroll');
  const tableNode = element('table');
  const head = tableNode.createTHead().insertRow();
  for (const name of ['现有序', '候选组', '成员/门槛', '容量 Mbps', '资格', '带宽保底 Mbps', '绑定负载', '点名保住', '标记']) {
    const cell = element('th', name);
    cell.scope = 'col';
    head.append(cell);
  }
  const body = tableNode.createTBody();
  const bwWinner = result.selection.bandwidth.group_id;
  const namedWinner = result.selection.named.group_id;
  for (const group of result.groups) {
    const row = body.insertRow();
    row.className = `cm-cand-row${group.id === state.groupId ? ' selected' : ''}`;
    row.tabIndex = 0;
    row.addEventListener('click', () => {
      state.groupId = group.id;
      drawResult(result);
      find('cm-detail')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    row.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') row.click();
    });
    const marks = element('td');
    if (group.current) marks.append(badge('当前组', 'neutral'));
    if (group.id === bwWinner) marks.append(badge('带宽选', 'good'));
    if (group.id === namedWinner) marks.append(badge('点名选', 'good'));
    const eligibility = element('td');
    eligibility.append(badge(group.eligible ? '可接管' : '低于门槛', group.eligible ? 'good' : 'bad'));
    const cells = [
      group.rank, group.id, `${group.members} / ${result.context.min_links}`, group.capacity,
      eligibility, group.bandwidth.score, group.bandwidth.binding_scenario,
      `${group.named.score}/${group.named.total}`, marks,
    ];
    cells.forEach((value, index) => {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? '—';
      if (index >= 2 && index <= 7 && typeof value === 'number') cell.className = 'num';
      if (index === 1) cell.className = 'code';
    });
  }
  grid.append(tableNode);
  return grid;
}

function chip(text, tone) {
  return element('span', text, `cm-chip ${tone}`);
}

function renderGroupDetail(result) {
  const group = result.groups.find((item) => item.id === state.groupId) || result.groups[0];
  const detail = element('div', null, 'cm-detail');
  detail.id = 'cm-detail';
  const head = element('div', null, 'cm-detail-head');
  head.append(element('h3', `候选组明细 · ${group.id}`));
  const marks = element('div', null, 'cm-detail-marks');
  marks.append(badge(`现有排序 #${group.rank}`, 'neutral'));
  marks.append(badge(`${group.members} 成员 · ${group.capacity} Mbps`, 'neutral'));
  marks.append(badge(group.eligible ? '达到成员门槛' : '低于成员门槛，不可接管', group.eligible ? 'good' : 'bad'));
  if (group.current) marks.append(badge('基线当前仍合格', 'good'));
  head.append(marks);
  detail.append(head);

  const pairs = table(['西端成员', '东端成员', '速率 Mbps'],
    group.member_ports.map((pair) => [`${pair.west}`, `${pair.east}`, pair.speed]));
  detail.append(element('h4', '双端成员（哈希按发送端端口名排序取桶）'));
  detail.append(pairs);

  const bwRows = group.bandwidth.per_scenario.map((sheet) => [
    sheet.scenario_id, sheet.title, sheet.critical_demand, sheet.critical_served,
    sheet.critical_failed_rate,
    sheet.scenario_id === group.bandwidth.binding_scenario ? '★ 保底绑定' : '',
  ]);
  detail.append(element('h4', '带宽承诺：每份负载下的关键流速率（最差一份即保底）'));
  detail.append(table(['负载标识', '标题', '关键需求', '通过速率', '失守速率', '说明'], bwRows));

  const namedRows = group.named.flows.map((flow) => {
    const chips = flow.appearances.map((appearance) => chip(
      `${appearance.scenario_id} · ${appearance.port ?? '无出口'} · ${appearance.pass ? '通过' : `失守+${appearance.excess}`}`,
      appearance.pass ? 'ok' : 'bad'));
    const conclusion = flow.appeared
      ? (flow.guaranteed ? badge('获承诺', 'good') : badge('未保住', 'bad'))
      : badge('未出现在任何负载', 'neutral');
    return [flow.id, flow.appearances.length, conclusion, chips];
  });
  detail.append(element('h4', '点名承诺：每条指定流在它出现的每份负载里都必须通过'));
  detail.append(table(['指定流', '出现负载数', '结论', '各负载判定（负载 · 出口 · 结果）'], namedRows));

  for (const projection of group.projections) {
    const block = element('div', null, 'cm-audit');
    block.id = `cm-audit-${projection.scenario_id}`;
    block.append(element('h4', `负载明细 · ${projection.title}（${projection.scenario_id}）`));
    const rows = projection.flows.map((verdict) => {
      const roles = [];
      if (result.commitment.critical.includes(verdict.id)) roles.push('带宽关键');
      if (result.commitment.named.includes(verdict.id)) roles.push('点名');
      if (!roles.length) roles.push('普通');
      const verdictBadge = verdict.port == null ? badge('受阻', 'bad')
        : verdict.pass ? badge('通过', 'good') : badge('失守', 'bad');
      const co = verdict.co_flows.map((item) => `${item.id}(${item.rate})`).join('、') || '—';
      return [
        verdict.id, roles.join('/'), `${sideNames[verdict.side]}（${verdict.side}）`,
        verdict.bucket == null ? '—' : verdict.bucket,
        verdict.port ? `${verdict.port} → ${verdict.peer}` : '无成员',
        verdict.rate, `${verdict.port_rate}/${verdict.capacity ?? '—'}`, verdict.excess,
        verdictBadge, co,
      ];
    });
    block.append(table(
      ['流', '角色', '发送方向', '桶', '出口 → 对端', '速率', '口负载/容量', '超额', '判定', '同口其他流 Mbps'],
      rows));
    detail.append(block);
  }
  return detail;
}

function drawResult(result) {
  const body = find('cm-result-body');
  body.replaceChildren(
    renderContext(result),
    renderContrast(result),
    renderChoices(result),
    renderCandidateTable(result),
    renderGroupDetail(result),
  );
}

// ---------------------------------------------------------------------------
// 提交与初始化
// ---------------------------------------------------------------------------

async function runAnalysis() {
  const ticket = ++state.ticket;
  const payload = readPayload();
  if (!payload.id) throw new Error('请先载入录制。');
  if (!payload.scenarios.length) throw new Error('请至少添加一份负载。');
  if (!payload.critical.length && !payload.named.length) {
    throw new Error('请至少填写一类承诺指定流（带宽关键流或点名流）。');
  }
  const result = await post('/api/commitment', payload);
  if (ticket !== state.ticket) return;
  state.result = result;
  state.groupId = result.contrast.overturn?.group_id || result.selection.bandwidth.group_id;
  find('cm-export').disabled = false;
  find('cm-download').disabled = false;
  drawResult(result);
  cmNotify(`计算完成：带宽承诺选 ${result.selection.bandwidth.group_id}；点名承诺选 ${result.selection.named.group_id}。`);
}

async function loadDemo() {
  if (!state.hooks.loadExampleCapture) throw new Error('示例加载入口不可用。');
  await state.hooks.loadExampleCapture('keyflow');
  const doc = await get('/examples/keyflow-choice.json');
  loadDocument(doc);
  await runAnalysis();
}

async function onImportFile(event) {
  const [file] = event.target.files;
  event.target.value = '';
  if (!file) return;
  const doc = JSON.parse(await file.text());
  if (doc.capture_example) await state.hooks.loadExampleCapture?.(doc.capture_example);
  loadDocument(doc);
  await runAnalysis();
}

async function exportCsv() {
  try {
    const response = await fetch('/api/commitment/export', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(readPayload()),
    });
    if (!response.ok) {
      let message = 'CSV 导出失败';
      try {
        const error = await response.json();
        message = error.error || message;
      } catch { /* 非 JSON 错误体 */ }
      throw new Error(message);
    }
    downloadBlob(await response.blob(), `关键流选组明细-${state.key.slice(0, 10)}.csv`);
    cmNotify('明细 CSV 已导出。');
  } catch (error) {
    cmNotify(error.message, true);
  }
}

function downloadJson() {
  if (!state.result) return;
  downloadBlob(new Blob([JSON.stringify(state.result, null, 2)], { type: 'application/json' }),
    `关键流选组证据-${state.key.slice(0, 10)}.json`);
}

export function mountCommitment(hooks = {}) {
  state.hooks = hooks;
  find('cm-form').addEventListener('submit', (event) => {
    event.preventDefault();
    runAnalysis().catch((error) => cmNotify(error.message, true));
  });
  find('cm-demo').addEventListener('click', () => {
    loadDemo().catch((error) => cmNotify(error.message, true));
  });
  find('cm-file').addEventListener('change', (event) => {
    onImportFile(event).catch((error) => cmNotify(error.message, true));
  });
  find('cm-add-window').addEventListener('click', () => find('cm-windows').append(windowRow()));
  find('cm-add-scenario').addEventListener('click', () => {
    state.scenarios.push(newScenario());
    renderScenarios();
    refreshDatalist();
  });
  find('cm-export').addEventListener('click', exportCsv);
  find('cm-download').addEventListener('click', downloadJson);
}

export function syncCommitment(key, record, ticks) {
  state.key = key;
  state.record = record;
  state.ticks = ticks || [];
  state.scenarios = [];
  state.result = null;
  state.groupId = null;
  state.ticket += 1;
  const tickSelect = find('cm-tick');
  const previous = tickSelect.value || '0';
  tickSelect.replaceChildren(...state.ticks.map((tickRow) => {
    const option = element('option', `第 ${tickRow.tick} 秒`);
    option.value = String(tickRow.tick);
    return option;
  }));
  if ([...tickSelect.options].some((option) => option.value === previous)) tickSelect.value = previous;
  else if (tickSelect.options.length) tickSelect.value = tickSelect.options[0].value;
  find('cm-min').value = record.min_links;
  find('cm-hash-west').value = record.hash.west;
  find('cm-hash-east').value = record.hash.east;
  find('cm-critical').value = '';
  find('cm-named').value = '';
  find('cm-target').value = '';
  find('cm-windows').replaceChildren();
  find('cm-scenarios').replaceChildren();
  find('cm-flow-options').replaceChildren(...record.flows.map((flow) => element('option', flow.id)));
  find('cm-export').disabled = true;
  find('cm-download').disabled = true;
  find('cm-result-body').replaceChildren(note('已切换录制，承诺清单与负载已重置；可装入「分歧示例」或重新填写。'));
  cmNotify('');
}
