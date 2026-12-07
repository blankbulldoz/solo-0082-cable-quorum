import { get, post } from './api.js';
import { element, find, table } from './dom.js';

const DEMO_URL = '/examples/approval-case.json';
const CRITERIA_TEXT = {
  protected_blocked: '关键流受阻',
  egress_overload: '方向出口过额',
};
const DISPOSITION_TEXT = {
  direct_approve: '直接放行',
  label_required: '查标签后放行',
  denied: '不予放行',
  approved: '按标签放行',
  rejected: '按标签否决',
};

const state = {
  doc: null,
  pristine: null,
  result: null,
  selectedKey: 'A+B',
  selectedRecord: 'WR-JIA',
  tick: 8,
  openKeys: new Set(['A+B']),
};

function status(message, isError = false) {
  const node = find('approval-status');
  if (!message) {
    node.hidden = true;
    node.textContent = '';
    return;
  }
  node.textContent = message;
  node.hidden = false;
  node.toggleAttribute('data-error', isError);
}

function intValue(input, fallback) {
  const value = Number.parseInt(input.value, 10);
  return Number.isInteger(value) ? value : fallback;
}

function portOptions(capture, side, selected) {
  const select = element('select');
  for (const port of capture.ports.filter((p) => p.side === side)) {
    const option = element('option', port.port);
    option.value = port.port;
    if (port.port === selected) option.selected = true;
    select.append(option);
  }
  return select;
}

function checkbox(checked, onChange) {
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.checked = !!checked;
  if (onChange) input.addEventListener('change', onChange);
  return input;
}

// ---------------------------------------------------------------------------
// 申请单编辑器
// ---------------------------------------------------------------------------

