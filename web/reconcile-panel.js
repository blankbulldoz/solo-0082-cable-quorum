import { get, post } from './api.js';
import { element, find, note, table } from './dom.js';
import { badge, sideNames } from './labels.js';

const state = { key: null, record: null, result: null };

const fmt = (value) => (value === null || value === undefined ? '—' : Number(value).toLocaleString('zh-CN'));

function rangeText(range) {
  if (!range) return '—';
  return range.low === range.high ? fmt(range.low) : `${fmt(range.low)} ~ ${fmt(range.high)}`;
}

const ISSUE_LABELS = {
  reset: ['采集代变化', 'bad'],
  decreased: ['同代计数下降', 'bad'],
  cap_conflict: ['样本超速率上限', 'bad'],
  missing_anchor: ['缺样·覆盖不足', 'bad'],
  missing_samples: ['无计数采样', 'bad'],
  pair_replaced: ['配对更换', 'bad'],
  unseen: ['未见观测', 'bad'],
  down: ['载波中断', 'bad'],
  waiting: ['本端待就绪', 'warn'],
  peer_unknown: ['对端未确认', 'bad'],
  peer_down: ['对端载波中断', 'bad'],
  peer_waiting: ['对端待就绪', 'warn'],
  peer_mismatch: ['对端未互指', 'bad'],
  key_mismatch: ['聚合键冲突', 'bad'],
  speed_mismatch: ['速率不一致', 'bad'],
  evidence_incomplete: ['证据不完整', 'bad'],
};

const RULE_LABELS = {
  segment_must_exceed: '某段差值下界已超过本段容差（可直接指认）',
  whole_exceeds_tolerance_sum: '整段差值下界 > 两段容差之和（加和必然）',
  not_certified: '现有区间界不能证明必有一段超差',
  evidence_incomplete: '证据不完整，未作判定',
};

function issueBadge(code) {
  const [text, tone] = ISSUE_LABELS[code] ?? [code, 'neutral'];
  return badge(text, tone);
}

function windowStatusBadge(status) {
  const map = { measured: ['可计算', 'good'], reset: ['采集代变化', 'bad'],
    decreased: ['同代下降', 'bad'], cap_conflict: ['超上限冲突', 'bad'] };
  const [text, tone] = map[status] ?? [status, 'neutral'];
  return badge(text, tone);
}

function fillPortSelect(id, ports) {
  const select = find(id);
  select.replaceChildren(...ports.map((port) => element('option', port.port)));
}

export function setReconcileRecord(key, record) {
  state.key = key;
  state.record = record;
  state.result = null;
  fillPortSelect('rec-west', record.ports.filter((port) => port.side === 'west'));
  fillPortSelect('rec-east', record.ports.filter((port) => port.side === 'east'));
  find('rec-direction').value = 'west';
  find('rec-start').value = 0;
  find('rec-end').value = record.horizon;
  find('rec-cut').value = '';
  find('rec-tol-left').value = '';
  find('rec-tol-right').value = '';
  find('reconcile-sign').disabled = true;
  find('rec-sign-state').textContent = '';
  find('reconcile-result').replaceChildren(
    note('选择端口对、发送方向与待核验时段后计算；切点与分段容差用于判断“必有一段超差”和能否指认具体段。'));
  refreshAttestations();
}

function readRequest() {
  const optionalInt = (id) => {
    const raw = find(id).value.trim();
    if (raw === '') return null;
    const value = Number(raw);
    return Number.isInteger(value) ? value : NaN;
  };
  const request = {
    id: state.key,
    west: find('rec-west').value,
    east: find('rec-east').value,
    direction: find('rec-direction').value,
    start: find('rec-start').valueAsNumber,
    end: find('rec-end').valueAsNumber,
  };
  const cut = optionalInt('rec-cut');
  if (cut !== null && !Number.isNaN(cut)) request.cut = cut;
  const tolerance = {};
  const left = optionalInt('rec-tol-left');
  const right = optionalInt('rec-tol-right');
  if (Number.isInteger(left)) tolerance.left_bytes = left;
  if (Number.isInteger(right)) tolerance.right_bytes = right;
  if (Object.keys(tolerance).length) request.tolerance = tolerance;
  return request;
}

