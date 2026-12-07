"""离线哈希模式核验与两探针交接规划。

输入是一份已规范化录制（含未被核验的交接抄录哈希）、若干条可信流出口记录，
以及值班员给出的可采流/时刻菜单。引擎只复用既有时间轴、配对选组和确定性哈希
内核，不相信录制里填写的 ``hash``：L2/L3/L4 三种模式都按当刻获选组的发送端
成员序独立投影，再用可信记录做候选消去。

输出严格区分三类情况：

* ``missing``   缺测：记录没有带回实见出口，不约束任何模式；
* ``explained`` 可解释：至少一个模式预测与实见出口一致；若多个模式落在同一
  出口，则该记录不能把这些模式分开（``matching_modes`` 长度大于 1）；
* ``conflict``  矛盾：流在当刻不活动、获选组未承载，或实见出口不属于当刻
  获选组发送端成员，或三种模式无一能解释该出口。

补查规划只有两个采集动作，且同一采集时段（``slot``）只能接一侧：

* 固定交接（班前排定两次）：在菜单中选两个不同时段的点，枚举全部联合读数
  分支，按 ``(最坏残余组合数, -当班唯一确认数, 稳定标识)`` 选优；
* 自适应交接（看完首条再定末段）：先选首探点，对每种首条读数分别在预留
  末时段的两侧候选项中按同一规则选末探点，给出完整决策树。

所有枚举按模式顺序与标识排序，结果带规范化指纹，可独立复算。
"""
from itertools import product

from .canonical import identifier
from .hashing import bucket
from .ports import SIDES
from .policy import normalize as normalize_policy
from .replay import frames
from .values import InputError, choice, number, obj, rows, token

SCHEMA = 'cq-attribution-1'
MODE_ORDER = ('l2', 'l3', 'l4')
MODE_NAMES = {
    'l2': 'L2 二层（源/目的 MAC）',
    'l3': 'L3 三层（源/目的 IP）',
    'l4': 'L4 四层（IP+协议+源/目的端口）',
}

CONFLICT_TEXT = {
    'flow_inactive': '录入时刻不在该流的活动区间 [start, end) 内',
    'group_no_group': '当刻没有任何候选聚合组，活动流没有合法落点',
    'group_below_min': '当刻获选组成员数低于最少成员数，组未承载',
    'egress_not_member': '实见出口不在当刻获选组的该发送端成员列表中',
    'no_mode_explains': '实见出口虽是组成员，但 L2/L3/L4 在该成员序下都不映射到它',
}


def combo_key(combo):
    return (MODE_ORDER.index(combo['west']), MODE_ORDER.index(combo['east']))


def combo_id(combo):
    return f"{combo['west']}+{combo['east']}"


def normalize_evidence(raw, record):
    """规范化可信出口记录；``port`` 为 null/缺省表示缺测。"""
    flows = {flow['id']: flow for flow in record['flows']}
    registered = {(port['side'], port['port']) for port in record['ports']}
    evidence = []
    seen_ids = set()
    for index, row in enumerate(rows(raw or [], '出口记录', limit=200), start=1):
        row = obj(row, '出口记录')
        eid = token(row.get('id') or f'e{index}', '出口记录标识')
        if eid in seen_ids:
            raise InputError(f'出口记录标识重复：{eid}')
        seen_ids.add(eid)
        tick = number(row.get('tick'), '录入时刻', high=record['horizon'])
        side = choice(row.get('side'), '发送端', SIDES)
        flow_id = token(row.get('flow'), '流标识')
        if flow_id not in flows:
            raise InputError(f'出口记录 {eid} 引用了录制中不存在的流 {flow_id}')
        flow = flows[flow_id]
        if flow['side'] != side:
            raise InputError(
                f'出口记录 {eid} 的发送端为 {side}，但流 {flow_id} 属于 {flow["side"]} 方向')
        if 'port' not in row or row.get('port') is None:
            observed = None
        else:
            observed = token(row.get('port'), '实见出口')
            if (side, observed) not in registered:
                raise InputError(f'出口记录 {eid} 的实见出口 {observed} 未在 {side} 端端口清单登记')
        evidence.append({
            'id': eid, 'tick': tick, 'side': side, 'flow': flow_id, 'observed': observed,
        })
    return sorted(evidence, key=lambda e: (e['tick'], e['side'], e['flow'], e['id']))