function renderEditor() {
  const body = find('approval-editor-body');
  body.replaceChildren();
  const { capture, application } = state.doc;
  find('approval-case-title').textContent = application.title || capture.title;

  // 时间窗与关键流
  const windowBlock = element('div', null, 'app-block');
  windowBlock.append(element('h3', '① 录制时间窗与必须保住的流'));
  const grid = element('div', null, 'app-field-grid two');
  const startField = element('label', null, 'app-field');
  startField.append('窗口起点（秒，含）');
  const startInput = document.createElement('input');
  startInput.type = 'number'; startInput.min = '0'; startInput.max = String(capture.horizon - 1);
  startInput.value = application.window.start; startInput.id = 'ap-win-start';
  startField.append(startInput);
  const endField = element('label', null, 'app-field');
  endField.append('窗口终点（秒，不含）');
  const endInput = document.createElement('input');
  endInput.type = 'number'; endInput.min = '1'; endInput.max = String(capture.horizon);
  endInput.value = application.window.end; endInput.id = 'ap-win-end';
  endField.append(endInput);
  grid.append(startField, endField);
  windowBlock.append(grid);
  const flowTitle = element('div', null, 'app-side-title');
  flowTitle.textContent = '必须保住的方向流（来自录制）';
  windowBlock.append(flowTitle);
  const flowMatrix = element('div', null, 'app-port-matrix');
  for (const flow of capture.flows) {
    const label = element('label');
    const box = checkbox(application.protected.includes(flow.id));
    box.dataset.protectedFlow = flow.id;
    label.append(box, `${flow.id} · ${flow.side === 'west' ? '西' : '东'} ${flow.rate}M [${flow.start},${flow.end})`);
    flowMatrix.append(label);
  }
  windowBlock.append(flowMatrix);
  body.append(windowBlock);

  // 供电域
  const domainBlock = element('div', null, 'app-block');
  const domainHead = element('h3', '② 供电域与覆盖端口（端口可重叠登记）');
  const addDomain = element('button', '＋ 添加供电域', 'text-button');
  addDomain.type = 'button'; addDomain.dataset.action = 'add-domain';
  domainHead.append(addDomain);
  domainBlock.append(domainHead);
  application.domains.forEach((domain, dIndex) => {
    const card = element('div', null, 'app-combo-row');
    card.dataset.domainCard = String(dIndex);
    const head = element('div', null, 'app-combo-head');
    const idField = element('label', null, 'app-field');
    idField.style.width = '110px';
    idField.append('域标识');
    const idInput = document.createElement('input');
    idInput.value = domain.id; idInput.className = 'ap-domain-id';
    idField.append(idInput);
    const nameField = element('label', null, 'app-field');
    nameField.style.flex = '1';
    nameField.append('名称');
    const nameInput = document.createElement('input');
    nameInput.value = domain.name; nameInput.className = 'ap-domain-name';
    nameField.append(nameInput);
    const labelField = element('label', null, 'app-field');
    labelField.style.width = '130px';
    labelField.append('现场标牌值');
    const labelInput = document.createElement('input');
    labelInput.value = domain.label; labelInput.className = 'ap-domain-label';
    labelField.append(labelInput);
    const remove = element('button', '删除', 'text-button');
    remove.type = 'button'; remove.dataset.action = 'remove-domain'; remove.dataset.index = String(dIndex);
    head.append(idField, nameField, labelField, remove);
    card.append(head);
    for (const side of ['west', 'east']) {
      const title = element('div', null, 'app-side-title');
      title.textContent = side === 'west' ? '西端设备端口' : '东端设备端口';
      card.append(title);
      const matrix = element('div', null, 'app-port-matrix');
      for (const port of capture.ports.filter((p) => p.side === side)) {
        const ref = { side, port: port.port };
        const checked = domain.ports.some((p) => p.side === side && p.port === port.port);
        const label = element('label');
        const box = checkbox(checked);
        box.className = 'ap-port-check';
        box.dataset.side = side; box.dataset.port = port.port;
        label.append(box, port.port);
        matrix.append(label);
      }
      card.append(matrix);
    }
    domainBlock.append(card);
  });
  body.append(domainBlock);

  // 接线记录
  const recordBlock = element('div', null, 'app-block');
  const recordHead = element('h3', '③ 仍可能为真的接线记录（整段只以一份为准）');
  const addRecord = element('button', '＋ 添加接线记录', 'text-button');
  addRecord.type = 'button'; addRecord.dataset.action = 'add-record';
  recordHead.append(addRecord);
  recordBlock.append(recordHead);
  application.wiring_records.forEach((record, rIndex) => {
    const card = element('div', null, 'app-combo-row');
    card.dataset.recordCard = String(rIndex);
    const head = element('div', null, 'app-combo-head');
    const idField = element('label', null, 'app-field');
    idField.style.width = '110px'; idField.append('记录标识');
    const idInput = document.createElement('input');
    idInput.value = record.id; idInput.className = 'ap-record-id';
    idField.append(idInput);
    const tagField = element('label', null, 'app-field');
    tagField.style.width = '130px'; tagField.append('现场标签值');
    const tagInput = document.createElement('input');
    tagInput.value = record.tag; tagInput.className = 'ap-record-tag';
    tagField.append(tagInput);
    const titleField = element('label', null, 'app-field');
    titleField.style.flex = '1'; titleField.append('记录标题');
    const titleInput = document.createElement('input');
    titleInput.value = record.title; titleInput.className = 'ap-record-title';
    titleField.append(titleInput);
    const remove = element('button', '删除', 'text-button');
    remove.type = 'button'; remove.dataset.action = 'remove-record'; remove.dataset.index = String(rIndex);
    head.append(idField, tagField, titleField, remove);
    card.append(head);
    const scroll = element('div', null, 'table-scroll');
    const grid = element('table', null, 'app-link-table');
    const thead = grid.createTHead().insertRow();
    for (const name of ['西端端口', '东端端口', '西键', '东键', '速率Mbps', '']) {
      const th = element('th', name); thead.append(th);
    }
    const tbody = grid.createTBody();
    record.links.forEach((link, lIndex) => {
      const row = tbody.insertRow();
      row.dataset.linkRow = String(lIndex);
      const wCell = row.insertCell(); wCell.append(portOptions(capture, 'west', link.west));
      const eCell = row.insertCell(); eCell.append(portOptions(capture, 'east', link.east));
      const wkCell = row.insertCell();
      const wk = document.createElement('input'); wk.type = 'number'; wk.className = 'key'; wk.value = link.west_key;
      wkCell.append(wk);
      const ekCell = row.insertCell();
      const ek = document.createElement('input'); ek.type = 'number'; ek.className = 'key'; ek.value = link.east_key;
      ekCell.append(ek);
      const spCell = row.insertCell();
      const sp = document.createElement('input'); sp.type = 'number'; sp.className = 'num'; sp.value = link.speed;
      spCell.append(sp);
      const delCell = row.insertCell();
      const del = element('button', '删', 'text-button');
      del.type = 'button'; del.dataset.action = 'remove-link';
      del.dataset.rindex = String(rIndex); del.dataset.lindex = String(lIndex);
      delCell.append(del);
    });
    scroll.append(grid);
    card.append(scroll);
    const addLink = element('button', '＋ 添加链路', 'text-button');
    addLink.type = 'button'; addLink.dataset.action = 'add-link'; addLink.dataset.rindex = String(rIndex);
    card.append(addLink);
    recordBlock.append(card);
  });
  body.append(recordBlock);

  // 断电组合
  const comboBlock = element('div', null, 'app-block');
  const comboHead = element('h3', '④ 本批要审批的断电组合');
  const addCombo = element('button', '＋ 添加组合', 'text-button');
  addCombo.type = 'button'; addCombo.dataset.action = 'add-combo';
  comboHead.append(addCombo);
  comboBlock.append(comboHead);
  application.combinations.forEach((combo, cIndex) => {
    const row = element('div', null, 'app-combo-row');
    row.dataset.comboRow = String(cIndex);
    const head = element('div', null, 'app-combo-head');
    const idInput = document.createElement('input');
    idInput.className = 'combo-id'; idInput.value = combo.id || ''; idInput.placeholder = '组合编号';
    head.append(idInput);
    const keyLabel = element('span', combo.key === '∅' ? '∅ 基线（不断电）' : combo.key, 'combo-key');
    head.append(keyLabel);
    const spacer = element('span', null, 'spacer'); head.append(spacer);
    const remove = element('button', '删除组合', 'text-button');
    remove.type = 'button'; remove.dataset.action = 'remove-combo'; remove.dataset.index = String(cIndex);
    head.append(remove);
    row.append(head);
    const toggles = element('div', null, 'app-port-matrix');
    toggles.style.gridTemplateColumns = 'repeat(auto-fill, minmax(120px, 1fr))';
    for (const domain of application.domains) {
      const label = element('label', null, 'app-chip-toggle' + (combo.domains.includes(domain.id) ? ' on' : ''));
      const box = checkbox(combo.domains.includes(domain.id));
      box.className = 'ap-combo-domain'; box.dataset.did = domain.id;
      box.addEventListener('change', () => label.classList.toggle('on', box.checked));
      label.append(box, `${domain.id} · ${domain.label}`);
      toggles.append(label);
    }
    row.append(toggles);
    comboBlock.append(row);
  });
  body.append(comboBlock);
  body.querySelectorAll('button').forEach((button) => { button.type = 'button'; });
}

