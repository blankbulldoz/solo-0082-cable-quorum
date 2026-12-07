import { get, post } from './api.js';
import { element, find, table } from './dom.js';
import { badge, sideNames } from './labels.js';

const MODES = ['l2', 'l3', 'l4'];
const MISSING_PORT = '__MISSING__';
const state = { record: null, rows: [] };

function notice(message, isError = false) {
  const target = find('attr-notice');
  target.textContent = message;
  target.hidden = !message;
  target.toggleAttribute('data-error', isError);
}

function captureOptions(record) {
  return {
    flows: record ? record.flows : [],
    ports: record ? record.ports : [],
  };
}

function renderEvidenceRows() {
  const host = find('attr-evidence-rows');
  host.replaceChildren();
  if (!state.rows.length) {
    host.append(element('p', '尚未添加记录；点“添加一条”或载入换组演示任务。', 'muted attr-hint'));
    return;
  }
  const { flows, ports } = captureOptions(state.record);
  state.rows.forEach((draft, index) => {
    const card = element('div', null, 'ev-draft');
    const grid = element('div', null, 'ev-draft-grid');

    const tick = element('input');
    tick.type = 'number';
    tick.min = '0';
    tick.max = String(state.record ? state.record.horizon : 86400);
    tick.value = String(draft.tick ?? 0);
    tick.setAttribute('aria-label', '录入时刻');
    tick.addEventListener('input', () => { draft.tick = tick.value === '' ? null : Number(tick.value); });

    const side = element('select');
    side.setAttribute('aria-label', '发送端');
    for (const value of ['west', 'east']) {
      const option = element('option', sideNames[value]);
      option.value = value;
      side.append(option);
    }
    side.value = draft.side;
    side.addEventListener('change', () => {
      draft.side = side.value;
      draft.flow = flows.find((f) => f.side === draft.side)?.id || '';
      draft.port = ports.some((p) => p.side === draft.side && p.port === draft.port)
        ? draft.port : (ports.find((p) => p.side === draft.side)?.port || MISSING_PORT);
      renderEvidenceRows();
    });

    const flow = element('select');
    flow.setAttribute('aria-label', '流');
    const sideFlows = flows.filter((f) => f.side === draft.side);
    if (!sideFlows.length) flow.append(element('option', '先选择录制', '', ));
    for (const f of sideFlows) {
      const option = element('option', `${f.id}（[${f.start},${f.end}) ${f.rate}Mbps）`);
      option.value = f.id;
      flow.append(option);
    }
    flow.value = draft.flow || sideFlows[0]?.id || '';
    draft.flow = flow.value;
    flow.addEventListener('change', () => { draft.flow = flow.value; });

    const del = element('button', '删除', 'ev-del');
    del.type = 'button';
    del.addEventListener('click', () => {
      state.rows.splice(index, 1);
      renderEvidenceRows();
    });

    grid.append(tick, side, flow, del);

    const portRow = element('div', null, 'ev-port-row');
    const port = element('select');
    port.setAttribute('aria-label', '实见出口');
    const missingOpt = element('option', '缺测：本条未带回出口');
    missingOpt.value = MISSING_PORT;
    port.append(missingOpt);
    for (const p of ports.filter((p) => p.side === draft.side)) {
      const option = element('option', `${p.port}（${sideNames[p.side]}登记端口）`);
      option.value = p.port;
      port.append(option);
    }
    port.value = draft.port ?? MISSING_PORT;
    draft.port = port.value;
    port.addEventListener('change', () => { draft.port = port.value; });
    portRow.append(port);
    const portHint = element('span', '实见出口', 'muted');
    portHint.style.fontSize = '11px';
    portRow.append(portHint);

    card.append(grid, portRow);
    host.append(card);
  });
}

function collectPayload() {
  const evidence = state.rows.map((draft, i) => {
    if (!Number.isInteger(draft.tick)) throw new Error(`第 ${i + 1} 条记录的时刻应为整数秒`);
    if (!draft.flow) throw new Error(`第 ${i + 1} 条记录缺少流`);
    return {
      id: `ui-e${i + 1}`, tick: draft.tick, side: draft.side, flow: draft.flow,
      port: draft.port === MISSING_PORT ? null : draft.port,
    };
  });
  const menuText = find('attr-menu').value.trim();
  let menu = [];
  if (menuText) {
    try {
      menu = JSON.parse(menuText);
    } catch {
      throw new Error('可采点菜单不是合法 JSON 数组');
    }
    if (!Array.isArray(menu)) throw new Error('可采点菜单应为 JSON 数组');
  }
  const finalSlot = find('attr-final-slot').value.trim();
  const campaign = finalSlot ? { final_slot: finalSlot } : undefined;
  const captureId = find('attr-capture').value;
  if (captureId) return { id: captureId, evidence, menu, campaign };
  if (state.record) return { capture: state.record, evidence, menu, campaign };
  throw new Error('请先选择已保存录制，或载入换组演示任务。');
}