def normalize_menu(raw, record):
    """规范化值班员给出的可采点；补查只能使用这里列出的点。"""
    flows = {flow['id']: flow for flow in record['flows']}
    menu = []
    seen_ids = set()
    seen_slots = {}
    for index, row in enumerate(rows(raw or [], '可采点', limit=200), start=1):
        row = obj(row, '可采点')
        mid = token(row.get('id') or f'm{index}', '可采点标识')
        if mid in seen_ids:
            raise InputError(f'可采点标识重复：{mid}')
        seen_ids.add(mid)
        tick = number(row.get('tick'), '可采时刻', high=record['horizon'])
        side = choice(row.get('side'), '可采端', SIDES)
        flow_id = token(row.get('flow'), '可采流标识')
        if flow_id not in flows:
            raise InputError(f'可采点 {mid} 引用了录制中不存在的流 {flow_id}')
        if flows[flow_id]['side'] != side:
            raise InputError(f'可采点 {mid} 的端 {side} 与流 {flow_id} 方向不一致')
        slot = token(row.get('slot') or f'tick-{tick}', '采集时段标识')
        menu.append({'id': mid, 'slot': slot, 'tick': tick, 'side': side, 'flow': flow_id})
        seen_slots.setdefault(slot, []).append(mid)
    return sorted(menu, key=lambda item: (item['tick'], item['side'], item['flow'], item['id']))


def normalize_campaign(raw, menu):
    campaign = obj(raw or {}, '采集安排') if raw is not None else {}
    final_slot = campaign.get('final_slot')
    if final_slot is not None:
        final_slot = token(final_slot, '末采集时段')
        if not any(item['slot'] == final_slot for item in menu):
            raise InputError(f'末采集时段 {final_slot} 不在值班员可采菜单中')
    first = campaign.get('first')
    if first is not None:
        first = token(first, '首探点标识')
        if not any(item['id'] == first for item in menu):
            raise InputError(f'指定首探点 {first} 不在可采菜单中')
    return {'final_slot': final_slot, 'first': first}


class Projector:
    """按时刻缓存获选组上下文与逐模式落点。"""

    def __init__(self, record):
        self.record = record
        self.policy = normalize_policy({}, record)
        self._contexts = {}

    def context(self, tick):
        if tick not in self._contexts:
            frame = next(frames(self.record, self.policy, [tick]))
            aggregate = frame['aggregate']
            selected = aggregate['selected']
            members = selected['members'] if aggregate['status'] == 'up' else []
            ports = {
                side: [pair[side] for pair in sorted(members, key=lambda pair: pair[side])]
                for side in SIDES
            }
            self._contexts[tick] = {
                'status': aggregate['status'],
                'group_id': selected['id'] if selected else None,
                'min_links': aggregate['min_links'],
                'member_count': len(members),
                'ports': ports,
            }
        return self._contexts[tick]

    def mode_predictions(self, item_or_record, flow):
        """返回 (context, active, predictions)；predictions 为 mode->{bucket,port}。"""
        tick = item_or_record['tick']
        side = item_or_record['side']
        context = self.context(tick)
        active = flow['start'] <= tick < flow['end']
        predictions = {}
        if active and context['status'] == 'up':
            ports = context['ports'][side]
            for mode in MODE_ORDER:
                slot = bucket(flow, mode, len(ports))
                predictions[mode] = {'bucket': slot, 'port': ports[slot]}
        return context, active, predictions


