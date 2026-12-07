import { captureView, get, post, upload } from './api.js';
import { drawComparison } from './comparison-panel.js';
import { drawCounters } from './counter-panel.js';
import {
  drawCutoverResult, fillCutoverPlan, populateCutover, readCutoverRequest,
} from './cutover-panel.js';
import { element, find, note } from './dom.js';
import { updateReceipts } from './handoff.js';
import { drawLoads } from './load-panel.js';
import { addWindow, populatePlan, readPlan } from './plan-editor.js';
import { drawTimeline } from './timeline.js';
import { drawPorts } from './topology.js';

const state = { key: null, record: null, ticks: [], tick: null, trial: null, open: 0, seek: 0, edit: 0 };

function notice(message, isError = false) {
  const target = find('notice');
  target.textContent = message;
  target.hidden = !message;
  target.toggleAttribute('data-error', isError);
}

function action(job) {
  return async (event) => {
    try {
      await job(event);
    } catch (error) {
      notice(error.message, true);
    }
  };
}

async function selectTick(tick, reveal = false) {
  if (!state.key) return;
  const ticket = ++state.seek;
  const frame = await get(captureView('frame', state.key, tick));
  if (ticket !== state.seek) return;
  state.tick = tick;
  drawTimeline(state.ticks, tick, (next) => action(() => selectTick(next))(), reveal);
  drawPorts(state.record, frame);
  drawLoads(frame);
  drawCounters(frame.counters);
}

async function refreshCaptures() {
  const records = await get('/api/captures');
  const options = records.map((record) => {
    const node = element('option', record.title);
    node.value = record.id;
    return node;
  });
  const empty = element('option', '选择已保存录制');
  empty.value = '';
  find('captures').replaceChildren(empty, ...options);
  find('captures').value = state.key || '';
}

function invalidateTrial() {
  state.edit += 1;
  state.trial = null;
  find('seal').disabled = true;
  find('trial-result').replaceChildren(note('填写候选后计算，逐个边界查看对照。'));
}

async function openCapture(key) {
  const opening = ++state.open;
  state.seek += 1;
  const [record, ticks] = await Promise.all([get(`/api/captures/${key}`), get(captureView('timeline', key))]);
  if (opening !== state.open) return;
  Object.assign(state, { key, record, ticks });
  find('record-title').textContent = record.title;
  find('record-subtitle').textContent = `${record.ports.length} 个端口 · ${record.flows.length} 条方向流 · 第 0–${record.horizon} 秒`;
  find('csv-link').href = captureView('export', key);
  find('csv-link').hidden = false;
  find('captures').value = key;
  invalidateTrial();
  populatePlan(record);
  populateCutover(record, ticks);
  await selectTick(ticks[0].tick);
}

function requireRecord() {
  if (!state.record) throw new Error('请先载入录制。');
  return state.record;
}

function pane(id) {
  for (const button of document.querySelectorAll('[data-pane]')) {
    const active = button.dataset.pane === id;
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
    find(button.dataset.pane).hidden = !active;
  }
}

for (const button of document.querySelectorAll('[data-pane]')) {
  button.addEventListener('click', action(async () => {
    pane(button.dataset.pane);
    if (button.dataset.pane === 'handoff') await updateReceipts();
  }));
}

find('demo').addEventListener('click', action(async () => {
  const example = await fetch('/examples/yard.json');
  if (!example.ok) throw new Error('演示录制无法读取。');
  const result = await upload('/api/captures', await example.blob());
  await refreshCaptures();
  await openCapture(result.id);
  pane('overview');
  notice('演示录制已载入。');
}));

find('capture-file').addEventListener('change', action(async (event) => {
  const [file] = event.target.files;
  event.target.value = '';
  if (!file) return;
  const result = await upload('/api/captures', file);
  await refreshCaptures();
  await openCapture(result.id);
  pane('overview');
  notice('录制已导入。');
}));

