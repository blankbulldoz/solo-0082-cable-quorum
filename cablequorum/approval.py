"""检修审批：供电域掉电组合在多份接线记录下的逐刻试算与许可判定。

本模块是合缆工作台在 ``replay`` / ``aggregation`` / ``distribution`` 之上的
故障投影扩展（fault-projection）：

* 时间窗与必须保住的流取自一份已规范化录制；
* 每个供电域登记它覆盖的设备端口，端口允许被多个供电域重叠覆盖，
  某组合掉电时，被组合内任一供电域覆盖的端口按保守口径失电；
* 换线后留存的多份接线记录各自给出一组「端口对 → 聚合组」的配线解释，
  整段试算只能逐份进行，现场凭记录上的标签值确认唯一真本；
* 每个（接线记录 × 断电组合）都按秒重放流活动，复用确定性选举与哈希分流，
  输出首个失守刻、获选组、方向出口、超额和现场可核对供电域；
* 最小失守组合只在该组合的全部真子集都已在本批核验且均撑过时标记；
* 「再断一路后恢复」只引用本批实际核过的严格超集，不外推。

所有速率单位为 Mbps，时刻为整数秒，区间为半开 ``[start, end)``。
"""

from collections import defaultdict

from .aggregation import elect
from .distribution import distribute
from .hashing import bucket  # noqa: F401  (保留与分流内核同一摘要入口)
from .ports import SIDES, port_key
from .policy import HASH_MODES
from .values import InputError, choice, number, obj, rows, token, unique

APPROVAL_MODEL = 'cq-approval-1'
MAX_DOMAINS = 12
MAX_RECORDS = 4
MAX_LINKS = 64
MAX_COMBOS = 128


# ---------------------------------------------------------------------------
# 规范化
# ---------------------------------------------------------------------------

def _label_text(value, name, limit=40):
    if not isinstance(value, str):
        raise InputError(f'{name}应为文本标签')
    text = value.strip()
    if not 1 <= len(text) <= limit or not text.isprintable() or '\n' in text:
        raise InputError(f'{name}应为 1 到 {limit} 个可见字符的标签')
    return text


def _port_ref(row, ports):
    row = obj(row, '端口引用')
    side = choice(row.get('side'), '设备端', SIDES)
    port = token(row.get('port'), '端口名')
    if (side, port) not in ports:
        raise InputError('供电域或接线引用了录制中不存在的端口')
    return {'side': side, 'port': port}


def normalize_window(raw, horizon):
    raw = obj(raw or {}, '审批时间窗')
    start = number(raw.get('start', 0), '时间窗起点', low=0, high=horizon - 1)
    end = number(raw.get('end', horizon), '时间窗终点', low=start + 1, high=horizon)
    return {'start': start, 'end': end}


def normalize_domain(raw, ports):
    raw = obj(raw, '供电域')
    domain_id = token(raw.get('id'), '供电域标识')
    name = _label_text(raw.get('name', domain_id), f'供电域 {domain_id} 名称', 60)
    label = _label_text(raw.get('label', domain_id), f'供电域 {domain_id} 现场标牌', 40)
    refs = [_port_ref(row, ports) for row in rows(raw.get('ports', []), f'供电域 {domain_id} 覆盖端口', limit=64)]
    if not refs:
        raise InputError(f'供电域 {domain_id} 至少登记一个覆盖端口')
    unique(refs, port_key, f'供电域 {domain_id} 的覆盖端口')
    return {'id': domain_id, 'name': name, 'label': label,
            'ports': [{'side': r['side'], 'port': r['port']} for r in refs]}


def normalize_link(raw, ports):
    raw = obj(raw, '接线链路')
    west = token(raw.get('west'), '接线西端端口')
    east = token(raw.get('east'), '接线东端端口')
    if ('west', west) not in ports:
        raise InputError(f'接线链路西端端口 {west} 未在录制登记')
    if ('east', east) not in ports:
        raise InputError(f'接线链路东端端口 {east} 未在录制登记')
    return {
        'west': west, 'east': east,
        'west_key': number(raw.get('west_key'), '西端聚合键', high=65535),
        'east_key': number(raw.get('east_key'), '东端聚合键', high=65535),
        'speed': number(raw.get('speed'), '链路速率', low=1, high=800_000),
    }