def partition_of(predictions):
    """把三种模式按预测出口分组，给出该点的读数分区。"""
    cells = {}
    for mode in MODE_ORDER:
        if mode in predictions:
            cells.setdefault(predictions[mode]['port'], []).append(mode)
    return [{'port': port, 'modes': modes}
            for port, modes in sorted(cells.items(), key=lambda kv: kv[0])]


def evaluate_record(record, evidence, projector):
    flow = {f['id']: f for f in record['flows']}[evidence['flow']]
    base = {
        'id': evidence['id'], 'tick': evidence['tick'], 'side': evidence['side'],
        'flow': evidence['flow'], 'observed': evidence['observed'],
        'flow_interval': [flow['start'], flow['end']],
    }
    if evidence['observed'] is None:
        context = projector.context(evidence['tick'])
        return {
            **base, 'verdict': 'missing', 'reason': None,
            'title': '缺测：该记录未带回实见出口，不排除任何模式',
            'group_status': context['status'], 'group_id': context['group_id'],
            'member_ports': context['ports'][evidence['side']],
            'active': flow['start'] <= evidence['tick'] < flow['end'],
            'matching_modes': [], 'modes': [], 'partition': [], 'separates': False,
        }

    context, active, predictions = projector.mode_predictions(evidence, flow)
    ports = context['ports'][evidence['side']]
    result = {
        **base, 'group_status': context['status'], 'group_id': context['group_id'],
        'member_ports': ports, 'active': active,
    }
    if not active:
        return {**result, 'verdict': 'conflict', 'reason': 'flow_inactive',
                'title': CONFLICT_TEXT['flow_inactive'], 'matching_modes': [],
                'modes': [], 'partition': [], 'separates': False}
    if context['status'] != 'up':
        reason = 'group_below_min' if context['status'] == 'below_min' else 'group_no_group'
        return {**result, 'verdict': 'conflict', 'reason': reason,
                'title': f"{CONFLICT_TEXT[reason]}（获选组 {context['group_id']}，"
                         f"成员 {context['member_count']}，门槛 {context['min_links']}）",
                'matching_modes': [], 'modes': [], 'partition': partition_of(predictions),
                'separates': bool(partition_of(predictions) and len(partition_of(predictions)) > 1)}
    if evidence['observed'] not in ports:
        return {**result, 'verdict': 'conflict', 'reason': 'egress_not_member',
                'title': f"{CONFLICT_TEXT['egress_not_member']}（{evidence['side']} 端有序成员："
                         f"{'、'.join(ports)}）", 'matching_modes': [],
                'modes': _mode_rows(predictions, evidence['observed']),
                'partition': partition_of(predictions), 'separates': len(partition_of(predictions)) > 1}

    mode_rows = _mode_rows(predictions, evidence['observed'])
    matching = [row['mode'] for row in mode_rows if row['matches']]
    if not matching:
        return {**result, 'verdict': 'conflict', 'reason': 'no_mode_explains',
                'title': CONFLICT_TEXT['no_mode_explains'], 'matching_modes': [],
                'modes': mode_rows, 'partition': partition_of(predictions),
                'separates': len(partition_of(predictions)) > 1}
    partition = partition_of(predictions)
    return {
        **result, 'verdict': 'explained', 'reason': None,
        'title': ('可解释：%s 与实见出口一致' % '、'.join(MODE_NAMES[m].split('（')[0] for m in matching)),
        'matching_modes': matching, 'modes': mode_rows, 'partition': partition,
        'separates': len(matching) > 1,
        'collision_note': '多个模式在该点映射到同一出口，本条记录不能区分它们' if len(matching) > 1 else None,
    }


def _mode_rows(predictions, observed):
    rows_out = []
    for mode in MODE_ORDER:
        pred = predictions.get(mode)
        rows_out.append({
            'mode': mode, 'mode_name': MODE_NAMES[mode],
            'bucket': pred['bucket'] if pred else None,
            'predicted_port': pred['port'] if pred else None,
            'matches': bool(pred and pred['port'] == observed),
            'exclusion': None if not pred or pred['port'] == observed
            else f"{MODE_NAMES[mode].split('（')[0]} 键在该成员序下落到 {pred['port']}，"
                 f"与实见 {observed} 不符（桶位 {pred['bucket']}）",
        })
    return rows_out