function drawError(message) {
  const root = find('reconcile-result');
  root.replaceChildren();
  const banner = element('div', null, 'rec-banner');
  banner.append(badge('请求被拒绝', 'bad'), element('p', message));
  root.append(banner);
}

function wholeCard(result) {
  const card = element('div', null, 'rec-card');
  card.append(element('h3', `整段发送−接收 · [${result.query.start}, ${result.query.end}) 秒`));
  const difference = result.whole.difference;
  const range = element('div', null, 'rec-range');
  range.textContent = difference
    ? (difference.low === difference.high
      ? `= ${fmt(difference.low)} 字节`
      : `[${fmt(difference.low)} , ${fmt(difference.high)}] 字节`)
    : '差值无法确定';
  card.append(range);
  const kv = element('div', null, 'rec-kv');
  kv.append(element('div', null, `发送总量（${result.direction_label.split('→')[0].trim()}）：${rangeText(result.whole.sender_bytes)} 字节`));
  kv.append(element('div', null, `接收总量：${rangeText(result.whole.receiver_bytes)} 字节`));
  if (difference && difference.low_mbps !== null) {
    kv.append(element('div', null, `差值速率折算：${difference.low_mbps} ~ ${difference.high_mbps} Mbps`));
  }
  const speed = result.pair.speed_mbps ?? (result.pair.speed_set || []).join('/');
  kv.append(element('div', null, `方向速率上限：${speed} Mbps（${fmt(result.cap.sender_cap_bps)} 字节/秒）`));
  card.append(kv);
  return card;
}

function cutCard(result) {
  const card = element('div', null, 'rec-card');
  card.append(element('h3', result.cut ? `告警切点 · 第 ${result.cut.cut} 秒` : '切点结论'));
  if (!result.cut) {
    card.append(element('p', null, '未填写告警切点，仅给出整段差值可能范围。'));
    return card;
  }
  const verdict = result.cut.disjunction;
  const tone = verdict.guaranteed === true ? 'good' : verdict.guaranteed === false ? 'neutral' : 'warn';
  const text = verdict.guaranteed === true ? '两侧必有一段超差'
    : verdict.guaranteed === false ? '可存在两段均不超差' : '不能证明必有一段超差';
  const head = element('div', null, 'rec-banner');
  head.append(badge(text, tone));
  card.append(head);
  card.append(element('p', verdict.explanation, 'rec-verdict-text'));
  card.append(element('div', `依据：${RULE_LABELS[verdict.rule] ?? verdict.rule}`, 'rec-rule'));
  return card;
}

function attributionCard(result) {
  const card = element('div', null, 'rec-card');
  card.append(element('h3', '指认某一段必超（与上项结论分开）'));
  if (!result.cut) {
    card.append(element('p', null, '填写切点和两段容差后，判断能否把告警追到具体段。'));
    return card;
  }
  const attribution = result.cut.attribution;
  const identified = attribution.status === 'identified';
  const tone = identified ? 'bad' : attribution.status === 'cannot_identify' ? 'warn' : 'neutral';
  let text = '未判定';
  if (identified) text = attribution.segment === 'both' ? '左右两段均可指认必超' : `可指认：${attribution.segment === 'left' ? '左段' : '右段'}必超`;
  else if (attribution.status === 'cannot_identify') text = '无法指认是哪一段';
  const head = element('div', null, 'rec-banner');
  head.append(badge(text, tone));
  card.append(head);
  card.append(element('p', attribution.explanation, 'rec-verdict-text'));
  return card;
}