def normalize_record(raw, ports):
    raw = obj(raw, '接线记录')
    record_id = token(raw.get('id'), '接线记录标识')
    title = _label_text(raw.get('title', record_id), f'接线记录 {record_id} 标题', 60)
    tag = _label_text(raw.get('tag'), f'接线记录 {record_id} 的现场标签值', 40)
    links = [normalize_link(row, ports) for row in rows(raw.get('links'), f'接线记录 {record_id} 链路', limit=MAX_LINKS)]
    if not links:
        raise InputError(f'接线记录 {record_id} 至少包含一条接线链路')
    west_ports = [link['west'] for link in links]
    east_ports = [link['east'] for link in links]
    if len(set(west_ports)) != len(west_ports):
        raise InputError(f'接线记录 {record_id} 中西端端口重复配线')
    if len(set(east_ports)) != len(east_ports):
        raise InputError(f'接线记录 {record_id} 中东端端口重复配线')
    return {'id': record_id, 'title': title, 'tag': tag,
            'description': _label_text(raw['description'], f'接线记录 {record_id} 说明', 200)
            if raw.get('description') is not None else '',
            'links': links}


def normalize_combo(raw, domain_ids):
    if isinstance(raw, str):
        raw = {'domains': [raw]}
    raw = obj(raw, '断电组合')
    raw_domains = raw.get('domains', [])
    if not isinstance(raw_domains, list):
        raise InputError('断电组合的 domains 应为供电域标识数组')
    domains = []
    for value in raw_domains:
        domain_id = token(value, '组合中的供电域')
        if domain_id not in domain_ids:
            raise InputError(f'断电组合引用了未登记的供电域 {domain_id}')
        if domain_id not in domains:
            domains.append(domain_id)
    domains.sort()
    combo_id = raw.get('id')
    if combo_id is not None:
        combo_id = token(combo_id, '组合标识')
    return {'id': combo_id, 'domains': domains, 'key': '+' .join(domains) if domains else '∅'}


def normalize_application(raw, capture):
    raw = obj(raw, '审批申请')
    ports = {port_key(row) for row in capture['ports']}
    flow_ids = {flow['id'] for flow in capture['flows']}

    window = normalize_window(raw.get('window'), capture['horizon'])

    protected_raw = raw.get('protected', [])
    if not isinstance(protected_raw, list):
        raise InputError('必须保住的流应为流标识数组')
    protected = []
    for flow_id in protected_raw:
        flow_id = token(flow_id, '关键流标识')
        if flow_id not in flow_ids:
            raise InputError(f'关键流 {flow_id} 不在所选录制中')
        if flow_id not in protected:
            protected.append(flow_id)

    hash_raw = obj(raw.get('hash', {}), '审批哈希策略') if raw.get('hash') is not None else {}
    hash_modes = {side: choice(hash_raw.get(side, capture['hash'][side]), f'{side} 哈希模式', HASH_MODES)
                  for side in SIDES}
    min_links = number(raw.get('min_links', capture['min_links']), '最少成员数', low=1, high=32)

    domains = [normalize_domain(row, ports) for row in rows(raw.get('domains'), '供电域登记', limit=MAX_DOMAINS)]
    if not domains:
        raise InputError('请至少登记一个供电域及其覆盖端口')
    unique(domains, lambda d: d['id'], '供电域标识')
    domain_ids = {d['id'] for d in domains}

    records = [normalize_record(row, ports) for row in rows(raw.get('wiring_records'), '接线记录', limit=MAX_RECORDS)]
    if not records:
        raise InputError('请至少登记一份接线记录')
    unique(records, lambda r: r['id'], '接线记录标识')
    if len({r['tag'] for r in records}) != len(records):
        raise InputError('各接线记录的现场标签值必须不同，才能凭标签区分')

    combos = [normalize_combo(row, domain_ids) for row in rows(raw.get('combinations'), '断电组合', limit=MAX_COMBOS)]
    keys = [combo['key'] for combo in combos]
    if len(set(keys)) != len(keys):
        raise InputError('同一批申请中存在重复的断电组合')

    title = raw.get('title')
    title = _label_text(title, '审批单标题', 60) if isinstance(title, str) and title.strip() else capture['title']

    observed_tag = raw.get('observed_tag')
    if observed_tag is not None:
        observed_tag = _label_text(observed_tag, '现场查到的标签值', 40)

    return {
        'title': title, 'window': window, 'protected': protected,
        'hash': hash_modes, 'min_links': min_links,
        'domains': domains, 'wiring_records': records,
        'combinations': combos, 'observed_tag': observed_tag,
    }