def point_model(record, item, projector):
    """菜单可采点的可投影性与读数分区。"""
    flow = {f['id']: f for f in record['flows']}[item['flow']]
    context, active, predictions = projector.mode_predictions(item, flow)
    model = {
        'id': item['id'], 'slot': item['slot'], 'tick': item['tick'], 'side': item['side'],
        'flow': item['flow'], 'flow_interval': [flow['start'], flow['end']],
        'feasible': False, 'infeasible_reason': None,
        'group_status': context['status'], 'group_id': context['group_id'],
        'member_ports': context['ports'][item['side']],
        'active': active, 'partition': [], 'port_of': {},
    }
    if not active:
        model['infeasible_reason'] = 'flow_inactive'
        model['reason_text'] = CONFLICT_TEXT['flow_inactive']
        return model
    if context['status'] != 'up':
        model['infeasible_reason'] = 'group_' + context['status']
        model['reason_text'] = CONFLICT_TEXT.get(model['infeasible_reason'], '获选组未承载')
        return model
    model['feasible'] = True
    model['partition'] = partition_of(predictions)
    model['port_of'] = {mode: predictions[mode]['port'] for mode in MODE_ORDER if mode in predictions}
    return model


def all_combos(west, east):
    return [{'west': w, 'east': e} for w, e in product(west, east)]


def branch_table(combos, probes, models):
    """按探针读数签名把候选组合分组为分支。"""
    groups = {}
    for combo in combos:
        readings = []
        signature = []
        for probe in probes:
            port = models[probe['id']]['port_of'][combo[probe['side']]]
            readings.append({'item': probe['id'], 'slot': probe['slot'], 'tick': probe['tick'],
                             'side': probe['side'], 'port': port})
            signature.append((probe['id'], port))
        key = tuple(signature)
        groups.setdefault(key, {'readings': readings, 'combos': []})['combos'].append(combo)
    branches = []
    for key in sorted(groups, key=lambda sig: sig):
        members = sorted(groups[key]['combos'], key=combo_key)
        branches.append({
            'readings': groups[key]['readings'],
            'combos': members,
            'combo_keys': [combo_id(c) for c in members],
            'size': len(members),
            'confirmed': len(members) == 1,
            'west_survivors': [m for m in MODE_ORDER if any(c['west'] == m for c in members)],
            'east_survivors': [m for m in MODE_ORDER if any(c['east'] == m for c in members)],
            'left_for_next_shift': len(members) > 1,
        })
    return branches


def plan_metrics(branches, base_count):
    worst = max((branch['size'] for branch in branches), default=0)
    confirmed = sum(1 for branch in branches if branch['confirmed'])
    return {'worst': worst, 'confirmed': confirmed, 'base_count': base_count}


def pair_key(pair):
    return tuple(sorted(item['id'] for item in pair))


def build_fixed_plan(menu, models, base_combos):
    feasible = [item for item in menu if models[item['id']]['feasible']]
    ranked = []
    best = None
    for i, first in enumerate(feasible):
        for second in feasible[i + 1:]:
            if first['slot'] == second['slot']:
                continue  # 同一采集时段只能接一侧，两个动作不得共用时段
            ordered = sorted((first, second), key=lambda item: (item['tick'], item['id']))
            branches = branch_table(base_combos, ordered, models)
            metrics = plan_metrics(branches, len(base_combos))
            entry = {
                'action_ids': [item['id'] for item in ordered],
                'actions': ordered,
                'slot_pair': [item['slot'] for item in ordered],
                **metrics,
                'stable_key': pair_key(ordered),
            }
            ranked.append(entry)
            choice = (metrics['worst'], -metrics['confirmed'], entry['stable_key'])
            if best is None or choice < best['_choice']:
                best = {**entry, 'branches': branches, '_choice': choice}
    ranked.sort(key=lambda entry: (entry['worst'], -entry['confirmed'], entry['stable_key']))
    if best is None:
        return {'available': False, 'reason': '菜单中没有两个分属不同采集时段的可采点', 'ranked': []}
    best.pop('_choice')
    return {
        'available': True,
        'rule': {'primary': '最小化所有读数分支中最坏的残余两端组合数',
                 'tie_break': '最坏值相同时，让更多原候选组合在当班被唯一确认',
                 'stability': '再按可采点标识的规范序裁决，输出带指纹可复算'},
        'best': best,
        'ranked': [{k: v for k, v in entry.items() if k not in ('actions',)}
                   for entry in ranked],
    }


