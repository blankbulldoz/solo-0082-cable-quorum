"""夜间双端分开下发的顺序规划（staggered cutover）。

与 ``comparison.compare`` 的单方案试算不同，这里回答的是“一串可分别在西端或
东端执行的端口配置动作，按什么先后顺序做完才全程不中断关键流”：

* 选定录制中的一个交接时刻 ``tick``，试算全程冻结该时刻的现场观测，动作只在
  这份快照上叠加本端配置改写；
* 每个动作只归属一个设备端、一个已登记端口，且一份计划中同一端口至多一个动作
  （动作即该端口本次窗口内的最终配置写法），因此某一动作集合对应的双端状态与
  施加次序无关，次序影响的是沿途经过的中间状态；
* 按动作的先后依赖枚举合规拓扑序，逐个前缀复用既有 ``pairing.resolve`` /
  ``aggregation.elect`` / ``distribution.distribute`` 内核重新求值；
* 安全判据：每条关键流在该状态下必须 ``forwarded``，且其发送端出口负载不超过
  端口速率——“有出口但出口超额”同样判中断；
* 目标：累计关键流换口次数最少（相邻状态间关键流落点端口变化的条数），并列时
  以动作标识字典序的最小序列为唯一稳定答案。

不可行时给出覆盖全部合规顺序的失败分类，以及“安全前缀之后任何可执行下一步都
会进入中断状态”的死锁前沿，说明是哪几类中间状态封死了后续动作。
"""
from .aggregation import elect
from .clock import observation_index
from .distribution import distribute
from .pairing import resolve
from .ports import OTHER, SIDES, port_key
from .policy import HASH_MODES
from .values import InputError, choice, flag, number, obj, token

MAX_ACTIONS = 12
MAX_KEY_FLOWS = 64
MAX_PROBES = 8
MAX_FAILURE_EXAMPLES = 12
ORDER_SCAN_LIMIT = 200_000

ACTION_OPS = ('set_key', 'set_carrier')

# 中间状态类别码 -> 中文说明（与 web/labels.js 的端口状态措辞保持一致）。
STATUS_TITLES = {
    'isolated': '检修限用/隔离',
    'unseen': '交接时刻未见该端口观测',
    'down': '本端载波中断',
    'waiting': '本端同步或收发资格未就绪',
    'peer_unknown': '对端系统未确认',
    'peer_down': '对端载波中断或被限用',
    'peer_waiting': '对端同步或收发资格未就绪',
    'peer_mismatch': '对端未互指本端口',
    'key_mismatch': '双端聚合键不一致',
    'speed_mismatch': '双端速率不同',
    'ready': '双端就绪',
    'no_group': '没有任何候选聚合组',
    'below_min': '获选组成员数低于最少成员数',
    'egress_overload': '关键流出口超额',
    'key_blocked': '关键流无合法出口',
}


def _id_list(value, name, limit=MAX_ACTIONS):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > limit:
        raise InputError(f'{name} 应为至多 {limit} 项标识数组')
    return [token(item, f'{name}项') for item in value]


def _label(value, fallback):
    if value is None:
        return fallback
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 60 or not value.isprintable():
        raise InputError('动作说明应为 1 到 60 个可见字符')
    return value.strip()