function collectEditor() {
  const doc = state.doc;
  const app = doc.application;
  const winStart = find('ap-win-start');
  const winEnd = find('ap-win-end');
  app.window = {
    start: intValue(winStart, app.window.start),
    end: intValue(winEnd, app.window.end),
  };
  app.protected = [...find('approval-editor-body').querySelectorAll('input[data-protected-flow]:checked')]
    .map((node) => node.dataset.protectedFlow);

  app.domains = [...find('approval-editor-body').querySelectorAll('[data-domain-card]')].map((card) => {
    const id = card.querySelector('.ap-domain-id').value.trim();
    const name = card.querySelector('.ap-domain-name').value.trim() || id;
    const label = card.querySelector('.ap-domain-label').value.trim() || id;
    const ports = [...card.querySelectorAll('.ap-port-check:checked')].map((box) => ({
      side: box.dataset.side, port: box.dataset.port,
    }));
    return { id, name, label, ports };
  });

  app.wiring_records = [...find('approval-editor-body').querySelectorAll('[data-record-card]')].map((card) => {
    const id = card.querySelector('.ap-record-id').value.trim();
    const tag = card.querySelector('.ap-record-tag').value.trim();
    const title = card.querySelector('.ap-record-title').value.trim() || id;
    const links = [...card.querySelectorAll('[data-link-row]')].map((row) => {
      const cells = row.querySelectorAll('td');
      return {
        west: cells[0].querySelector('select').value,
        east: cells[1].querySelector('select').value,
        west_key: intValue(cells[2].querySelector('input'), 0),
        east_key: intValue(cells[3].querySelector('input'), 0),
        speed: intValue(cells[4].querySelector('input'), 1000),
      };
    });
    return { id, title, tag, links };
  });

  app.combinations = [...find('approval-editor-body').querySelectorAll('[data-combo-row]')].map((row) => {
    const id = row.querySelector('.combo-id').value.trim();
    const domains = [...row.querySelectorAll('.ap-combo-domain:checked')].map((box) => box.dataset.did).sort();
    return { id: id || undefined, domains };
  });
  // 重新计算组合键由后端完成；前端保持顺序
  return doc;
}