def choose_single_probe(cond_combos, candidates, models):
    """在给定条件候选集上选一个末探点，返回 (chosen_entry, options)。"""
    options = []
    chosen = None
    for probe in candidates:
        branches = branch_table(cond_combos, [probe], models)
        metrics = plan_metrics(branches, len(cond_combos))
        entry = {'item_id': probe['id'], 'slot': probe['slot'], 'tick': probe['tick'],
                 'side': probe['side'], 'flow': probe['flow'], **metrics,
                 'stable_key': probe['id'], 'branches': branches}
        options.append({k: v for k, v in entry.items() if k != 'branches'})
        choice = (metrics['worst'], -metrics['confirmed'], probe['id'])
        if chosen is None or choice < chosen['_choice']:
            chosen = {**entry, '_choice': choice}
    options.sort(key=lambda opt: (opt['worst'], -opt['confirmed'], opt['stable_key']))
    chosen.pop('_choice')
    return chosen, options


def build_adaptive_plan(menu, models, base_combos, campaign):
    feasible = [item for item in menu if models[item['id']]['feasible']]
    final_slot = campaign['final_slot']
    forced_first = campaign['first']

    if final_slot is not None:
        final_items = [item for item in menu if item['slot'] == final_slot]
        final_tick = min(item['tick'] for item in final_items)
    else:
        final_tick = None

    if forced_first is not None:
        first_candidates = [item for item in feasible if item['id'] == forced_first]
        if not first_candidates:
            raise InputError('指定的首探点不可投影（流不活动或获选组未承载）')
    elif final_slot is not None:
        # 首采发生在预留末时段之前；同一时段只能接一侧，末时段内部是二选一。
        first_candidates = [item for item in feasible
                            if item['slot'] != final_slot and item['tick'] < final_tick]
    else:
        first_candidates = list(feasible)

    def second_candidates(first):
        if final_slot is not None:
            return [item for item in feasible if item['slot'] == final_slot]
        # 没有预留时段时，末探只能选不同于首探时段、且时刻不早于首探的点。
        return [item for item in feasible
                if item['slot'] != first['slot'] and item['tick'] >= first['tick']]

    ranked_first = []
    best = None
    for first in sorted(first_candidates, key=lambda item: item['id']):
        # 首探读数分组（条件分支）
        first_branches = branch_table(base_combos, [first], models)
        policy = []
        total_confirmed = 0
        worst_policy = 0
        for branch in first_branches:
            reading = branch['readings'][0]
            cond = branch['combos']
            seconds = second_candidates(first)
            if not seconds:
                decision = None
                options = []
                chosen = None
                q2_branches = []
                worst2 = len(cond)
                confirmed2 = 0
            else:
                chosen, options = choose_single_probe(cond, seconds, models)
                decision = {k: chosen[k] for k in
                            ('item_id', 'slot', 'tick', 'side', 'flow', 'worst', 'confirmed')}
                q2_branches = chosen['branches']
                worst2 = chosen['worst']
                confirmed2 = chosen['confirmed']
            total_confirmed += confirmed2
            worst_policy = max(worst_policy, worst2)
            policy.append({
                'first_reading': reading,
                'first_cell_modes': branch['combo_keys'] and sorted(
                    {c[first['side']] for c in cond}, key=MODE_ORDER.index),
                'conditional_combo_keys': branch['combo_keys'],
                'conditional_count': len(cond),
                'decision': decision,
                'options': options,
                'branches': q2_branches,
                'worst_after_final': worst2,
                'confirmed_in_branch': confirmed2,
            })
        entry = {
            'first_id': first['id'], 'first': first,
            'metrics': {'worst': worst_policy, 'confirmed': total_confirmed,
                        'base_count': len(base_combos)},
            'policy': policy,
            'stable_key': first['id'],
        }
        ranked_first.append({'first_id': first['id'],
                             'metrics': entry['metrics'], 'stable_key': first['id']})
        choice = (worst_policy, -total_confirmed, first['id'])
        if best is None or choice < best['_choice']:
            best = {**entry, '_choice': choice}
    ranked_first.sort(key=lambda entry: (entry['metrics']['worst'],
                                         -entry['metrics']['confirmed'], entry['stable_key']))
    if best is None:
        return {'available': False,
                'reason': '没有可作为首探的可采点（或预留末时段没有可采点）',
                'campaign': campaign, 'ranked_first': []}
    best.pop('_choice')
    return {
        'available': True,
        'campaign': campaign,
        'rule': {'primary': '对每种首条读数，选择使条件残余最坏组合数最小的末探点；'
                             '首探选择再最小化所有首读数分支的最坏值',
                 'tie_break': '最坏值相同时最大化整棵决策树当班可唯一确认的原组合数',
                 'stability': '读数与候选均按规范序枚举，标识破并，结果带指纹可复算'},
        'best': best,
        'ranked_first': ranked_first,
    }