function segmentTable(cut) {
  const wrap = element('div', null, 'rec-segments table-scroll');
  const rows = cut.segments.map((seg) => {
    const diff = seg.difference;
    return [
      `${seg.id === 'left' ? '左段' : '右段'} [${seg.start}, ${seg.end})`,
      `${seg.start}–${seg.end}（${seg.duration}s）`,
      diff ? fmt(diff.low) : '—',
      diff ? fmt(diff.high) : '—',
      seg.tolerance_bytes === null ? '未提供' : fmt(seg.tolerance_bytes),
      seg.tolerance_bytes === null ? '—' : (seg.must_exceed ? badge('必超', 'yes') : badge('否', 'no')),
      seg.tolerance_bytes === null ? '—' : (seg.may_exceed ? badge('可能超', 'maybe') : badge('否', 'no')),
    ];
  });
  wrap.append(table(['切点区段', '区间', '差值下界（字节）', '差值上界（字节）', '段容差（字节）', '必超', '可能超'], rows));
  return wrap;
}

function boundText(bounds) {
  return bounds ? `${fmt(bounds.low)} ~ ${fmt(bounds.high)}` : '—';
}

function windowEvidence(result) {
  const ends = element('div', null, 'rec-ends');
  for (const end of [result.ends.sender, result.ends.receiver]) {
    const block = element('div', null, 'rec-end');
    const head = element('div', null, 'rec-end-head');
    const role = end.role === 'sender' ? '发送端' : '接收端';
    head.append(element('strong', `${role} · ${sideNames[end.side]} ${end.port}`));
    head.append(element('span', end.metric === 'tx' ? 'TX 累计字节' : 'RX 累计字节', 'muted'));
    head.append(badge(end.covered ? '窗口有效且覆盖' : '证据有问题', end.covered ? 'good' : 'bad'));
    block.append(head);
    const scroll = element('div', null, 'table-scroll rec-window-table');
    const rows = end.windows.map((w) => [
      `[${w.start}, ${w.end})`,
      windowStatusBadge(w.status),
      w.delta_bytes === null ? '—（换代）' : fmt(w.delta_bytes),
      w.implied_mbps === null ? '—' : w.implied_mbps,
      w.cap_mbps === null ? '—' : w.cap_mbps,
      boundText(w.bounds?.left),
      boundText(w.bounds?.right),
      boundText(w.bounds?.whole),
    ]);
    scroll.append(table(['自然窗口（秒）', '状态', '窗口总量（字节）', '实测均速 Mbps', '上限 Mbps', '左段分摊界', '右段分摊界', '整段界'], rows));
    block.append(scroll);
    ends.append(block);
  }
  return ends;
}

function issuesBlock(issues) {
  const wrap = element('div', null, 'rec-issues-wrap');
  wrap.append(element('h3', `问题、影响范围与原始样本（${issues.length}）`));
  const list = element('div', null, 'rec-issues');
  for (const issue of issues) {
    const card = element('div', null, `rec-issue${issue.code === 'waiting' || issue.code === 'peer_waiting' ? ' warn' : ''}`);
    const head = element('div', null, 'rec-issue-head');
    head.append(issueBadge(issue.code), element('strong', issue.message));
    card.append(head);
    const scopeParts = [];
    if (issue.scope) {
      scopeParts.push(`影响范围 [${issue.scope.start}, ${issue.scope.end}) 秒`);
      if (issue.scope.window) scopeParts.push(`自然窗口 [${issue.scope.window[0]}, ${issue.scope.window[1]})`);
    }
    if (issue.port) scopeParts.push(`${issue.side ? sideNames[issue.side] + ' ' : ''}${issue.port}`);
    if (scopeParts.length) card.append(element('div', scopeParts.join(' · '), 'rec-issue-scope'));
    if (issue.samples && issue.samples.length) {
      const details = element('details');
      details.append(element('summary', `原始样本 / 观测（${issue.samples.length} 条，点击展开）`));
      details.append(element('pre', JSON.stringify(issue.samples, null, 2), 'rec-raw'));
      card.append(details);
    }
    list.append(card);
  }
  wrap.append(list);
  return wrap;
}