async function runAnalysis(payload) {
  const result = await post('/api/attribution', payload);
  drawReport(result);
  notice(`核验完成：${result.evidence_summary.explained} 条可解释、${result.evidence_summary.conflict} 条矛盾、`
    + `残余 ${result.residual_count} 种两端组合；报告指纹 ${result.fingerprint.slice(0, 12)}。`);
  return result;
}

async function refreshCaptureSelect(selectId = null) {
  const records = await get('/api/captures');
  const sel = find('attr-capture');
  const previous = selectId || sel.value;
  sel.replaceChildren(element('option', '选择已保存录制…'));
  for (const record of records) {
    const option = element('option', record.title);
    option.value = record.id;
    sel.append(option);
  }
  if (previous && records.some((r) => r.id === previous)) sel.value = previous;
}

function verdictBadge(row) {
  if (row.verdict === 'explained') return badge('可解释', 'good');
  if (row.verdict === 'missing') return badge('缺测', 'neutral');
  const labels = {
    flow_inactive: '矛盾·流不活动', group_no_group: '矛盾·无可选组',
    group_below_min: '矛盾·低于门槛', egress_not_member: '矛盾·出口不在获选组',
    no_mode_explains: '矛盾·三模式均不解释',
  };
  return badge(labels[row.reason] || '矛盾', 'bad');
}

function summaryCard(r) {
  const card = element('section', null, 'surface attr-summary');
  const left = element('div');
  left.append(element('h2', '离线核验结论'));
  left.append(element('p', `录制 ${r.capture_title}`, 'muted'));
  left.append(element('p', `录制指纹 ${r.capture_id.slice(0, 16)}… ｜ 报告指纹 ${r.fingerprint.slice(0, 16)}…`, 'attr-fp'));
  const badges = element('div', null, 'attr-badges');
  badges.append(badge(r.consistent ? '可信记录与录制状态一致' : `存在 ${r.evidence_summary.conflict} 条矛盾`,
    r.consistent ? 'good' : 'bad'));
  badges.append(badge(`两端候选组合 ${r.residual_count}/9`, r.residual_count === 1 ? 'good' : 'neutral'));
  if (r.evidence_summary.missing) badges.append(badge(`缺测 ${r.evidence_summary.missing} 条`, 'neutral'));
  if (r.evidence_summary.indistinguishable_records) {
    badges.append(badge(`${r.evidence_summary.indistinguishable_records} 条记录分不开模式`, 'warn'));
  }
  card.append(left, badges);
  return card;
}

function sideCard(r, side) {
  const info = r.side_candidates[side];
  const card = element('div', null, 'attr-side-card');
  const head = element('h3', `${sideNames[side]}发送端`);
  const claimedText = { confirmed: '抄录模式已唯一确认', still_possible: '抄录模式仍在候选中', ruled_out: '抄录模式已被排除' }[info.claimed_state];
  head.append(badge(claimedText, info.claimed_state === 'confirmed' ? 'good' : info.claimed_state === 'ruled_out' ? 'bad' : 'warn'));
  card.append(head);
  const chips = element('div', null, 'mode-chips');
  for (const mode of MODES) {
    const alive = info.surviving.includes(mode);
    const chip = element('span', mode.toUpperCase(),
      `mode-chip ${alive ? 'alive' : 'dead'} ${info.claimed === mode ? 'claimed' : ''}`);
    chip.title = { l2: '二层键：源/目的 MAC', l3: '三层键：源/目的 IP', l4: '四层键：IP+协议+端口' }[mode];
    chips.append(chip);
  }
  card.append(chips);
  card.append(element('p',
    `残余：${info.surviving.map((m) => m.toUpperCase()).join('、') || '无'}；排除：${info.ruled_out.map((m) => m.toUpperCase()).join('、') || '无'}；交接抄录 ${info.claimed.toUpperCase()}`,
    'attr-claimed-line'));
  return card;
}