def switch_demo_focus(adaptive):
    """若自适应决策树中不同首读数会把末段接到不同端，给出换组演示焦点。"""
    if not adaptive.get('available'):
        return None
    best = adaptive['best']
    policy = best['policy']
    sides = {}
    for node in policy:
        decision = node['decision']
        if decision:
            sides.setdefault(decision['side'], []).append(node['first_reading']['port'])
    if len(sides) < 2:
        return None
    branches = []
    for node in policy:
        decision = node['decision'] or {}
        confirmed_keys = [key for branch in node['branches'] if branch['confirmed']
                          for key in branch['combo_keys']]
        leftover = sum(1 for branch in node['branches'] if branch['left_for_next_shift'])
        branches.append({
            'first_port': node['first_reading']['port'],
            'first_side': best['first']['side'],
            'first_modes': node['first_cell_modes'],
            'final_item': decision.get('item_id'),
            'final_side': decision.get('side'),
            'final_flow': decision.get('flow'),
            'worst_after_final': node['worst_after_final'],
            'confirmed_combo_keys': sorted(confirmed_keys),
            'unresolved_branch_count': leftover,
            'branches': node['branches'],
        })
    return {
        'headline': '首条读数不同，最后一个采集时段改接另一侧',
        'first_item': best['first']['id'],
        'flips_side': True,
        'branches': branches,
    }