function mutateEditor(action, index, rIndex, lIndex) {
  collectEditor();
  const app = state.doc.application;
  if (action === 'add-domain') {
    const n = app.domains.length + 1;
    let id = `D${n}`;
    while (app.domains.some((d) => d.id === id)) id += 'x';
    app.domains.push({ id, name: `新供电域 ${id}`, label: `PDU-${id}`, ports: [] });
  } else if (action === 'remove-domain') {
    const removed = app.domains[index].id;
    app.domains.splice(index, 1);
    for (const combo of app.combinations) combo.domains = combo.domains.filter((d) => d !== removed);
  } else if (action === 'add-record') {
    const n = app.wiring_records.length + 1;
    let id = `WR-NEW-${n}`;
    while (app.wiring_records.some((r) => r.id === id)) id += 'x';
    const first = state.doc.capture.ports[0];
    const second = state.doc.capture.ports.find((p) => p.side === 'east');
    app.wiring_records.push({
      id, title: `新接线记录 ${id}`, tag: `TAG-${n}`,
      links: [{ west: first.port, east: second.port, west_key: 1, east_key: 1, speed: 1000 }],
    });
  } else if (action === 'remove-record') {
    if (app.wiring_records.length <= 1) { status('至少保留一份接线记录。', true); return; }
    app.wiring_records.splice(index, 1);
    if (state.selectedRecord && !app.wiring_records.some((r) => r.id === state.selectedRecord)) {
      state.selectedRecord = app.wiring_records[0].id;
    }
  } else if (action === 'add-link') {
    const record = app.wiring_records[rIndex];
    const west = state.doc.capture.ports.find((p) => p.side === 'west');
    const east = state.doc.capture.ports.find((p) => p.side === 'east');
    record.links.push({ west: west.port, east: east.port, west_key: 1, east_key: 1, speed: 1000 });
  } else if (action === 'remove-link') {
    app.wiring_records[rIndex].links.splice(lIndex, 1);
  } else if (action === 'add-combo') {
    app.combinations.push({ id: `REQ-NEW-${app.combinations.length + 1}`, domains: [] });
  } else if (action === 'remove-combo') {
    app.combinations.splice(index, 1);
  }
  renderEditor();
}

// ---------------------------------------------------------------------------
// 结果渲染
// ---------------------------------------------------------------------------

const TONE = { direct_approve: 'good', approved: 'good', label_required: 'warn', denied: 'bad', rejected: 'bad' };

function badgeFor(disposition) {
  return element('span', DISPOSITION_TEXT[disposition] || disposition, `disposition ${disposition}`);
}

function domainChips(domains, domainIndex) {
  const wrap = element('span', null, 'combo-domains');
  for (const did of domains) {
    const d = domainIndex.get(did);
    const chip = element('span', did, 'domain-chip');
    chip.title = d ? `${d.name}｜现场标牌 ${d.label}` : did;
    wrap.append(chip);
  }
  return wrap;
}