function matrixCard(r) {
  const card = element('section', null, 'surface');
  card.append(element('h2', '东西端模式组合候选矩阵'));
  card.append(element('p', '每个格子是“西端模式 × 东端模式”的一个原始组合；高亮为全部可信记录约束后的残余组合。', 'muted'));
  const wrap = element('div', null, 'matrix-wrap');
  const grid = element('table', null, 'attr-matrix');
  const thead = grid.createTHead().insertRow();
  thead.append(element('th', '西＼东'));
  for (const e of MODES) thead.append(element('th', e.toUpperCase()));
  const body = grid.createTBody();
  const map = new Map(r.candidate_matrix.map((c) => [`${c.west}+${c.east}`, c.survives]));
  for (const w of MODES) {
    const line = body.insertRow();
    line.append(element('th', w.toUpperCase()));
    for (const e of MODES) {
      const survives = map.get(`${w}+${e}`);
      const cell = element('td', `${w[0].toUpperCase()}${e[0].toUpperCase()}`, survives ? 'cell-yes' : 'cell-no');
      cell.title = `${w} + ${e}：${survives ? '残余候选' : '已被记录排除'}`;
      line.append(cell);
    }
  }
  wrap.append(grid);
  card.append(wrap);
  card.append(new sideGrid(r));
  return card;
}

function sideGrid(r) {
  const grid = element('div', null, 'attr-side-grid');
  grid.append(sideCard(r, 'west'), sideCard(r, 'east'));
  return grid;
}

function evidenceCard(r) {
  const card = element('section', null, 'surface');
  card.append(element('h2', '逐条记录：L2 / L3 / L4 能否解释与排除依据'));
  card.append(element('p', '判定分三类：可解释（含多模式同出口的“分不开”）、缺测、与当刻活动流或获选组矛盾。', 'muted'));
  for (const row of r.evidence) {
    const article = element('article', null, 'ev-card');
    article.dataset.verdict = row.verdict;
    const head = element('div', null, 'ev-head');
    head.append(element('code', `[${row.id}] t=${row.tick}s · ${sideNames[row.side]} · 流 ${row.flow} · 实见出口 ${row.observed ?? '（缺测）'}`));
    head.append(verdictBadge(row));
    if (row.verdict === 'explained' && row.separates) head.append(badge('模式之间分不开', 'warn'));
    if (row.verdict === 'conflict') head.append(badge('不得用于消去模式，需现场复核', 'bad'));
    article.append(head);
    article.append(element('p', row.title || '', 'ev-title'));
    if (row.group_id) {
      article.append(element('p',
        `当刻获选组 ${row.group_id}（状态 ${row.group_status}）；${row.side} 端有序成员：${(row.member_ports || []).join('、') || '无'}`,
        'muted attr-meta'));
    }
    if (row.modes && row.modes.length) {
      const rows = row.modes.map((m) => [
        element('strong', m.mode.toUpperCase()),
        m.bucket ?? '—',
        m.predicted_port ?? '—',
        m.matches ? element('span', '✓ 与实见一致', 'tag good') : element('span', '× 排除', 'tag bad'),
        m.exclusion || '该模式预测与实见一致',
      ]);
      article.append(table(['模式', '哈希桶位', '预测出口', '判定', '排除依据'], rows));
    }
    card.append(article);
  }
  return card;
}

function branchTable(branches, readingKey = 'readings') {
  const rows = branches.map((b) => {
    const readings = b[readingKey].map((x) => `${x.item}=${x.port}`).join('；');
    const conclusion = b.confirmed
      ? badge('当班唯一确认', 'good')
      : badge(`残余 ${b.size} 组合 · 留下班`, 'warn');
    return [readings, b.combo_keys.join('、'), String(b.size), conclusion];
  });
  const host = element('div', null, 'table-scroll branch-table');
  host.append(table(['读数', '收缩后的两端组合', '数量', '当班结论'], rows));
  return host;
}

function fixedCard(r) {
  const card = element('section', null, 'surface');
  card.append(element('h2', '交接方式 A · 下现场前排定两次采集（固定安排）'));
  card.append(element('p', '从值班菜单中选两个不同采集时段的点，一次排定；枚举两次读数的全部分支，按“最坏残余组合最少 → 更多原组合当班唯一确认 → 标识稳定破并”选优。', 'muted'));
  const fixed = r.fixed;
  if (!fixed.available) {
    card.append(element('p', fixed.reason || '菜单不足以排定两次采集。', 'muted'));
    return card;
  }
  const best = fixed.best;
  const actions = element('div', null, 'plan-actions');
  actions.textContent = `推荐顺序：${best.actions.map((a) => `${a.id}（t=${a.tick}s · ${sideNames[a.side]} · 流 ${a.flow} · 时段 ${a.slot}）`).join('  →  ')}`;
  card.append(actions);
  const metrics = element('div', null, 'metric-row');
  for (const [label, value] of [
    ['最坏残余组合', best.worst], ['当班可确认原组合', `${best.confirmed}/${best.base_count}`],
    ['联合读数分支', best.branches.length]]) {
    const metric = element('div', null, 'metric');
    metric.append(element('b', String(value)), document.createTextNode(label));
    metrics.append(metric);
  }
  card.append(metrics);
  card.append(element('h3', '每种联合读数的收缩结果'));
  card.append(branchTable(best.branches));
  const rankedRows = fixed.ranked.slice(0, 8).map((e) => [
    e.action_ids.join(' + '), String(e.worst), `${e.confirmed}/${e.base_count}`, e.slot_pair.join(' / '),
  ]);
  card.append(element('h3', '备选安排排序（前 8，同指标按标识稳定）'));
  card.append(table(['两个采集点', '最坏残余', '可确认', '时段对'], rankedRows));
  return card;
}