export function drawResult(result) {
  const root = find('reconcile-result');
  root.replaceChildren();
  const banner = element('div', null, 'rec-banner');
  banner.append(badge(result.signable ? '可随工单签署' : '不可签署', result.signable ? 'good' : 'bad'));
  banner.append(element('p', result.signable
    ? '所选方向的端口配对在核验区间连续确认，自然窗口同代有效且证据完整覆盖；下列范围与切点结论可作为工单差值证据签署。'
    : '签署条件未满足：配对连续性、自然窗口有效性或证据覆盖存在问题；请按下方影响范围与原始样本追查。'));
  root.append(banner);
  const cards = element('div', null, 'rec-cards');
  cards.append(wholeCard(result), cutCard(result), attributionCard(result));
  root.append(cards);
  if (result.cut) root.append(segmentTable(result.cut));
  root.append(windowEvidence(result));
  if (result.issues.length) root.append(issuesBlock(result.issues));
}

async function compute() {
  if (!state.key) {
    drawError('请先载入录制。');
    return null;
  }
  const request = readRequest();
  find('reconcile-sign').disabled = true;
  find('rec-sign-state').textContent = '正在复算…';
  try {
    const result = await post('/api/reconcile', request);
    state.result = result;
    drawResult(result);
    find('reconcile-sign').disabled = !result.signable;
    find('rec-sign-state').textContent = result.signable
      ? '证据满足签署条件，可签署并存入交接件。'
      : '证据不可签署，请先处理问题。';
    return result;
  } catch (error) {
    state.result = null;
    drawError(error.message || '核验请求未完成');
    find('reconcile-sign').disabled = true;
    find('rec-sign-state').textContent = '';
    return null;
  }
}

async function sign() {
  if (!state.key) return;
  try {
    const attestation = await post('/api/reconcile-sign', readRequest());
    find('rec-sign-state').textContent = `已签署 ${attestation.id.slice(0, 20)}…（重复签署得到同一标识）`;
    await refreshAttestations();
  } catch (error) {
    find('rec-sign-state').textContent = `签署被拒绝：${error.message || '证据不满足条件'}`;
  }
}

async function refreshAttestations() {
  const box = find('reconcile-attestations');
  if (!state.key) {
    box.replaceChildren();
    return;
  }
  try {
    const rows = await get('/api/reconciliations');
    const details = await Promise.all(rows.map((row) => get(`/api/reconciliations/${row.id}`).catch(() => null)));
    const mine = details.filter((item) => item && item.capture_id === state.key);
    box.replaceChildren();
    if (!mine.length) return;
    box.append(element('h3', `本录制的差值核验签署件（${mine.length}）`));
    for (const item of mine) {
      const request = item.request ?? {};
      const labelText = `第 ${request.start ?? '?'}–${request.end ?? '?'} 秒${request.cut ? ` · 切点 ${request.cut}` : ''} · ${item.id.slice(0, 16)}`;
      const row = element('div', null, 'rec-attestation-row');
      const label = element('div', labelText);
      label.append(element('small', item.id));
      const link = element('a', '下载签署 JSON', 'button');
      link.href = `/api/reconciliations/${item.id}`;
      link.download = `cable-quorum-reconcile-${item.id.slice(0, 12)}.json`;
      row.append(label, link);
      box.append(row);
    }
  } catch {
    box.replaceChildren();
  }
}

export async function applyReconcileRequest(request) {
  if (request.west) find('rec-west').value = request.west;
  if (request.east) find('rec-east').value = request.east;
  if (request.direction) find('rec-direction').value = request.direction;
  if (Number.isInteger(request.start)) find('rec-start').value = request.start;
  if (Number.isInteger(request.end)) find('rec-end').value = request.end;
  find('rec-cut').value = Number.isInteger(request.cut) ? request.cut : '';
  find('rec-tol-left').value = request.tolerance?.left_bytes ?? '';
  find('rec-tol-right').value = request.tolerance?.right_bytes ?? '';
  return compute();
}

find('reconcile-form').addEventListener('submit', (event) => {
  event.preventDefault();
  compute();
});
find('reconcile-sign').addEventListener('click', () => {
  sign();
});
find('reconcile-form').addEventListener('input', () => {
  if (state.result) {
    find('reconcile-sign').disabled = true;
    find('rec-sign-state').textContent = '参数已修改，请重新计算。';
  }
});
find('reconcile-form').addEventListener('change', () => {
  if (state.result) {
    find('reconcile-sign').disabled = true;
    find('rec-sign-state').textContent = '参数已修改，请重新计算。';
  }
});