find('captures').addEventListener('change', action(async (event) => {
  if (!event.target.value) {
    event.target.value = state.key || '';
    return;
  }
  await openCapture(event.target.value);
  notice('已打开录制。');
}));

for (const [id, step] of [['prev', -1], ['next', 1]]) {
  find(id).addEventListener('click', action(() => {
    const index = state.ticks.findIndex((row) => row.tick === state.tick);
    const adjacent = state.ticks[index + step];
    if (adjacent) return selectTick(adjacent.tick, true);
  }));
}

find('trial-form').addEventListener('input', invalidateTrial);
find('add-window').addEventListener('click', action(() => {
  addWindow(requireRecord());
  invalidateTrial();
}));
find('sample-plan').addEventListener('click', action(async () => {
  requireRecord();
  const key = state.key;
  const raw = await get('/examples/outage.json');
  if (key !== state.key) return;
  if (raw.disabled.some((window) => window.end > state.record.horizon ||
      !state.record.ports.some((port) => port.side === window.side && port.port === window.port))) {
    throw new Error('演示候选对应北堤接入架录制。');
  }
  populatePlan(state.record, raw);
  invalidateTrial();
}));
find('trial-form').addEventListener('submit', action(async (event) => {
  event.preventDefault();
  requireRecord();
  const ticket = ++state.edit;
  const trial = { id: state.key, plan: readPlan() };
  const result = await post('/api/compare', trial);
  if (ticket !== state.edit) return;
  state.trial = trial;
  drawComparison(result);
  find('seal').disabled = false;
  notice('候选试算完成。');
}));
find('seal').addEventListener('click', action(async () => {
  if (!state.trial) return;
  await post('/api/seal', state.trial);
  await updateReceipts();
  pane('handoff');
  notice('试算交接件已封存。');
}));

async function runCutover() {
  requireRecord();
  const request = { id: state.key, ...readCutoverRequest() };
  if (!request.key_flows.length) throw new Error('请至少勾选一条必须继续承载的关键流。');
  const result = await post('/api/cutover', request);
  drawCutoverResult(result);
  return result;
}

function announceCutover(result) {
  notice(result.feasible
    ? `顺序规划完成：最优顺序累计换口 ${result.best.cost} 次。`
    : '该计划不存在全程安全的合规顺序，已给出封死状态分类。', !result.feasible);
}

async function loadCutoverDemo(captureName, planName, label) {
  const captureResponse = await fetch(`/examples/${captureName}.json`);
  if (!captureResponse.ok) throw new Error('演示录制无法读取。');
  const imported = await upload('/api/captures', await captureResponse.blob());
  await refreshCaptures();
  await openCapture(imported.id);
  const plan = await get(`/examples/${planName}.json`);
  if (state.key !== imported.id) return;
  fillCutoverPlan(state.record, plan);
  pane('cutover');
  const result = await runCutover();
  notice(`${label}已载入并完成试算：${result.feasible
    ? `最优顺序累计换口 ${result.best.cost} 次。`
    : '所有合规顺序均无法安全完成，分类见结果区。'}`, !result.feasible);
}

find('cutover-demo-key').addEventListener('click', action(() =>
  loadCutoverDemo('cutover-key', 'cutover-key-plan', '双端键切换对照演示')));
find('cutover-demo-deadlock').addEventListener('click', action(() =>
  loadCutoverDemo('cutover-deadlock', 'cutover-deadlock-plan', '全序不可行演示')));

find('cutover-form').addEventListener('submit', action(async (event) => {
  event.preventDefault();
  announceCutover(await runCutover());
}));
find('receipt-file').addEventListener('change', action(async (event) => {
  const [file] = event.target.files;
  event.target.value = '';
  if (!file) return;
  const verified = await upload('/api/verify', file);
  await refreshCaptures();
  await updateReceipts();
  await openCapture(verified.capture_id);
  notice('交接件复算一致，已打开关联录制。');
}));

action(refreshCaptures)();