def analyze(record, evidence_raw=None, menu_raw=None, campaign_raw=None):
    evidence = normalize_evidence(evidence_raw, record)
    menu = normalize_menu(menu_raw, record)
    campaign = normalize_campaign(campaign_raw, menu)
    projector = Projector(record)

    evidence_report = [evaluate_record(record, ev, projector) for ev in evidence]
    models = {item['id']: point_model(record, item, projector) for item in menu}

    surviving = {}
    claimed_state = {}
    for side in SIDES:
        modes = list(MODE_ORDER)
        explained = [row for row in evidence_report
                     if row['verdict'] == 'explained' and row['side'] == side]
        for row in explained:
            modes = [m for m in modes if m in row['matching_modes']]
        surviving[side] = modes
        claimed = record['hash'][side]
        if claimed not in modes:
            claimed_state[side] = 'ruled_out'
        elif len(modes) == 1 and modes[0] == claimed:
            claimed_state[side] = 'confirmed'
        else:
            claimed_state[side] = 'still_possible'

    matrix = all_combos(surviving['west'], surviving['east'])
    residual = matrix
    all_nominal = all_combos(MODE_ORDER, MODE_ORDER)
    for combo in all_nominal:
        combo['survives'] = combo['west'] in surviving['west'] and combo['east'] in surviving['east']
    candidate_matrix = all_nominal

    conflicts = [row for row in evidence_report if row['verdict'] == 'conflict']
    missing = [row for row in evidence_report if row['verdict'] == 'missing']
    consistent = not conflicts

    base_combos = [{'west': c['west'], 'east': c['east']} for c in residual]
    fixed = build_fixed_plan(menu, models, base_combos) if menu else {
        'available': False, 'reason': '值班员未给出可采点菜单', 'ranked': []}
    adaptive = build_adaptive_plan(menu, models, base_combos, campaign) if menu else {
        'available': False, 'reason': '值班员未给出可采点菜单', 'campaign': campaign,
        'ranked_first': []}

    report = {
        'schema': SCHEMA,
        'capture_id': identifier(record),
        'capture_title': record['title'],
        'recorded_hash': dict(record['hash']),
        'claimed_state': claimed_state,
        'consistent': consistent,
        'evidence_summary': {
            'total': len(evidence_report),
            'explained': sum(1 for r in evidence_report if r['verdict'] == 'explained'),
            'missing': len(missing),
            'conflict': len(conflicts),
            'indistinguishable_records': sum(
                1 for r in evidence_report if r.get('separates') and r['verdict'] == 'explained'
                and len(r['matching_modes']) > 1),
        },
        'evidence': evidence_report,
        'side_candidates': {
            side: {'surviving': surviving[side],
                   'ruled_out': [m for m in MODE_ORDER if m not in surviving[side]],
                   'claimed': record['hash'][side], 'claimed_state': claimed_state[side]}
            for side in SIDES
        },
        'candidate_matrix': candidate_matrix,
        'residual_combos': residual,
        'residual_count': len(residual),
        'menu': [models[item['id']] for item in menu],
        'campaign': campaign,
        'fixed': fixed,
        'adaptive': adaptive,
        'switch_demo': switch_demo_focus(adaptive),
    }
    report['fingerprint'] = identifier(report)
    return report