function adaptiveCard(r) {
  const card = element('section', null, 'surface');
  card.append(element('h2', '交接方式 B · 看完首条结果再决定最后一个采集时段（自适应）'));
  card.append(element('p', '先定首探点；每拿到一种首条读数，就在预留末时段的候选点中按同一规则选择接哪一侧，给出完整决策树与各分支收缩。', 'muted'));
  const adaptive = r.adaptive;
  if (!adaptive.available) {
    card.append(element('p', adaptive.reason || '无法构造自适应决策树。', 'muted'));
    return card;
  }
  const best = adaptive.best;
  const first = best.first;
  const head = element('div', null, 'plan-actions');
  head.textContent = `推荐首探：${first.id}（t=${first.tick}s · ${sideNames[first.side]} · 流 ${first.flow} · 时段 ${first.slot}）；预留末时段：${adaptive.campaign.final_slot || '不限'}`;
  card.append(head);
  const metrics = element('div', null, 'metric-row');
  for (const [label, value] of [
    ['整树最坏残余', best.metrics.worst], ['决策树当班可确认', `${best.metrics.confirmed}/${best.metrics.base_count}`]]) {
    const metric = element('div', null, 'metric');
    metric.append(element('b', String(value)), document.createTextNode(label));
    metrics.append(metric);
  }
  card.append(metrics);

  for (const node of best.policy) {
    const tree = element('div', null, `tree-node ${node.decision ? `flip-${node.decision.side}` : ''}`);
    const th = element('div', null, 'tree-head');
    th.append(badge(`首读 ${node.first_reading.item}=${node.first_reading.port}`, 'neutral'));
    th.append(element('code', `该读数对应 ${node.first_cell_modes.join('/').toUpperCase()} 模式格`));
    th.append(badge(`条件候选 ${node.conditional_count} 组合`, 'neutral'));
    tree.append(th);
    const decision = node.decision;
    if (decision) {
      tree.append(element('p',
        `末采集时段改接${sideNames[decision.side]}：${decision.item_id}（t=${decision.tick}s，流 ${decision.flow}）；`
        + `该分支最坏残余 ${node.worst_after_final}，当班可确认 ${node.confirmed_in_branch}。`, 'tree-decision'));
      const optionRows = node.options.map((o) => [
        o.item_id, sideNames[o.side], `t=${o.tick}`, o.flow, String(o.worst), `${o.confirmed}/${node.conditional_count}`,
        o.item_id === decision.item_id ? '← 选定' : '',
      ]);
      tree.append(table(['末探候选', '端', '时刻', '流', '最坏残余', '可确认', '选择'], optionRows));
    } else {
      tree.append(element('p', '该首读分支没有可用的末探点，全部候选留给下班。', 'tree-decision'));
    }
    if (node.branches && node.branches.length) tree.append(branchTable(node.branches));
    card.append(tree);
  }
  const firstRows = adaptive.ranked_first.map((e) => [
    e.first_id, String(e.metrics.worst), `${e.metrics.confirmed}/${e.metrics.base_count}`,
  ]);
  card.append(element('h3', '首探点排序（稳定破并）'));
  card.append(table(['首探点', '整树最坏残余', '当班可确认'], firstRows));
  return card;
}