function renderRecoveryPaths() {
  const paths = state.result.record_results.flatMap((rr) => rr.recovery_paths.map((p) => ({ ...p, recordId: rr.record_id, recordTitle: rr.title, tag: rr.tag })));
  if (!paths.length) return null;
  const card = element('div', null, 'recovery-card');
  card.append(element('h4', '▶ 「再断一路」恢复见证（只引用本批实际核过的组合）'));
  for (const p of paths) {
    const flow = element('div', null, 'recovery-flow');
    const before = element('div', null, 'recovery-node before');
    before.append(element('strong', `失守 ${p.from_combo} @第 ${p.tick} 秒`));
    before.append(element('div', `获选 ${p.before.group || '—'} · ${p.before.status}`));
    before.append(element('div', `问题出口：${p.before.overloaded_egress.join('、') || '关键流受阻'}`));
    const arrow = element('div', null, 'recovery-arrow');
    arrow.append('→', element('small', `再断 ${p.add_domain} 路`));
    const after = element('div', null, 'recovery-node after');
    after.append(element('strong', `加断后 ${p.to_combo} 恢复`));
    after.append(element('div', `获选切换 ${p.after.group || '—'} · ${p.after.status}`));
    after.append(element('div', `候补 ${p.after.member_count} 成员 / ${p.after.capacity} Mbps`));
    after.append(element('div', `超额出口 ${p.after.overloaded_egress.length ? p.after.overloaded_egress.join('、') : '无'} · 关键流受阻 ${p.after.blocked_protected.length}`));
    flow.append(before, arrow, after);
    card.append(flow);
    const locate = element('button', `查看 ${p.recordTitle}（标签 ${p.tag}）下的证据`, 'text-button');
    locate.type = 'button';
    locate.addEventListener('click', () => {
      state.selectedKey = p.from_combo;
      state.selectedRecord = p.recordId;
      state.tick = p.tick;
      state.openKeys.add(p.from_combo);
      renderResult();
      document.getElementById(`combo-card-${cssKey(p.from_combo)}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    card.append(locate);
  }
  card.append(element('p', 'recovery-note', '多断一路的结论仅适用于上面实际核验过的组合；未提交的超集不作推断。'));
  return card;
}

function cssKey(key) {
  return key.replace(/[^A-Za-z0-9一-鿿]/g, '_');
}

function renderTopology(record, verdict, frame, combo, domainIndex) {
  const outSet = new Set(frame.out_ports);
  const groups = new Map();
  for (const link of record.links) {
    const gid = `${link.west_key}:${link.east_key}:${link.speed}`;
    if (!groups.has(gid)) groups.set(gid, []);
    groups.get(gid).push(link);
  }
  const board = element('div', null, 'topology-board');
  const chosenId = frame.selected_group ? frame.selected_group.id : null;
  for (const [gid, links] of groups) {
    const chosen = gid === chosenId;
    const cls = 'topo-group' + (chosen ? (frame.aggregate_status === 'up' ? ' selected-up' : ' selected-below') : '');
    const card = element('div', null, cls);
    const head = element('h5');
    head.append(element('span', gid), element('span', chosen ? (frame.aggregate_status === 'up' ? '获选承载' : '获选但低于门槛') : '候补/未获选'));
    card.append(head);
    for (const link of links) {
      const wKey = `west:${link.west}`;
      const eKey = `east:${link.east}`;
      const cut = outSet.has(wKey) || outSet.has(eKey);
      const row = element('div', null, 'topo-link' + (cut ? ' cut' : ''));
      const wCell = element('span', null, 'topo-port');
      wCell.append(link.west);
      appendPortDomains(wCell, wKey, combo.domains, domainIndex);
      const mid = element('span', '──', 'link-state');
      const eCell = element('span', null, 'topo-port');
      eCell.append(link.east);
      appendPortDomains(eCell, eKey, combo.domains, domainIndex);
      row.append(wCell, mid, eCell);
      card.append(row);
    }
    board.append(card);
  }
  return board;
}

function appendPortDomains(cell, portKey, comboDomains, domainIndex) {
  for (const domain of state.result.domains) {
    if (!domain.ports.some((p) => `${p.side}:${p.port}` === portKey)) continue;
    const chip = element('span', domain.id, 'port-dom' + (comboDomains.includes(domain.id) ? ' tripped' : ''));
    chip.title = `${domain.name}｜标牌 ${domain.label}`;
    cell.append(chip);
  }
}

function renderFailure(verdict) {
  const failure = verdict.failure;
  const box = element('div', null, 'failure-card' + (failure.criteria.includes('egress_overload') && !failure.criteria.includes('protected_blocked') ? ' warn' : ''));
  const title = element('h4', `首个失守刻：第 ${failure.first_tick} 秒　${failure.criteria.map((c) => CRITERIA_TEXT[c]).join(' + ')}`);
  box.append(title);
  const sel = failure.selected_group;
  const evidence = element('div', null, 'evidence-grid2');
  const groupBox = element('div', null, 'evidence-box');
  groupBox.append(element('h4', '获选组'));
  const dl = element('dl');
  const rows = [
    ['组标识', sel ? sel.id : '—'],
    ['组状态', failure.aggregate_status],
    ['在组成员', sel ? String(sel.member_count) : '0'],
    ['组容量', sel ? `${sel.capacity} Mbps` : '0'],
  ];
  for (const [k, v] of rows) { dl.append(element('dt', k), element('dd', v)); }
  groupBox.append(dl);
  evidence.append(groupBox);
  const tickBox = element('div', null, 'evidence-box');
  tickBox.append(element('h4', '时间与判据'));
  const dl2 = element('dl');
  dl2.append(element('dt', '首个失守刻'), element('dd', `${failure.first_tick} s`));
  dl2.append(element('dt', '失守判据'), element('dd', failure.criteria.map((c) => CRITERIA_TEXT[c]).join('、')));
  dl2.append(element('dt', '掉电端口'), element('dd', Object.entries(failure.removed_by_domain).map(([d, ports]) => `${d}: ${ports.join(' ')}`).join('；') || '—'));
  tickBox.append(dl2);
  evidence.append(tickBox);
  box.append(evidence);

  if (failure.blocked_protected.length) {
    box.append(element('p', 'detail-section-title', '受阻的必须保住流'));
    box.append(table(['流', '方向', '速率 Mbps'], failure.blocked_protected.map((b) => [b.flow_id, b.side === 'west' ? '西端' : '东端', b.rate])));
  }
  if (failure.egress.length) {
    box.append(element('p', 'detail-section-title', '方向出口过额（现场可核对供电域见末列）'));
    const rows2 = failure.egress.map((e) => [
      e.side === 'west' ? '西端' : '东端',
      `${e.port} → ${e.peer}`,
      e.rate, e.capacity, e.excess,
      e.flows.join('、'),
      e.protected_flows.join('、') || '—',
      e.covering_domains.length
        ? e.covering_domains.map((d) => `${d.id}(${d.label}${d.in_combo ? '/本次掉电' : '/仍在供电'})`).join('；')
        : '未登记供电域',
    ]);
    box.append(table(['方向', '出口→对端', '流量', '额定', '超额', '承载流', '其中关键流', '覆盖供电域（标牌）'], rows2));
  }
  if (failure.field_domains.length) {
    box.append(element('p', 'detail-section-title', '现场可核对的供电域'));
    const list = element('div', null, 'field-domain-list');
    for (const d of failure.field_domains) {
      const line = element('div', null, 'field-domain');
      line.append(element('span', d.label, 'fd-label'), element('span', d.name));
      line.append(element('span', d.in_combo ? '本次组合掉电' : '覆盖问题出口（未在本次组合）', 'mini-flag' + (d.in_combo ? '' : '')));
      line.append(element('span', `端口 ${d.covered_ports.join('、')}`, 'fd-ports'));
      list.append(line);
    }
    box.append(list);
  }
  if (verdict.subset_check) {
    const sc = verdict.subset_check;
    const wrap = element('div', null, 'subset-check');
    wrap.append(element('span', null, '子集核验：'));
    for (const s of sc.verified_subsets) wrap.append(element('span', s, 'subset-chip ok'));
    for (const s of sc.missing_subsets) wrap.append(element('span', `${s} 未核验`, 'subset-chip missing'));
    for (const s of sc.failing_subsets) wrap.append(element('span', `${s} 失守`, 'subset-chip bad'));
    wrap.append(element('span', verdict.minimal_failure ? '→ 全部真子集已核验且撑过，标记为最小失守组合' : '→ 不满足最小失守条件',
      verdict.minimal_failure ? 'mini-flag' : 'muted'));
    box.append(wrap);
  }
  return box;
}

function renderTickReview(record, verdict) {
  const wrap = element('div', null, 'tick-review');
  const head = element('div', null, 'tick-review-head');
  head.append(element('strong', '逐刻复核'));
  const select = element('select');
  for (const frame of verdict.ticks) {
    const option = element('option', `第 ${frame.tick} 秒${frame.selected_group ? ` · ${frame.selected_group.id} · ${frame.aggregate_status}` : ' · 无组'}`);
    option.value = String(frame.tick);
    if (state.tick === frame.tick) option.selected = true;
    select.append(option);
  }
  const wanted = state.tick != null && verdict.ticks.some((f) => f.tick === state.tick)
    ? state.tick : (verdict.failure ? verdict.failure.first_tick : verdict.ticks[0].tick);
  select.value = String(wanted);
  state.tick = wanted;
  select.addEventListener('change', () => { state.tick = Number(select.value); renderResult(); });
  head.append(select);
  wrap.append(head);

  const frame = verdict.ticks.find((f) => f.tick === wanted) || verdict.ticks[0];
  const pills = element('div', null, 'tick-frame-groups');
  for (const g of frame.groups) {
    const chosen = frame.selected_group && g.id === frame.selected_group.id;
    const cls = 'group-pill' + (chosen ? (frame.aggregate_status === 'up' ? ' chosen' : ' below') : '');
    pills.append(element('span', `${g.id} · ${g.member_count}成员 · ${g.capacity}M`, cls));
  }
  if (!frame.groups.length) pills.append(element('span', '无候选组', 'group-pill below'));
  wrap.append(pills);

  wrap.append(renderTopology(record, verdict, frame, state.result.batch.find((b) => b.combo_key === state.selectedKey), new Map(state.result.domains.map((d) => [d.id, d]))));

  wrap.append(element('p', 'detail-section-title', '当刻流落点'));
  wrap.append(table(['流', '方向', '状态', '出口', '对端', '哈希桶', '速率 Mbps'],
    frame.flows.map((f) => [
      f.id, f.side === 'west' ? '西' : '东',
      f.status === 'forwarded' ? '转发' : '受阻',
      f.port || '—', f.peer || '—', f.bucket ?? '—', f.rate,
    ])));
  wrap.append(element('p', 'detail-section-title', '当刻出口负载'));
  wrap.append(table(['方向', '出口', '对端', '流量', '额定', '超额', '承载流'],
    frame.loads.map((l) => [
      l.side === 'west' ? '西' : '东', l.port, l.peer, l.rate, l.capacity, l.excess, l.flows.join('、'),
    ])));
  return wrap;
}

function renderComboDetail(item) {
  const detail = element('div');
  const tabs = element('div', null, 'record-tabs');
  const verdictByRecord = new Map();
  for (const rr of state.result.record_results) {
    const verdict = rr.verdicts[state.result.combinations.findIndex((c) => c.key === item.combo_key)];
    verdictByRecord.set(rr.record_id, { rr, verdict });
    const tab = element('button', `${rr.title}｜标签 ${rr.tag}｜${verdict.survives ? '撑过' : '失守'}`,
      'record-tab' + (rr.record_id === state.selectedRecord ? ' active' : ''));
    tab.type = 'button';
    tab.addEventListener('click', () => { state.selectedRecord = rr.record_id; renderResult(); });
    tabs.append(tab);
  }
  detail.append(tabs);
  const current = verdictByRecord.get(state.selectedRecord) || [...verdictByRecord.values()][0];
  state.selectedRecord = current.rr.record_id;
  const { verdict, rr } = current;
  const record = state.result.wiring_records.find((r) => r.id === rr.record_id)
    || state.result.wiring_records[0];

  const headline = element('div', null, 'verdict-headline');
  headline.append(element('strong', `${rr.title}（接线记录 ${rr.record_id}，现场标签值 ${rr.tag}）`));
  headline.append(badgeFor(verdict.survives ? 'approved' : 'rejected'));
  if (verdict.minimal_failure) headline.append(element('span', '最小失守组合', 'mini-flag'));
  headline.append(element('span', verdict.survives ? '所选窗口内关键流与出口容量均满足。' : `首次失守第 ${verdict.failure.first_tick} 秒`, 'muted'));
  detail.append(headline);

  if (verdict.failure) detail.append(renderFailure(verdict));
  else detail.append(element('p', 'combo-message', '该接线记录下本组合全程可承载；下方逐刻证据可展开复核哈希落点与出口负载。'));
  detail.append(renderTickReview(record, verdict));
  return detail;
}

function renderComboCard(item, domainIndex) {
  const isOpen = state.openKeys.has(item.combo_key);
  const card = element('div', null,
    'combo-card' + (item.combo_key === 'A+B' ? ' star' : '') + (isOpen ? ' open' : ''));
  card.id = `combo-card-${cssKey(item.combo_key)}`;
  const head = element('div', null, 'combo-card-head');
  head.append(element('span', item.combo_id || '', 'muted unit'));
  head.append(element('span', item.combo_key === '∅' ? '∅ 基线' : item.combo_key, 'combo-title'));
  head.append(domainChips(item.domains, domainIndex));
  if (item.combo_key === 'A+B') head.append(element('span', '演示焦点：加断 B 后恢复', 'star-flag'));
  const spacer = element('span', null, 'spacer'); head.append(spacer);
  head.append(badgeFor(item.disposition));
  card.append(head);

  const body = element('div', null, 'combo-card-body');
  body.append(element('p', 'combo-message', item.message));
  const permitList = element('div', null, 'permit-list');
  for (const permit of item.permits) {
    const line = element('div', null, `permit-line decision-${permit.decision}`);
    line.append(element('span', permit.decision === 'permit' ? '✔ 许可' : '✘ 否决', permit.decision === 'permit' ? 'badge good' : 'badge bad'));
    line.append(element('span', `覆盖接线记录：${permit.record_title}（${permit.record_id}）`, 'permit-record'));
    line.append(element('span', `标签值 ${permit.wiring_tag}`, 'permit-tag'));
    line.append(element('span', permit.tag_verified ? '标签已现场核验' : '标签待现场核对', 'muted'));
    if (permit.minimal_failure) line.append(element('span', '该记录下为最小失守', 'mini-flag'));
    permitList.append(line);
  }
  body.append(permitList);
  if (state.openKeys.has(item.combo_key)) body.append(renderComboDetail(item));
  card.append(body);

  head.addEventListener('click', (event) => {
    if (event.target.closest('button,select,input,a')) return;
    if (state.openKeys.has(item.combo_key)) state.openKeys.delete(item.combo_key);
    else {
      state.openKeys.add(item.combo_key);
      state.selectedKey = item.combo_key;
      const rr = state.result.record_results.find((r) => r.record_id === state.selectedRecord) || state.result.record_results[0];
      const v = rr.verdicts[state.result.combinations.findIndex((c) => c.key === item.combo_key)];
      if (v.failure) state.tick = v.failure.first_tick;
    }
    renderResult();
  });
  return card;
}

function renderResult() {
  const target = find('approval-result');
  target.replaceChildren();
  const result = state.result;
  if (!result) return;
  if (result.tag_check.matched_record) {
    const matched = result.wiring_records.find((r) => r.id === result.tag_check.matched_record);
    find('approval-summary').textContent =
      `共 ${result.summary.combinations} 个组合 · 已按现场标签 ${result.tag_check.observed_tag}`
      + `（${matched ? matched.title : result.tag_check.matched_record}）复核 · 放行 ${result.summary.approved} · 否决 ${result.summary.rejected}`;
  } else {
    find('approval-summary').textContent =
      `共 ${result.summary.combinations} 个组合 · 直接放行 ${result.summary.direct_approve} · 标签核验 ${result.summary.label_required} · 不予放行 ${result.summary.denied}`;
  }

  if (result.tag_check.provided) {
    const banner = element('div', null, 'tag-banner');
    const rec = result.wiring_records.find((r) => r.id === result.tag_check.matched_record);
    banner.textContent = `现场标签值「${result.tag_check.observed_tag}」与${rec ? rec.title : result.tag_check.matched_record}的登记标签一致；以下结论仅依据该接线记录，放行/否决为确定性结果。`;
    target.append(banner);
  }

  const recovery = renderRecoveryPaths();
  if (recovery) target.append(recovery);

  const summary = element('div', null, 'verdict-summary');
  const pills = [
    ['直接放行', result.summary.direct_approve, 'good'],
    ['查标签后放行', result.summary.label_required, 'warn'],
    ['不予放行', result.summary.denied, 'bad'],
  ];
  if (result.tag_check.matched_record) {
    pills.length = 0;
    pills.push(['按标签放行', result.summary.approved, 'good'], ['按标签否决', result.summary.rejected, 'bad']);
  }
  for (const [name, count, tone] of pills) {
    summary.append(element('span', `${name} ${count}`, `count-pill ${tone}`));
  }
  target.append(summary);

  const domainIndex = new Map(result.domains.map((d) => [d.id, d]));
  for (const item of result.batch) target.append(renderComboCard(item, domainIndex));
}

async function runEvaluation(observedTag) {
  collectEditor();
  const tagInput = find('approval-tag');
  const tag = observedTag === undefined ? (tagInput.value.trim() || null) : observedTag;
  if (observedTag !== undefined) tagInput.value = observedTag || '';
  const payload = { ...state.doc };
  if (tag) payload.observed_tag = tag;
  try {
    state.result = await post('/api/approval/evaluate', payload);
    if (!state.selectedKey || !state.result.batch.some((b) => b.combo_key === state.selectedKey)) {
      state.selectedKey = state.result.batch[0].combo_key;
    }
    if (!state.result.record_results.some((r) => r.record_id === state.selectedRecord)) {
      state.selectedRecord = state.result.record_results[0].record_id;
    }
    state.openKeys.add(state.selectedKey);
    renderResult();
    find('approval-seal').disabled = false;
    const blob = new Blob([JSON.stringify(state.result, null, 2)], { type: 'application/json' });
    const link = find('approval-download');
    link.href = URL.createObjectURL(blob);
    link.hidden = false;
    status(tag ? `已按现场标签「${tag}」完成复核。` : '整批试算完成，可逐项展开复核。');
  } catch (error) {
    status(error.message || '试算失败', true);
  }
}

async function loadDemo() {
  try {
    const doc = await get(DEMO_URL);
    state.doc = doc;
    state.pristine = JSON.parse(JSON.stringify(doc));
    state.result = null;
    state.selectedKey = 'A+B';
    state.selectedRecord = 'WR-JIA';
    state.tick = 8;
    state.openKeys = new Set(['A+B']);
    find('approval-tag').value = '';
    renderEditor();
    await runEvaluation(null);
  } catch (error) {
    status(`演示件载入失败：${error.message}`, true);
  }
}

export function initApproval() {
  find('approval-form').addEventListener('submit', (event) => {
    event.preventDefault();
    runEvaluation();
  });
  find('approval-editor-body').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    const { action, index, rindex, lindex } = button.dataset;
    mutateEditor(action, Number(index), Number(rindex), Number(lindex));
  });
  find('approval-demo').addEventListener('click', loadDemo);
  find('approval-reset').addEventListener('click', () => {
    if (state.pristine) {
      state.doc = JSON.parse(JSON.stringify(state.pristine));
      state.selectedKey = 'A+B';
      state.selectedRecord = 'WR-JIA';
      state.tick = 8;
      state.openKeys = new Set(['A+B']);
      find('approval-tag').value = '';
      renderEditor();
      runEvaluation(null);
    } else {
      loadDemo();
    }
  });
  find('approval-tag-run').addEventListener('click', () => {
    const tag = find('approval-tag').value.trim();
    if (!tag) { status('请先输入现场查到的标签值（如 07-A）。', true); return; }
    runEvaluation(tag);
  });
  find('approval-tag-clear').addEventListener('click', () => {
    find('approval-tag').value = '';
    runEvaluation(null);
  });
  find('approval-seal').addEventListener('click', async () => {
    if (!state.result) return;
    collectEditor();
    const payload = { ...state.doc };
    const tag = find('approval-tag').value.trim();
    if (tag) payload.observed_tag = tag;
    try {
      const receipt = await post('/api/approval/seal', payload);
      status(`裁决已封存：${receipt.id.slice(0, 16)}…（GET /api/approvals/${receipt.id} 可取回）`);
    } catch (error) {
      status(error.message || '封存失败', true);
    }
  });
  // 首次进入即载入演示，保证值班员切到该页就能看到完整故事。
  loadDemo();
}