def normalize_request(raw, record):
    """校验并规范化切换顺序请求；不访问存储。"""
    raw = obj(raw, '切换顺序请求')
    tick = number(raw.get('tick', 0), '交接时刻', low=0, high=record['horizon'])
    ports = {port_key(row) for row in record['ports']}
    flow_ids = {flow['id']: flow for flow in record['flows']}

    raw_actions = raw.get('actions')
    if not isinstance(raw_actions, list) or not 1 <= len(raw_actions) <= MAX_ACTIONS:
        raise InputError(f'配置动作应为 1 到 {MAX_ACTIONS} 项的数组')
    actions = []
    ids = set()
    targets = set()
    for row in raw_actions:
        row = obj(row, '配置动作')
        aid = token(row.get('id'), '动作标识')
        if aid in ids:
            raise InputError(f'动作标识 {aid} 重复')
        ids.add(aid)
        side = choice(row.get('side'), '动作设备端', SIDES)
        port = token(row.get('port'), '动作端口')
        target = (side, port)
        if target not in ports:
            raise InputError(f'动作 {aid} 的端口 {side}/{port} 未在录制中登记')
        if target in targets:
            raise InputError(f'端口 {side}/{port} 在一份计划中只能有一个配置动作')
        targets.add(target)
        op = choice(row.get('op', 'set_key'), '动作类型', ACTION_OPS)
        action = {'id': aid, 'side': side, 'port': port, 'op': op,
                  'label': _label(row.get('label'), aid), 'after': set(_id_list(row.get('after'), '前置依赖'))}
        if op == 'set_key':
            action['key'] = number(row.get('key'), '新聚合键', high=65535)
            action['peer_key'] = number(row.get('peer_key'), '新对端聚合键', high=65535)
            if row.get('peer_port') is not None:
                peer_port = token(row['peer_port'], '新对端端口')
                if (OTHER[side], peer_port) not in ports:
                    raise InputError(f'动作 {aid} 的新对端端口 {OTHER[side]}/{peer_port} 未登记')
                action['peer_port'] = peer_port
        else:
            action['carrier'] = flag(row.get('carrier', True), '动作后载波')
        actions.append(action)

    dependencies = []
    for pair in raw.get('dependencies', []):
        if not isinstance(pair, list) or len(pair) != 2:
            raise InputError('dependencies 应为 [前置动作, 后续动作] 二元数组')
        before, after = token(pair[0], '前置动作'), token(pair[1], '后续动作')
        if before not in ids or after not in ids:
            raise InputError('依赖引用了不存在的动作')
        dependencies.append((before, after))
        next(action for action in actions if action['id'] == after)['after'].add(before)

    for action in actions:
        unknown = action['after'] - ids
        if unknown:
            raise InputError(f'动作 {action["id"]} 的前置依赖 {sorted(unknown)} 不存在')
        action['after'] = sorted(action['after'])

    # 依赖 DAG 环检测（Kahn）。
    remaining = {a['id']: set(a['after']) for a in actions}
    ready = [aid for aid, deps in remaining.items() if not deps]
    seen = 0
    while ready:
        aid = ready.pop()
        seen += 1
        for other, deps in remaining.items():
            if aid in deps:
                deps.remove(aid)
                if not deps:
                    ready.append(other)
    if seen != len(actions):
        raise InputError('动作依赖存在环，无法形成执行顺序')

    key_raw = _id_list(raw.get('key_flows'), '关键流', limit=MAX_KEY_FLOWS)
    key_flows = []
    for fid in key_raw:
        if fid not in flow_ids:
            raise InputError(f'关键流 {fid} 不在录制流清单中')
        flow = flow_ids[fid]
        if not (flow['start'] <= tick < flow['end']):
            raise InputError(f'关键流 {fid} 在第 {tick} 秒不活动（区间 [{flow["start"]},{flow["end"]})）')
        if fid not in key_flows:
            key_flows.append(fid)
    if not key_flows:
        raise InputError('请至少选择一条必须继续承载的关键流')

    hash_raw = obj(raw.get('hash', {}), '方向哈希策略') if raw.get('hash') is not None else {}
    hash_modes = {
        side: choice(hash_raw.get(side, record['hash'][side]), f'{side} 哈希模式', HASH_MODES)
        for side in SIDES
    }
    min_links = number(raw.get('min_links', record['min_links']), '最少成员数', low=1, high=32)

    probes = []
    for row in raw.get('probes', []) or []:
        row = obj(row, '次序对照')
        name = _label(row.get('name'), f'对照{len(probes) + 1}')
        order = _id_list(row.get('order'), '对照顺序', limit=MAX_ACTIONS)
        if sorted(order) != sorted(ids) or len(order) != len(ids):
            raise InputError(f'对照顺序 {name} 必须是全部动作的一个排列')
        probes.append({'name': name, 'order': order})
    if len(probes) > MAX_PROBES:
        raise InputError(f'次序对照最多 {MAX_PROBES} 组')

    actions.sort(key=lambda action: action['id'])
    return {
        'tick': tick,
        'actions': actions,
        'action_ids': [a['id'] for a in actions],
        'dependencies': dependencies,
        'key_flows': key_flows,
        'hash': hash_modes,
        'min_links': min_links,
        'probes': probes,
    }