function demoCard(r) {
  const demo = r.switch_demo;
  if (!demo || !demo.flips_side) return null;
  const card = element('section', null, 'demo-callout');
  card.append(element('h2', '换组前看不出差别，换组后才有区分机会 · 演示分支'));
  card.append(element('p',
    '演示录制在 t=20s 把获选组由 100:200（w01–w03/e01–e03）切到 110:210（w11–w13/e11–e13）：'
    + '换组前四条可信记录上 L2/L3/L4 全部撞同一出口；换组后首探点把西端模式分成 {l2,l3} 与 {l4} 两格，'
    + '而预留末时段 s-final 同时有西、东两个可接对象。', 'muted'));
  const grid = element('div', null, 'demo-grid');
  for (const branch of demo.branches) {
    const box = element('div', null, 'demo-branch');
    box.append(element('h3',
      `首读 ${branch.first_port}（${sideNames[branch.first_side]}）→ 末时段改接${sideNames[branch.final_side]} ${branch.final_item}`));
    box.append(element('p', `首读模式格：${branch.first_modes.map((m) => m.toUpperCase()).join(' / ')}；末探后最坏残余 ${branch.worst_after_final} 组合。`));
    const confirmed = branch.confirmed_combo_keys;
    box.append(element('p', confirmed.length
      ? `当班可确认的原组合：${confirmed.join('、')}（两端模式唯一锁定）。`
      : '该路径末探只继续锁定首探所在端，另一端仍有多个模式，完整两端组合无法在当班确认。', 'impact'));
    box.append(element('p', `仍有 ${branch.unresolved_branch_count} 个末读分支携带歧义，必须留给下一班补采。`, 'impact'));
    grid.append(box);
  }
  card.append(grid);
  card.append(element('p',
    '结论：首条读数不同，自适应策略会把同一个末采集时段从西端切到东端（或反向）；'
    + '切到已被首读锁定的一端时只能复核单端，切到仍有全候选的另一端才可能在当班锁定完整东西组合。',
    'muted attr-meta'));
  return card;
}

export function drawReport(r) {
  const root = find('attr-result');
  root.replaceChildren();
  const wrap = element('div', null, 'attr-report');
  for (const section of [summaryCard(r), matrixCard(r), evidenceCard(r), fixedCard(r), adaptiveCard(r), demoCard(r)]) {
    if (section) wrap.append(section);
  }
  root.append(wrap);
}

async function loadDemo() {
  try {
    notice('正在载入换组演示任务…');
    const task = await (await fetch('/examples/attribution-task.json')).json();
    state.record = task.capture;
    state.rows = task.evidence.map((e) => ({ tick: e.tick, side: e.side, flow: e.flow, port: e.port }));
    find('attr-menu').value = JSON.stringify(task.menu, null, 2);
    find('attr-final-slot').value = task.campaign?.final_slot || '';
    find('attr-capture').value = '';
    find('attr-capture-meta').textContent =
      `${task.capture.title} · ${task.capture.ports.length} 端口 · ${task.capture.flows.length} 流 · 0–${task.capture.horizon}s；抄录哈希 西${task.capture.hash.west}/东${task.capture.hash.east}`;
    renderEvidenceRows();
    const payload = collectPayload();
    const result = await runAnalysis(payload);
    await refreshCaptureSelect(result.capture_id);
    find('attr-capture').value = result.capture_id;
    notice('换组演示已载入并完成核验：注意自适应决策树中两条首读使末时段改接不同侧。');
  } catch (error) {
    notice(error.message || '演示任务载入失败', true);
  }
}

export function initAttribution() {
  find('attr-add-ev').addEventListener('click', () => {
    if (!state.record) {
      notice('请先选择已保存录制，或点击“载入换组演示任务”。', true);
      return;
    }
    const firstWest = state.record.flows.find((f) => f.side === 'west');
    const firstWestPort = state.record.ports.find((p) => p.side === 'west')?.port || MISSING_PORT;
    state.rows.push({ tick: Math.min(10, state.record.horizon), side: 'west', flow: firstWest?.id || '', port: firstWestPort });
    renderEvidenceRows();
  });
  find('attr-demo').addEventListener('click', loadDemo);
  find('attr-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    try {
      await runAnalysis(collectPayload());
    } catch (error) {
      notice(error.message || '核验失败', true);
    }
  });
  find('attr-capture').addEventListener('change', async (event) => {
    const id = event.target.value;
    if (!id) {
      state.record = null;
      find('attr-capture-meta').textContent = '也可以直接载入右侧演示任务（会自动导入录制）。';
      renderEvidenceRows();
      return;
    }
    try {
      const record = await get(`/api/captures/${id}`);
      state.record = record;
      find('attr-capture-meta').textContent =
        `${record.title} · ${record.ports.length} 端口 · ${record.flows.length} 流 · 0–${record.horizon}s；抄录哈希 西${record.hash.west}/东${record.hash.east}`;
      renderEvidenceRows();
    } catch (error) {
      notice(error.message || '录制读取失败', true);
    }
  });
  document.querySelector('[data-pane="attribution"]').addEventListener('click', () => {
    refreshCaptureSelect().catch((error) => notice(error.message, true));
  });
  renderEvidenceRows();
  refreshCaptureSelect().catch(() => {});
}