def _print_text(report):
    lines = []
    add = lines.append
    add(f"合缆 · 哈希模式离线核验报告  {report['capture_title']}")
    add(f"录制指纹 {report['capture_id'][:16]}…  报告指纹 {report['fingerprint'][:16]}…")
    add(f"交接抄录模式：西 {report['recorded_hash']['west']} / 东 {report['recorded_hash']['east']}"
        f"（状态：西 {report['claimed_state']['west']}，东 {report['claimed_state']['east']}）")
    summary = report['evidence_summary']
    add(f"记录 {summary['total']} 条：可解释 {summary['explained']}，缺测 {summary['missing']}，"
        f"矛盾 {summary['conflict']}；模式不可分记录 {summary['indistinguishable_records']} 条；"
        f"整体一致={'是' if report['consistent'] else '否'}")
    add('')
    add('一、逐条出口记录核验')
    for row in report['evidence']:
        add(f"  [{row['id']}] t={row['tick']} {row['side']} 流 {row['flow']} "
            f"实见={row['observed']} → {row['verdict']}" + (f" / {row['reason']}" if row.get('reason') else ''))
        add(f"      {row['title']}")
        for mode in row.get('modes', []):
            mark = '✓' if mode['matches'] else '×'
            add(f"      {mark} {mode['mode']:<2} 桶位={mode['bucket']} 预测出口={mode['predicted_port']}")
            if mode['exclusion']:
                add(f"        排除依据：{mode['exclusion']}")
    add('')
    add('二、两端残余候选')
    for side in SIDES:
        info = report['side_candidates'][side]
        add(f"  {side}：残余 {info['surviving']}；排除 {info['ruled_out']}；"
            f"抄录 {info['claimed']}={info['claimed_state']}")
    add('  残余两端组合：' + '、'.join(combo_id(c) for c in report['residual_combos'])
        + f"（{report['residual_count']} 种）")
    add('')
    fixed = report['fixed']
    add('三、固定交接（班前排定两次采集）')
    if not fixed['available']:
        add(f"  不可行：{fixed['reason']}")
    else:
        best = fixed['best']
        add('  安排：' + ' → '.join(f"{a['id']}@t{a['tick']}/{a['side']}/{a['flow']}（时段 {a['slot']}）"
                                   for a in best['actions']))
        add(f"  最坏残余 {best['worst']} 种组合；当班可唯一确认 {best['confirmed']}/{best['base_count']} 个原组合")
        for branch in best['branches']:
            readings = '，'.join(f"{r['item']}={r['port']}" for r in branch['readings'])
            add(f"    读数 {readings} → {branch['combo_keys']} "
                f"{'【当班确认】' if branch['confirmed'] else '【留下班】'}")
    add('')
    adaptive = report['adaptive']
    add('四、自适应交接（看完首条再定最后时段）')
    if not adaptive['available']:
        add(f"  不可行：{adaptive['reason']}")
    else:
        best = adaptive['best']
        add(f"  首探：{best['first']['id']}@t{best['first']['tick']}/{best['first']['side']}/{best['first']['flow']}"
            f"（预留末时段 {adaptive['campaign']['final_slot'] or '任意'}）")
        add(f"  整树最坏残余 {best['metrics']['worst']}；当班可确认 {best['metrics']['confirmed']}"
            f"/{best['metrics']['base_count']}")
        for node in best['policy']:
            r = node['first_reading']
            d = node['decision'] or {}
            add(f"    首读 {r['item']}={r['port']}（模式格 {node['first_cell_modes']}，"
                f"条件候选 {node['conditional_combo_keys']}）")
            add(f"      → 末段改接 {d.get('side')} 端 {d.get('item_id')}（t{d.get('tick')}，流 {d.get('flow')}）"
                f"；该分支最坏残余 {node['worst_after_final']}，可确认 {node['confirmed_in_branch']}")
            for branch in node['branches']:
                readings = '，'.join(f"{x['item']}={x['port']}" for x in branch['readings'])
                add(f"          末读 {readings} → {branch['combo_keys']} "
                    f"{'【当班确认】' if branch['confirmed'] else '【留下班】'}")
    demo = report.get('switch_demo')
    if demo and demo.get('flips_side'):
        add('')
        add('五、换组区分演示（首读不同 → 末时段改接另一侧）')
        for branch in demo['branches']:
            add(f"  首读 {branch['first_port']}（{branch['first_side']}端模式格 {branch['first_modes']}）"
                f" → 末段接 {branch['final_side']} 端 {branch['final_item']}")
            add(f"    当班可确认组合：{branch['confirmed_combo_keys'] or '无'}；"
                f"仍有 {branch['unresolved_branch_count']} 个读数分支留给下班")
    return '\n'.join(lines)


def main(argv=None):
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description='哈希模式离线核验与补查规划')
    parser.add_argument('command', choices=('demo',))
    parser.add_argument('--task', default=str(Path(__file__).resolve().parents[1]
                                              / 'examples' / 'attribution-task.json'))
    parser.add_argument('--json', action='store_true', help='输出完整 JSON 报告')
    args = parser.parse_args(argv)
    task = json.loads(Path(args.task).read_text(encoding='utf-8'))
    from .capture import normalize as normalize_capture
    raw_capture = task['capture'] if 'capture' in task else task
    record = normalize_capture(raw_capture)  # 与 HTTP 入口同一规范化内核，指纹可对账
    report = analyze(record, task.get('evidence'), task.get('menu'), task.get('campaign'))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(_print_text(report))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