def snapshot_at(record, tick):
    """取交接时刻（含同刻全部更新）已生效的端口观测快照。"""
    indexed = observation_index(record['observations'])
    latest = {}
    for event_tick in sorted(indexed):
        if event_tick > tick:
            break
        latest.update(indexed[event_tick])
    return latest


def apply_actions(base_latest, actions_by_id, applied_ids):
    """把已应用动作叠加到冻结快照；动作目标端口互不相同，结果与次序无关。"""
    latest = {key: dict(row) for key, row in base_latest.items()}
    for aid in applied_ids:
        action = actions_by_id[aid]
        target = (action['side'], action['port'])
        row = dict(latest[target])
        if action['op'] == 'set_key':
            row['key'] = action['key']
            row['peer_key'] = action['peer_key']
            if 'peer_port' in action:
                row['peer_port'] = action['peer_port']
        else:
            row['carrier'] = action['carrier']
        latest[target] = row
    return latest


def evaluate(record, tick, latest, spec):
    """复用正式计算内核求一个中间状态的配对、获选组、分流与关键流安全。"""
    candidates, evidence = resolve(record['ports'], latest, record['systems'], set())
    aggregate = elect(candidates, spec['min_links'])
    assignments, loads = distribute(record['flows'], tick, aggregate, spec['hash'])
    assigned = {flow['id']: flow for flow in assignments}
    load_index = {(row['side'], row['port']): row for row in loads}

    key_rows = []
    violations = []
    for fid in spec['key_flows']:
        flow = next(item for item in record['flows'] if item['id'] == fid)
        assignment = assigned[fid]
        row = {
            'id': fid, 'side': flow['side'], 'rate': flow['rate'],
            'status': assignment['status'], 'port': assignment['port'],
            'peer': assignment['peer'], 'bucket': assignment.get('bucket'),
        }
        if assignment['status'] != 'forwarded' or not assignment['port']:
            row.update(ok=False, reason='key_blocked', load_rate=None, capacity=None, excess=None)
            violations.append({'flow': fid, 'code': 'key_blocked',
                               'title': STATUS_TITLES['key_blocked'], 'rate': flow['rate']})
        else:
            link = load_index[(flow['side'], assignment['port'])]
            row.update(ok=link['excess'] == 0, reason=None if link['excess'] == 0 else 'egress_overload',
                       load_rate=link['rate'], capacity=link['capacity'], excess=link['excess'])
            if link['excess'] > 0:
                violations.append({
                    'flow': fid, 'code': 'egress_overload',
                    'title': STATUS_TITLES['egress_overload'], 'side': flow['side'],
                    'port': assignment['port'], 'rate': flow['rate'],
                    'load_rate': link['rate'], 'capacity': link['capacity'], 'excess': link['excess'],
                })
        key_rows.append(row)

    pair_counts = {}
    for entry in evidence:
        pair_counts[entry['status']] = pair_counts.get(entry['status'], 0) + 1
    classes = []
    if aggregate['status'] != 'up':
        classes.append(aggregate['status'])
    for status, count in sorted(pair_counts.items()):
        if status != 'ready':
            classes.append(status)
    if any(v['code'] == 'egress_overload' for v in violations):
        classes.append('egress_overload')
    # 去重保序。
    seen = set()
    class_codes = [code for code in classes if not (code in seen or seen.add(code))]
    return {
        'tick': tick, 'aggregate': aggregate, 'pairs': evidence, 'flows': assignments,
        'loads': loads, 'key_flows': key_rows, 'violations': violations,
        'pair_counts': pair_counts, 'class_codes': class_codes,
        'safe': not violations,
    }


def _switch_delta(previous, current, key_ids):
    before = {row['id']: row['port'] for row in previous['key_flows']}
    after = {row['id']: row['port'] for row in current['key_flows']}
    changed = []
    for fid in key_ids:
        if before.get(fid) != after.get(fid):
            changed.append({'flow': fid, 'from': before.get(fid), 'to': after.get(fid)})
    return changed