# ---------------------------------------------------------------------------
# 逐刻投影
# ---------------------------------------------------------------------------

def _port_index(application):
    """端口 -> 覆盖它的供电域（按登记顺序，允许重叠）。"""
    index = defaultdict(list)
    for domain in application['domains']:
        for ref in domain['ports']:
            index[port_key(ref)].append(domain)
    return index


def _evaluation_ticks(capture, window):
    """窗内状态可能变化的整数秒：窗起点与窗内所有流起止刻。"""
    start, end = window['start'], window['end']
    ticks = {start}
    for flow in capture['flows']:
        for edge in (flow['start'], flow['end']):
            if start < edge < end:
                ticks.add(edge)
    return sorted(ticks)


def project_tick(capture, application, record, combo, tick, port_domains):
    """在某一接线记录 + 某断电组合下投影单个时刻，返回可复核帧。"""
    combo_domains = set(combo['domains'])
    out_ports = set()
    removed_by_domain = defaultdict(list)
    for domain in application['domains']:
        if domain['id'] in combo_domains:
            for ref in domain['ports']:
                key = port_key(ref)
                out_ports.add(key)
                removed_by_domain[domain['id']].append(key)

    candidates = []
    for link in record['links']:
        west_key = ('west', link['west'])
        east_key = ('east', link['east'])
        if west_key in out_ports or east_key in out_ports:
            continue
        candidates.append({
            'west': link['west'], 'east': link['east'], 'speed': link['speed'],
            'west_key': link['west_key'], 'east_key': link['east_key'],
        })

    aggregate = elect(candidates, application['min_links'])
    assignments, loads = distribute(capture['flows'], tick, aggregate, application['hash'])

    protected_set = set(application['protected'])
    blocked_protected = []
    for assignment in assignments:
        if assignment['status'] == 'blocked' and assignment['id'] in protected_set:
            flow = next(f for f in capture['flows'] if f['id'] == assignment['id'])
            if flow['start'] <= tick < flow['end']:
                blocked_protected.append({'flow_id': assignment['id'], 'side': assignment['side'],
                                         'rate': assignment['rate']})

    overloaded = []
    for link in loads:
        if link['excess'] <= 0:
            continue
        covering = port_domains.get((link['side'], link['port']), [])
        overloaded.append({
            'side': link['side'], 'port': link['port'], 'peer': link['peer'],
            'rate': link['rate'], 'capacity': link['capacity'], 'excess': link['excess'],
            'flows': link['flows'],
            'protected_flows': [fid for fid in link['flows'] if fid in protected_set],
            'covering_domains': [
                {'id': d['id'], 'name': d['name'], 'label': d['label'],
                 'in_combo': d['id'] in combo_domains}
                for d in covering
            ],
        })

    selected = aggregate['selected']
    return {
        'tick': tick,
        'aggregate_status': aggregate['status'],
        'selected_group': None if selected is None else {
            'id': selected['id'], 'status': aggregate['status'],
            'capacity': selected['capacity'],
            'member_count': len(selected['members']),
            'members': [{'west': m['west'], 'east': m['east']} for m in selected['members']],
        },
        'groups': [{'id': g['id'], 'capacity': g['capacity'], 'member_count': len(g['members'])}
                   for g in aggregate['groups']],
        'flows': assignments,
        'loads': loads,
        'blocked_protected': blocked_protected,
        'overloaded': overloaded,
        'out_ports': sorted(f'{side}:{port}' for side, port in out_ports),
        'removed_by_domain': {did: sorted(f'{s}:{p}' for s, p in keys)
                              for did, keys in removed_by_domain.items()},
    }