def build_steps(spec, base_latest, frames, sequence):
    """按给定动作序列构造逐步证据；frames 为按动作集合掩码缓存的求值结果。"""
    ids = spec['action_ids']
    index = {aid: i for i, aid in enumerate(ids)}
    steps = []
    mask = 0
    initial = frames[0]
    steps.append(_step(0, None, [], initial, [], 0))
    prev = initial
    total = 0
    for position, aid in enumerate(sequence, start=1):
        mask |= 1 << index[aid]
        current = frames[mask]
        changed = _switch_delta(prev, current, spec['key_flows'])
        total += len(changed)
        steps.append(_step(position, spec['actions'][index[aid]], list(sequence[:position]),
                           current, changed, len(changed)))
        prev = current
    first_failure = next((step for step in steps if not step['safe']), None)
    return {'sequence': list(sequence), 'cost': total, 'steps': steps,
            'safe': first_failure is None,
            'first_failure': None if first_failure is None else _failure_ref(first_failure, sequence)}


def _step(position, action, applied, frame, changed, switch_count):
    key_rows = []
    switched_map = {item['flow']: item for item in changed}
    for row in frame['key_flows']:
        item = dict(row)
        switch = switched_map.get(row['id'])
        item['switched'] = switch is not None
        item['switched_from'] = switch['from'] if switch else None
        key_rows.append(item)
    return {
        'index': position,
        'action': None if action is None else {k: action[k] for k in ('id', 'side', 'port', 'op', 'label')
                                              if k in action},
        'applied': applied,
        'tick': frame['tick'],
        'safe': frame['safe'],
        'switch_count': switch_count,
        'aggregate': frame['aggregate'],
        'pair_counts': frame['pair_counts'],
        'pairs': frame['pairs'],
        'loads': frame['loads'],
        'key_flows': key_rows,
        'violations': frame['violations'],
        'class_codes': frame['class_codes'],
    }


def _failure_ref(step, sequence):
    action = step['action']
    return {
        'at_step': step['index'],
        'action': action['id'] if action else None,
        'sequence': list(sequence),
        'class_codes': step['class_codes'],
        'violations': step['violations'],
        'aggregate_status': step['aggregate']['status'],
        'selected_group': step['aggregate']['selected']['id'] if step['aggregate']['selected'] else None,
        'pair_counts': step['pair_counts'],
    }


def is_compliant(order, spec):
    position = {aid: i for i, aid in enumerate(order)}
    for action in spec['actions']:
        for dep in action['after']:
            if position[dep] > position[action['id']]:
                return False
    return True


def _topological_orders(spec, limit):
    """生成合规拓扑序（受 limit 截断），用于不可行分析的失败样本。"""
    actions = spec['actions']
    n = len(actions)
    deps = [set(a['after']) for a in actions]
    order = []
    count = 0

    def visit(remaining, done):
        nonlocal count
        if count >= limit:
            return
        if not remaining:
            count += 1
            yield list(order)
            return
        for i in sorted(remaining):
            if deps[i] <= done:
                order.append(actions[i]['id'])
                yield from visit(remaining - {i}, done | {actions[i]['id']})
                order.pop()
                if count >= limit:
                    return

    yield from visit(set(range(n)), set())


def dependency_masks(actions):
    """每个动作的前置动作位掩码（动作按规范化后的列表顺序编号）。"""
    index = {action['id']: i for i, action in enumerate(actions)}
    return [sum(1 << index[dep] for dep in action['after']) for action in actions]


def plan_cutover(record, raw):
    """规划主入口：返回最优安全顺序、逐步证据，或完整的不可行分类。"""
    spec = normalize_request(raw, record)
    tick = spec['tick']
    base = snapshot_at(record, tick)
    missing = [f'{side}/{port}' for side, port in record['ports']
               if (side, port) not in base and any(a['side'] == side and a['port'] == port for a in spec['actions'])]
    if missing:
        raise InputError(f'交接时刻第 {tick} 秒缺少动作端口的现场观测：{sorted(set(missing))}')

    actions = spec['actions']
    n = len(actions)
    size = 1 << n
    by_id = {a['id']: a for a in actions}
    dep_mask = dependency_masks(actions)

    # 每个动作集合掩码对应唯一中间状态（目标端口互不相同），一次性求值缓存。
    frames = []
    for mask in range(size):
        applied = [actions[i]['id'] for i in range(n) if mask & (1 << i)]
        latest = apply_actions(base, by_id, applied)
        frames.append(evaluate(record, tick, latest, spec))
    safe_mask = [frame['safe'] for frame in frames]

    # 合规拓扑序总数与全程安全的完整顺序数（子集 DP 计数）。
    order_count = [0] * size
    safe_order_count = [0] * size
    order_count[0] = safe_order_count[0] = 1
    for mask in range(size):
        if order_count[mask] == 0:
            continue
        for i in range(n):
            bit = 1 << i
            if mask & bit or dep_mask[i] & ~mask:
                continue
            new_mask = mask | bit
            order_count[new_mask] += order_count[mask]
            if safe_mask[new_mask] and safe_mask[mask]:
                safe_order_count[new_mask] += safe_order_count[mask]

    # 最小累计换口 DP；并列保留字典序最小序列。
    best_cost = [None] * size
    best_seq = [None] * size
    best_cost[0] = 0
    best_seq[0] = ()
    for mask in range(size):
        if best_cost[mask] is None or not safe_mask[mask]:
            continue
        for i in range(n):
            bit = 1 << i
            if mask & bit or dep_mask[i] & ~mask:
                continue
            new_mask = mask | bit
            if not safe_mask[new_mask]:
                continue
            changed = _switch_delta(frames[mask], frames[new_mask], spec['key_flows'])
            cost = best_cost[mask] + len(changed)
            seq = best_seq[mask] + (actions[i]['id'],)
            if (best_cost[new_mask] is None or cost < best_cost[new_mask]
                    or (cost == best_cost[new_mask] and seq < best_seq[new_mask])):
                best_cost[new_mask] = cost
                best_seq[new_mask] = seq

    full = size - 1
    initial_step = _step(0, None, [], frames[0], [], 0)
    result = {
        'model': 'cq-cutover-1',
        'tick': tick,
        'spec': {
            'actions': [{k: v for k, v in a.items() if k != 'after'} | {'after': a['after']}
                        for a in actions],
            'dependencies': spec['dependencies'],
            'key_flows': spec['key_flows'],
            'hash': spec['hash'], 'min_links': spec['min_links'],
        },
        'initial': initial_step,
        'summary': {
            'action_count': n,
            'key_flow_count': len(spec['key_flows']),
            'compliant_orders': order_count[full],
            'safe_complete_orders': safe_order_count[full],
            'best_switch_count': best_cost[full],
            'stable_tie_break': '最小累计关键流换口次数；并列取动作标识字典序最小序列',
        },
        'feasible': best_cost[full] is not None,
        'best': None,
        'probes': [],
        'infeasible': None,
    }

    if result['feasible']:
        sequence = list(best_seq[full])
        planned = build_steps(spec, base, frames, sequence)
        result['best'] = {'sequence': sequence, 'cost': planned['cost'], 'steps': planned['steps']}

    # 请求自带的次序对照（演示同一首尾、不同中间次序）。
    for probe in spec['probes']:
        simulated = build_steps(spec, base, frames, probe['order'])
        result['probes'].append({
            'name': probe['name'], 'order': probe['order'],
            'compliant': is_compliant(probe['order'], spec),
            'safe': simulated['safe'], 'cost': simulated['cost'],
            'steps': simulated['steps'], 'first_failure': simulated['first_failure'],
        })

    if not result['feasible']:
        result['infeasible'] = _analyze_deadlock(spec, frames, safe_mask, best_seq, best_cost,
                                                 order_count[full])
    return result