def _field_domains(application, combo, frame):
    """汇总现场可核对的供电域：组合内掉电域 + 覆盖问题出口的域。"""
    wanted = {}
    for domain in application['domains']:
        if domain['id'] in combo['domains']:
            wanted[domain['id']] = domain
    for row in frame['overloaded']:
        for ref in row['covering_domains']:
            wanted.setdefault(ref['id'], next(d for d in application['domains'] if d['id'] == ref['id']))
    return [
        {'id': d['id'], 'name': d['name'], 'label': d['label'],
         'in_combo': d['id'] in set(combo['domains']),
         'covered_ports': [f'{r["side"]}:{r["port"]}' for r in d['ports']]}
        for d in application['domains'] if d['id'] in wanted
    ]


def evaluate_verdict(capture, application, record, combo, port_domains):
    ticks = _evaluation_ticks(capture, application['window'])
    trace = [project_tick(capture, application, record, combo, tick, port_domains) for tick in ticks]

    first_bad = None
    for frame in trace:
        if frame['blocked_protected'] or frame['overloaded']:
            first_bad = frame
            break

    if first_bad is None:
        return {
            'combo_id': combo['id'], 'combo_key': combo['key'], 'domains': combo['domains'],
            'survives': True, 'failure': None, 'ticks': trace,
        }

    criteria = []
    if first_bad['blocked_protected']:
        criteria.append('protected_blocked')
    if first_bad['overloaded']:
        criteria.append('egress_overload')
    failure = {
        'first_tick': first_bad['tick'],
        'criteria': criteria,
        'selected_group': first_bad['selected_group'],
        'aggregate_status': first_bad['aggregate_status'],
        'blocked_protected': first_bad['blocked_protected'],
        'egress': first_bad['overloaded'],
        'field_domains': _field_domains(application, combo, first_bad),
        'removed_by_domain': first_bad['removed_by_domain'],
        'tick_index': trace.index(first_bad),
    }
    return {
        'combo_id': combo['id'], 'combo_key': combo['key'], 'domains': combo['domains'],
        'survives': False, 'failure': failure, 'ticks': trace,
    }


# ---------------------------------------------------------------------------
# 批次裁决、最小失守与恢复路径
# ---------------------------------------------------------------------------

def _subset_keys(combo_domains):
    domains = sorted(combo_domains)
    result = []

    def walk(index, current):
        if index == len(domains):
            result.append(tuple(current))
            return
        walk(index + 1, current)
        walk(index + 1, current + [domains[index]])

    walk(0, [])
    return result


def _mark_minimal(verdicts):
    """对每份接线记录，按本批实际核验过的组合标记最小失守。"""
    by_key = {frozenset(v['domains']): v for v in verdicts}
    for verdict in verdicts:
        verdict['minimal_failure'] = False
        verdict['subset_check'] = None
        if verdict['survives']:
            continue
        combo_set = frozenset(verdict['domains'])
        full = tuple(sorted(combo_set))
        required = sorted(
            (sorted(sub) for sub in _subset_keys(combo_set) if tuple(sub) != full),
            key=lambda subset: (len(subset), subset),
        )
        missing, failed_subsets, verified = [], [], []
        for subset in required:
            sub_verdict = by_key.get(frozenset(subset))
            label = '+' .join(subset) if subset else '∅'
            if sub_verdict is None:
                missing.append(label)
            else:
                verified.append(label)
                if not sub_verdict['survives']:
                    failed_subsets.append(label)
        all_survive = not missing and not failed_subsets
        verdict['minimal_failure'] = all_survive
        verdict['subset_check'] = {
            'required_subsets': ['+' .join(s) if s else '∅' for s in required],
            'verified_subsets': verified,
            'missing_subsets': missing,
            'failing_subsets': failed_subsets,
            'all_verified_and_survive': all_survive,
        }


def _recovery_paths(capture, application, record, verdicts, port_domains):
    """只在本批已核验的严格超集中寻找「再断一路即恢复」的见证。"""
    universe = {d['id'] for d in application['domains']}
    by_key = {frozenset(v['domains']): v for v in verdicts}
    paths = []
    for verdict in verdicts:
        if verdict['survives'] or not verdict['failure']:
            continue
        base = frozenset(verdict['domains'])
        tick = verdict['failure']['first_tick']
        before = project_tick(capture, application, record,
                              {'domains': sorted(base)}, tick, port_domains)
        for added in sorted(universe - base):
            target_set = base | {added}
            target = by_key.get(target_set)
            if target is None or not target['survives']:
                continue
            after = project_tick(capture, application, record,
                                 {'domains': sorted(target_set)}, tick, port_domains)
            before_group = before['selected_group']['id'] if before['selected_group'] else None
            after_group = after['selected_group']['id'] if after['selected_group'] else None
            paths.append({
                'from_combo': verdict['combo_key'],
                'add_domain': added,
                'to_combo': '+' .join(sorted(target_set)),
                'tick': tick,
                'mechanism': 'group_switch' if before_group != after_group else 'projection_rebalance',
                'before': {
                    'group': before_group, 'status': before['aggregate_status'],
                    'criteria': (['protected_blocked'] if before['blocked_protected'] else [])
                                + (['egress_overload'] if before['overloaded'] else []),
                    'overloaded_egress': [f"{r['side']}:{r['port']}" for r in before['overloaded']],
                },
                'after': {
                    'group': after_group, 'status': after['aggregate_status'],
                    'member_count': after['selected_group']['member_count'] if after['selected_group'] else 0,
                    'capacity': after['selected_group']['capacity'] if after['selected_group'] else 0,
                    'overloaded_egress': [f"{r['side']}:{r['port']}" for r in after['overloaded']],
                    'blocked_protected': after['blocked_protected'],
                },
            })
    return paths