def _analyze_deadlock(spec, frames, safe_mask, best_seq, best_cost, total_orders):
    n = len(spec['actions'])
    size = 1 << n
    full = size - 1
    dep_mask = dependency_masks(spec['actions'])

    # 安全可达掩码（存在一条全程安全的前缀到达）。
    reachable = [False] * size
    reachable[0] = safe_mask[0]
    for mask in range(size):
        if not reachable[mask]:
            continue
        for i in range(n):
            bit = 1 << i
            if mask & bit or dep_mask[i] & ~mask:
                continue
            if safe_mask[mask | bit]:
                reachable[mask | bit] = True

    # 死锁前沿：安全前缀之后，每个可执行下一步都进入不安全状态。
    # mask=0（交接初始状态）也是前沿：任何第一个动作都导致中断时，计划从第一步起就封死。
    dead_ends = []
    class_counts = {}
    examples = []

    def note_classes(step_or_failure, weight=1):
        codes = step_or_failure.get('class_codes') or []
        for code in codes:
            class_counts[code] = class_counts.get(code, 0) + weight

    for mask in range(size):
        if mask == full:
            continue
        if not reachable[mask]:
            continue
        ready = [i for i in range(n)
                 if not (mask & (1 << i)) and not (dep_mask[i] & ~mask)]
        blocked_next = []
        for i in ready:
            new_mask = mask | (1 << i)
            if safe_mask[new_mask]:
                continue
            step = _step(0, spec['actions'][i], [], frames[new_mask], [], 0)
            failure = _failure_ref(step, best_seq[mask] + (spec['actions'][i]['id'],)
                                  if best_seq[mask] else [spec['actions'][i]['id']])
            blocked_next.append({
                'action_id': spec['actions'][i]['id'],
                'action_label': spec['actions'][i]['label'],
                'result': {
                    'class_codes': step['class_codes'],
                    'aggregate_status': step['aggregate']['status'],
                    'selected_group': step['aggregate']['selected']['id'] if step['aggregate']['selected'] else None,
                    'pair_counts': step['pair_counts'],
                    'violations': step['violations'],
                },
            })
            note_classes(step)
        if blocked_next:
            prefix_seq = list(best_seq[mask]) if best_seq[mask] is not None else []
            prefix_step = _step(0, None, prefix_seq, frames[mask], [], 0)
            dead_ends.append({
                'prefix': prefix_seq,
                'prefix_cost': best_cost[mask],
                'state': {
                    'class_codes': prefix_step['class_codes'],
                    'aggregate_status': prefix_step['aggregate']['status'],
                    'selected_group': prefix_step['aggregate']['selected']['id'] if prefix_step['aggregate']['selected'] else None,
                    'pair_counts': prefix_step['pair_counts'],
                    'key_flows': prefix_step['key_flows'],
                },
                'blocked_next': blocked_next,
            })
            if len(examples) < MAX_FAILURE_EXAMPLES:
                examples.append({'kind': 'dead_end', 'prefix': prefix_seq,
                                 'blocked_next': [item['action_id'] for item in blocked_next]})

    # 扫描全部（或有界截断的）合规顺序，收集每条顺序的首个失败点。
    scanned = 0
    truncated = False
    signature_counts = {}
    signature_example = {}
    for order in _topological_orders(spec, ORDER_SCAN_LIMIT):
        scanned += 1
        mask = 0
        failure_step = None
        for position, aid in enumerate(order, start=1):
            i = spec['action_ids'].index(aid)
            mask |= 1 << i
            if not safe_mask[mask]:
                failure_step = _step(position, spec['actions'][i], list(order[:position]),
                                     frames[mask], [], 0)
                break
        if failure_step is None:
            # 理论上不可行时不应出现全程安全顺序；若出现说明 DP 有误。
            continue
        ref = _failure_ref(failure_step, order)
        note_classes(failure_step)
        signature = tuple(failure_step['class_codes'])
        signature_counts[signature] = signature_counts.get(signature, 0) + 1
        signature_example.setdefault(signature, ref)
        if len(examples) < MAX_FAILURE_EXAMPLES:
            examples.append({'kind': 'order_first_failure', 'order': list(order), 'failure': ref})
    if scanned >= ORDER_SCAN_LIMIT and total_orders > ORDER_SCAN_LIMIT:
        truncated = True

    order_failure_summary = [
        {'class_codes': list(signature),
         'titles': [STATUS_TITLES.get(code, code) for code in signature],
         'order_count': count,
         'example': signature_example[signature]}
        for signature, count in sorted(signature_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    classes = [{'code': code, 'title': STATUS_TITLES.get(code, code), 'count': count}
               for code, count in sorted(class_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {
        'total_compliant_orders': total_orders,
        'orders_scanned': scanned,
        'scan_truncated': truncated,
        'blocker_classes': classes,
        'order_failure_summary': order_failure_summary,
        'dead_ends': dead_ends,
        'failure_examples': examples[:MAX_FAILURE_EXAMPLES],
        'explanation': (
            '没有任何合规拓扑序能让所有中间状态同时满足关键流不中断。'
            'blocker_classes 汇总封死动作的中间状态类别，order_failure_summary 给出每类'
            '首失败签名覆盖的合规顺序数，dead_ends 列出安全前缀之后每个可执行下一步都'
            '会触发的配对/组/容量后果。'
        ),
    }