def evaluate(capture, application, observed_tag=None):
    """执行整批审批试算。``application`` 须经 :func:`normalize_application`。"""
    application['observed_tag'] = observed_tag

    port_domains = _port_index(application)
    record_results = []
    for record in application['wiring_records']:
        verdicts = [evaluate_verdict(capture, application, record, combo, port_domains)
                    for combo in application['combinations']]
        _mark_minimal(verdicts)
        recoveries = _recovery_paths(capture, application, record, verdicts, port_domains)
        record_results.append({
            'record_id': record['id'], 'title': record['title'], 'tag': record['tag'],
            'description': record['description'],
            'verdicts': verdicts, 'recovery_paths': recoveries,
            'minimal_failures': [v['combo_key'] for v in verdicts if v.get('minimal_failure')],
        })

    tag_check = {'provided': application['observed_tag'] is not None,
                 'observed_tag': application['observed_tag'], 'matched_record': None, 'status': 'not_provided'}
    if application['observed_tag'] is not None:
        matched = next((r for r in application['wiring_records']
                        if r['tag'] == application['observed_tag']), None)
        if matched is None:
            raise InputError('现场标签值与任何一份接线记录的标签都不一致，请重新核对标签')
        tag_check.update(status='matched', matched_record=matched['id'])

    index_by_key = {combo['key']: i for i, combo in enumerate(application['combinations'])}
    batch = []
    for combo in application['combinations']:
        per_record = []
        for result in record_results:
            verdict = result['verdicts'][index_by_key[combo['key']]]
            per_record.append({
                'record_id': result['record_id'], 'record_title': result['title'], 'wiring_tag': result['tag'],
                'survives': verdict['survives'], 'minimal_failure': verdict.get('minimal_failure', False),
                'failure_criteria': verdict['failure']['criteria'] if verdict['failure'] else [],
                'first_tick': verdict['failure']['first_tick'] if verdict['failure'] else None,
            })
        safe = [d for d in per_record if d['survives']]
        if tag_check['status'] == 'matched':
            active = next(d for d in per_record if d['record_id'] == tag_check['matched_record'])
            disposition = 'approved' if active['survives'] else 'rejected'
            required_label = None
            permits = [{
                'record_id': active['record_id'], 'record_title': active['record_title'],
                'wiring_tag': active['wiring_tag'], 'tag_verified': True,
                'decision': 'permit' if active['survives'] else 'deny',
                'minimal_failure': active['minimal_failure'],
                'basis_combo': combo['key'],
            }]
            message = (f'现场标签与 {active["record_title"]} 的标签 {active["wiring_tag"]} 一致，'
                       f'按该接线记录复核：{"可以放行" if active["survives"] else "不予放行"}。')
        elif len(safe) == len(per_record):
            disposition = 'direct_approve'
            required_label = None
            permits = [{'record_id': d['record_id'], 'record_title': d['record_title'],
                        'wiring_tag': d['wiring_tag'], 'tag_verified': False,
                        'decision': 'permit', 'minimal_failure': d['minimal_failure'],
                        'basis_combo': combo['key']} for d in per_record]
            message = '两份接线记录下该组合均撑过所选窗口，可直接放行；许可覆盖全部接线记录。'
        elif safe:
            disposition = 'label_required'
            required_label = safe[0]['wiring_tag'] if len(safe) == 1 else None
            permits = [{'record_id': d['record_id'], 'record_title': d['record_title'],
                        'wiring_tag': d['wiring_tag'], 'tag_verified': False,
                        'decision': 'permit' if d['survives'] else 'deny',
                        'minimal_failure': d['minimal_failure'],
                        'basis_combo': combo['key']} for d in per_record]
            labels = '、'.join(d['wiring_tag'] for d in safe)
            message = (f'该组合仅在接线标签为 {labels} 的记录下撑过；现场查到对应标签值后才可放行，'
                       f'每条许可只覆盖其所列接线记录。')
        else:
            disposition = 'denied'
            required_label = None
            permits = [{'record_id': d['record_id'], 'record_title': d['record_title'],
                        'wiring_tag': d['wiring_tag'], 'tag_verified': False,
                        'decision': 'deny', 'minimal_failure': d['minimal_failure'],
                        'basis_combo': combo['key']} for d in per_record]
            message = '两份接线记录下该组合均出现关键流受阻或出口过额，本批不予放行。'

        batch.append({
            'combo_id': combo['id'], 'combo_key': combo['key'], 'domains': combo['domains'],
            'disposition': disposition, 'required_label': required_label, 'message': message,
            'permits': permits, 'records': per_record,
        })

    counts = defaultdict(int)
    for item in batch:
        counts[item['disposition']] += 1
    return {
        'model': APPROVAL_MODEL,
        'title': application['title'],
        'window': application['window'],
        'protected': application['protected'],
        'hash': application['hash'],
        'min_links': application['min_links'],
        'domains': application['domains'],
        'wiring_records': application['wiring_records'],
        'combinations': application['combinations'],
        'tag_check': tag_check,
        'record_results': record_results,
        'batch': batch,
        'summary': {
            'combinations': len(batch),
            'direct_approve': counts['direct_approve'],
            'label_required': counts['label_required'],
            'denied': counts['denied'],
            'approved': counts['approved'],
            'rejected': counts['rejected'],
            'minimal_failures': {r['record_id']: r['minimal_failures'] for r in record_results},
            'recovery_paths': sum(len(r['recovery_paths']) for r in record_results),
        },
    }


def evaluate_document(capture, document):
    """HTTP 入口：接受 ``{capture|id, application, observed_tag}`` 形态。"""
    document = obj(document, '检修审批请求')
    raw_application = document.get('application')
    if raw_application is None:
        raw_application = document
    application = normalize_application(raw_application, capture)
    observed = document.get('observed_tag')
    return evaluate(capture, application, observed)
