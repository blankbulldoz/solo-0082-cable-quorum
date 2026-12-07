"""双端计数错峰核验：自然窗口总量 + 速率上限下的差值范围与切点结论。

模型只使用已规范化录制中的整数秒与累计字节：

* 选定一对互指端口和发送方向（``west`` 表示西端 TX 发、东端 RX 收）。
* 每端以同端口相邻采样构成自然窗口；同采集代且单调的窗口才有已知总量。
* 核验区间 ``[start, end)`` 与切点 ``cut`` 把窗口切成原子段；原子段受方向
  速率上限约束（``speed`` Mbps -> ``speed * 125000`` 字节/秒）。
* 一个自然窗口内总量 ``delta`` 已知、分布未知。对任意查询区段，其字节量的
  紧界由“本区容量”和“窗口其余部分容量”做有界分配得到。
* 整段差值 ``D = 发送字节 - 接收字节`` 的范围由两端紧界相减得到；
  切点两侧满足 ``D = D左 + D右``。据此把“必有一段超差”的合取结论与
  “能否指认某一段必超”的归属结论分开输出。

只有配对在整个区间可连续确认、两端窗口有效且证据覆盖区间时 ``signable``
才为真；复位、下降、配对更换、缺锚样、容量冲突都会留下带影响范围和原始
样本的问题记录。
"""
from bisect import bisect_left, bisect_right

from .canonical import identifier
from .capture import normalize as normalize_capture
from .clock import observation_index
from .values import InputError, choice, number, obj, token

MODEL = 'cq-reconcile-1'
BYTE_CAP_PER_MBPS = 125_000  # 1 Mbps = 10^6 bit/s = 125_000 byte/s


# ---------------------------------------------------------------------------
# 请求规范化
# ---------------------------------------------------------------------------

def _tolerance(raw_tol, flat_left, flat_right):
    if isinstance(raw_tol, dict):
        left = raw_tol.get('left_bytes', raw_tol.get('left', raw_tol.get('left_mb')))
        right = raw_tol.get('right_bytes', raw_tol.get('right', raw_tol.get('right_mb')))
    else:
        left, right = None, None
    if left is None:
        left = flat_left
    if right is None:
        right = flat_right

    def clean(value, name):
        if value is None or value == '':
            return None
        return number(value, name, low=0, high=2**64 - 1)

    return {'left_bytes': clean(left, '左段容差'), 'right_bytes': clean(right, '右段容差')}


def normalize_query(raw, capture):
    raw = obj(raw, '差值核验请求')
    pair = raw.get('pair') if isinstance(raw.get('pair'), dict) else {}
    interval = raw.get('interval') if isinstance(raw.get('interval'), dict) else {}
    west = raw.get('west') or raw.get('west_port') or pair.get('west') or pair.get('west_port')
    east = raw.get('east') or raw.get('east_port') or pair.get('east') or pair.get('east_port')
    if not isinstance(west, str) or not isinstance(east, str):
        raise InputError('请选择一对西端和东端端口')
    west = token(west, '西端端口')
    east = token(east, '东端端口')
    ports = {(row['side'], row['port']) for row in capture['ports']}
    if ('west', west) not in ports:
        raise InputError('西端端口未登记')
    if ('east', east) not in ports:
        raise InputError('东端端口未登记')

    direction = choice(raw.get('direction', raw.get('send_side', 'west')), '发送方向', ('west', 'east'))
    start = number(interval.get('start', raw.get('start', 0)), '核验起点', high=capture['horizon'])
    end = number(interval.get('end', raw.get('end', capture['horizon'])), '核验终点',
                 low=1, high=capture['horizon'])
    if start >= end:
        raise InputError('核验起点应早于终点')

    cut_value = interval.get('cut', raw.get('cut'))
    cut = None if cut_value is None or cut_value == '' else number(cut_value, '告警切点', high=capture['horizon'])
    if cut is not None and not (start < cut < end):
        raise InputError('告警切点应位于核验区间内部')

    tolerance = _tolerance(raw.get('tolerance'), raw.get('tol_left', raw.get('tolerance_left')),
                         raw.get('tol_right', raw.get('tolerance_right')))
    return {
        'west': west, 'east': east, 'direction': direction,
        'start': start, 'end': end, 'cut': cut, 'tolerance': tolerance,
    }


def query_from_params(query):
    """把 GET 查询字符串转换为核验请求（值均为字符串）。"""
    def first(name, default=None):
        values = query.get(name, [])
        return values[0] if values else default

    def integer(name):
        value = first(name)
        if value in (None, ''):
            return None
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f'{name} 应为整数') from exc

    raw = {
        'west': first('west'), 'east': first('east'),
        'direction': first('direction', 'west'),
        'start': integer('start'), 'end': integer('end'),
        'cut': integer('cut'),
        'tol_left': integer('tol_left') if first('tol_left') not in (None, '') else None,
        'tol_right': integer('tol_right') if first('tol_right') not in (None, '') else None,
    }
    # 容差也支持 tolerance_left / tolerance_right 命名
    if raw['tol_left'] is None:
        raw['tol_left'] = integer('tolerance_left')
    if raw['tol_right'] is None:
        raw['tol_right'] = integer('tolerance_right')
    return raw


# ---------------------------------------------------------------------------
# 配对连续性（钉住所选端口对）
# ---------------------------------------------------------------------------

def _pinned_status(latest, west, east, systems):
    """与 pairing.assess 同构，但核验的是用户显式选定的 (west, east) 对。"""
    lw = latest.get(('west', west))
    le = latest.get(('east', east))
    if lw is None:
        return 'unseen', '西端端口在区间内没有观测'
    if not lw['carrier']:
        return 'down', '西端载波中断'
    if not all(lw[name] for name in ('sync', 'collect', 'distribute')):
        return 'waiting', '西端同步或收发资格未就绪'
    if le is None:
        return 'peer_unknown', '东端端口在区间内没有观测'
    if lw['peer_system'] != systems['east']:
        return 'peer_unknown', '西端声明的对端系统与录制不一致'
    if lw['peer_port'] != east:
        return 'pair_replaced', f"西端当前互指 {lw['peer_port']}，不是选定的 {east}"
    if not le['carrier']:
        return 'peer_down', '东端载波中断'
    if not all(le[name] for name in ('sync', 'collect', 'distribute')):
        return 'peer_waiting', '东端同步或收发资格未就绪'
    if le['peer_system'] != systems['west'] or le['peer_port'] != west:
        return 'peer_mismatch', '东端未互指回选定西端'
    if lw['peer_key'] != le['key'] or le['peer_key'] != lw['key']:
        return 'key_mismatch', '双端聚合键不一致'
    if lw['speed'] != le['speed']:
        return 'speed_mismatch', f"双端速率不同（{lw['speed']} / {le['speed']} Mbps）"
    return 'ready', f"配对连续确认 · {lw['speed']} Mbps"


def pair_continuity(capture, query):
    west, east = query['west'], query['east']
    start, end = query['start'], query['end']
    index = observation_index(capture['observations'])
    event_ticks = sorted(index)
    pair_ticks = {
        tick for tick, batch in index.items()
        if ('west', west) in batch or ('east', east) in batch
    }
    checks_ticks = sorted({start, end} | {t for t in pair_ticks if start <= t <= end})

    latest = {}
    cursor = 0
    checks = []
    raw_issues = []
    for position, tick in enumerate(checks_ticks):
        while cursor < len(event_ticks) and event_ticks[cursor] <= tick:
            latest.update(index[event_ticks[cursor]])
            cursor += 1
        status, detail = _pinned_status(latest, west, east, capture['systems'])
        next_tick = checks_ticks[position + 1] if position + 1 < len(checks_ticks) else end
        span_end = min(end, next_tick)
        check = {'tick': tick, 'status': status, 'detail': detail,
                 'scope': [tick, max(tick, span_end)]}
        checks.append(check)
        if status != 'ready':
            lw = latest.get(('west', west))
            le = latest.get(('east', east))
            raw_issues.append({
                'code': status, 'severity': 'blocker',
                'message': f'配对无法连续确认：{detail}',
                'scope': {'start': tick, 'end': max(tick, span_end)},
                'side': None, 'port': f'{west}↔{east}',
                'samples': [row for row in (lw, le) if row is not None],
            })

    # 同一失配状态在相邻检查点持续时合并为一个影响区间，原始观测按身份去重保留。
    issues = []
    for issue in raw_issues:
        if issues and issues[-1]['code'] == issue['code'] and issues[-1]['scope']['end'] >= issue['scope']['start']:
            previous = issues[-1]
            previous['scope']['end'] = max(previous['scope']['end'], issue['scope']['end'])
            seen = {(row.get('side'), row.get('port'), row.get('tick')) for row in previous['samples']}
            for row in issue['samples']:
                identity = (row.get('side'), row.get('port'), row.get('tick'))
                if identity not in seen:
                    previous['samples'].append(row)
                    seen.add(identity)
        else:
            issues.append(issue)
    return {'continuous': all(c['status'] == 'ready' for c in checks), 'checks': checks, 'issues': issues}


# ---------------------------------------------------------------------------
# 单端自然窗口与区段字节界
# ---------------------------------------------------------------------------

def _speed_timeline(capture, side, port):
    events = sorted(
        (obs['tick'], obs['speed']) for obs in capture['observations']
        if obs['side'] == side and obs['port'] == port
    )
    return events


def _speed_at(events, tick):
    speed = None
    for event_tick, event_speed in events:
        if event_tick <= tick:
            speed = event_speed
        else:
            break
    return speed


def _region_of(atom_start, atom_end, query):
    start, end, cut = query['start'], query['end'], query['cut']
    if atom_start >= start and atom_end <= end:
        if cut is None:
            return 'whole'
        if atom_end <= cut:
            return 'left'
        if atom_start >= cut:
            return 'right'
        # 切点已作为边界插入，理论上不会走到这里
        return 'split'
    return 'overhang'


def _contribution_bounds(delta, atoms, wanted):
    """窗口总量 delta 在一组原子上的分配界。

    atoms: [(length, cap_bytes_per_second, region), ...]
    wanted: 区域标签集合；返回该组字节量的 (low, high) 紧界。
    """
    cap_total = sum(cap * length for length, cap, _ in atoms)
    cap_wanted = sum(cap * length for length, cap, region in atoms if region in wanted)
    low = max(0, delta - (cap_total - cap_wanted))
    high = min(delta, cap_wanted)
    return int(low), int(high)


def _mbps(byte_count, seconds):
    if seconds <= 0:
        return None
    return round(byte_count * 8 / seconds / 1_000_000, 3)


def build_end(capture, query, side, port, metric, role):
    start, end, cut = query['start'], query['end'], query['cut']
    samples = sorted(
        (s for s in capture['counters'] if s['side'] == side and s['port'] == port),
        key=lambda s: s['tick'],
    )
    ticks = [s['tick'] for s in samples]
    events = _speed_timeline(capture, side, port)
    issues = []
    windows = []

    i0 = bisect_right(ticks, start) - 1 if ticks else -1
    i1 = bisect_left(ticks, end) if ticks else -1
    anchor_covered = bool(samples) and i0 >= 0 and i1 < len(samples) and i0 <= i1

    if not samples:
        issues.append({
            'code': 'missing_samples', 'severity': 'blocker',
            'message': f'{side} {port} 没有任何计数采样，区间无证据覆盖',
            'scope': {'start': start, 'end': end}, 'side': side, 'port': port, 'samples': [],
        })
    else:
        if i0 < 0:
            first_tick = samples[0]['tick']
            issues.append({
                'code': 'missing_anchor', 'severity': 'blocker',
                'message': f'{side} {port} 早于核验起点 {start} 没有采样，{start}–{first_tick} 为缺样段',
                'scope': {'start': start, 'end': first_tick}, 'side': side, 'port': port,
                'samples': [samples[0]],
            })
        if i1 >= len(samples):
            last_tick = samples[-1]['tick']
            issues.append({
                'code': 'missing_anchor', 'severity': 'blocker',
                'message': f'{side} {port} 晚于核验终点 {end} 没有采样，{last_tick}–{end} 为缺样段',
                'scope': {'start': last_tick, 'end': end}, 'side': side, 'port': port,
                'samples': [samples[-1]],
            })

    chain = samples[i0:i1 + 1] if anchor_covered else []
    for window_index, (old, new) in enumerate(zip(samples, samples[1:])):
        u, v = old['tick'], new['tick']
        if v <= start or u >= end:
            continue  # 与核验时段不相交的自然窗口不进入证据
        in_chain = anchor_covered and i0 <= window_index < i1
        duration = v - u
        delta = new[metric] - old[metric]
        status = 'measured'
        if old['epoch'] != new['epoch']:
            status = 'reset'
        elif delta < 0:
            status = 'decreased'

        boundary_ticks = {u, v}
        for event_tick, _speed in events:
            if u < event_tick < v:
                boundary_ticks.add(event_tick)
        for boundary in (start, cut, end):
            if boundary is not None and u < boundary < v:
                boundary_ticks.add(boundary)
        edges = sorted(boundary_ticks)

        atoms = []
        cap_conflict = False
        cap_unknown = False
        for left_edge, right_edge in zip(edges, edges[1:]):
            speed = _speed_at(events, left_edge)
            cap = None if speed is None else speed * BYTE_CAP_PER_MBPS
            if cap is None:
                cap_unknown = True
            region = _region_of(left_edge, right_edge, query)
            atoms.append({'start': left_edge, 'end': right_edge, 'length': right_edge - left_edge,
                          'speed_mbps': speed, 'cap_bytes_per_second': cap, 'region': region})

        cap_capacity = sum(a['cap_bytes_per_second'] * a['length'] for a in atoms
                           if a['cap_bytes_per_second'] is not None)
        if status == 'measured' and not cap_unknown and delta > cap_capacity:
            status = 'cap_conflict'
            cap_conflict = True

        usable = status == 'measured'
        bounds = None
        if usable:
            bounds = {
                'whole': _contribution_bounds(delta, [(a['length'], a['cap_bytes_per_second'], a['region'])
                                                       for a in atoms],
                                              {'left', 'right', 'whole'}),
                'left': _contribution_bounds(delta, [(a['length'], a['cap_bytes_per_second'], a['region'])
                                                     for a in atoms], {'left'}),
                'right': _contribution_bounds(delta, [(a['length'], a['cap_bytes_per_second'], a['region'])
                                                       for a in atoms], {'right'}),
            }

        window = {
            'start': u, 'end': v, 'duration': duration,
            'status': status, 'in_chain': in_chain,
            'epoch_old': old['epoch'], 'epoch_new': new['epoch'],
            'delta_bytes': delta if status != 'reset' else None,
            'metric': metric,
            'implied_mbps': _mbps(max(delta, 0), duration) if status in ('measured', 'cap_conflict', 'decreased') else None,
            'cap_mbps': _speed_at(events, u),
            'atoms': atoms,
            'bounds': ({key: {'low': value[0], 'high': value[1]} for key, value in bounds.items()}
                       if bounds else None),
            'raw_old': old, 'raw_new': new,
        }
        windows.append(window)

        if status != 'measured':
            overlap_start = max(u, start)
            overlap_end = min(v, end)
            code = status
            if status == 'reset':
                message = (f'{side} {port} 窗口 [{u},{v}) 采集代 {old["epoch"]}→{new["epoch"]} 变化，'
                           '累计增量不可作为字节证据')
            elif status == 'decreased':
                message = f'{side} {port} 窗口 [{u},{v}) 同代计数下降 {delta}，疑似复位或回绕'
            else:
                message = (f'{side} {port} 窗口 [{u},{v}) 增量 {delta} 字节超过速率上限容量 '
                           f'{cap_capacity} 字节，样本与 {window["cap_mbps"]} Mbps 上限冲突')
            issues.append({
                'code': code, 'severity': 'blocker', 'message': message,
                'scope': {'start': overlap_start, 'end': overlap_end, 'window': [u, v]},
                'side': side, 'port': port, 'samples': [old, new],
            })

    # 签署所需的覆盖只认锚点之间的链路窗口；其余与时段相交的窗口仅作问题证据。
    chain_windows = [w for w in windows if w['in_chain']]
    covered = anchor_covered and bool(chain_windows) and all(w['status'] == 'measured' for w in chain_windows)

    region_bytes = {}
    for region in ('whole', 'left', 'right'):
        if not covered or any(w['bounds'] is None for w in chain_windows):
            region_bytes[region] = None
            continue
        low = sum(w['bounds'][region]['low'] for w in chain_windows)
        high = sum(w['bounds'][region]['high'] for w in chain_windows)
        region_bytes[region] = {'low': int(low), 'high': int(high)}

    return {
        'side': side, 'port': port, 'metric': metric, 'role': role,
        'covered': covered,
        'sample_ticks': ticks,
        'chain_samples': chain,
        'speed_events': [{'tick': t, 'speed': s} for t, s in events],
        'windows': windows,
        'bytes': region_bytes,
        'issues': issues,
    }


def _difference(sender_bytes, receiver_bytes, duration):
    if sender_bytes is None or receiver_bytes is None:
        return None
    low = sender_bytes['low'] - receiver_bytes['high']
    high = sender_bytes['high'] - receiver_bytes['low']
    return {
        'low': int(low), 'high': int(high),
        'low_mbps': _mbps(low, duration) if duration else None,
        'high_mbps': _mbps(high, duration) if duration else None,
    }


# ---------------------------------------------------------------------------
# 切点结论与归属
# ---------------------------------------------------------------------------

def _segment_view(segment_id, title, start, end, sender_end, receiver_end, tolerance):
    sender_bytes = sender_end['bytes'][segment_id]
    receiver_bytes = receiver_end['bytes'][segment_id]
    difference = _difference(sender_bytes, receiver_bytes, end - start)
    tol = tolerance[segment_id + '_bytes']
    view = {
        'id': segment_id, 'title': title, 'start': start, 'end': end,
        'duration': end - start,
        'sender_bytes': sender_bytes, 'receiver_bytes': receiver_bytes,
        'difference': difference, 'tolerance_bytes': tol,
        'must_exceed': False, 'may_exceed': False,
    }
    if difference is not None and tol is not None:
        view['must_exceed'] = difference['low'] > tol
        view['may_exceed'] = difference['high'] > tol
    return view


def _cut_analysis(query, sender_end, receiver_end, whole):
    cut = query['cut']
    if cut is None:
        return None
    left = _segment_view('left', '切点左侧段', query['start'], cut, sender_end, receiver_end,
                         query['tolerance'])
    right = _segment_view('right', '切点右侧段', cut, query['end'], sender_end, receiver_end,
                          query['tolerance'])
    tolerance_sum = None
    tol_l = query['tolerance']['left_bytes']
    tol_r = query['tolerance']['right_bytes']
    if tol_l is not None and tol_r is not None:
        tolerance_sum = tol_l + tol_r

    disjunction = {'guaranteed': None, 'rule': 'evidence_incomplete', 'basis': None,
                   'explanation': '窗口证据不完整，无法判断切点两侧是否必有一段超差。'}
    attribution = {'segment': None, 'status': 'undetermined',
                   'explanation': '证据不足，不能指认必超段。'}

    segments_ready = left['difference'] is not None and right['difference'] is not None
    tolerances_ready = tol_l is not None and tol_r is not None
    if segments_ready and not tolerances_ready:
        disjunction = {
            'guaranteed': None, 'rule': 'missing_tolerance', 'basis': None,
            'explanation': '两段差值范围已算出，但缺少某一段的容差，无法判定超差合取。',
        }
    elif segments_ready and tolerances_ready and whole['difference'] is not None:
        must = [seg['id'] for seg in (left, right) if seg['must_exceed']]
        if must:
            disjunction = {
                'guaranteed': True, 'rule': 'segment_must_exceed',
                'basis': {'must_segments': must},
                'explanation': '存在在所有流量分布下都超过本段容差的区段，因此切点两侧必有一段超差。',
            }
            attribution = {
                'segment': must[0] if len(must) == 1 else 'both',
                'status': 'identified',
                'explanation': ('可直接指认 ' + ('左段' if must[0] == 'left' else '右段')
                               + ' 必超。') if len(must) == 1 else '左右两段都可指认必超。',
            }
        elif whole['difference']['low'] > tolerance_sum:
            disjunction = {
                'guaranteed': True, 'rule': 'whole_exceeds_tolerance_sum',
                'basis': {'whole_low': whole['difference']['low'], 'tolerance_sum': tolerance_sum},
                'explanation': (
                    f"整段发送减接收的下界 {whole['difference']['low']:,} 字节大于两段容差之和 "
                    f"{tolerance_sum:,} 字节；由 D整段 = D左 + D右，任何自然窗口内分布下，"
                    '两段不可能同时不超容差，故至少一段超差。'),
            }
            attribution = {
                'segment': None, 'status': 'cannot_identify',
                'explanation': (
                    '两段的差值紧界都没有整体越过各自容差（左段下界 '
                    f"{left['difference']['low']:,} ≤ {tol_l:,}，右段下界 "
                    f"{right['difference']['low']:,} ≤ {tol_r:,}）；错峰窗口把切点附近的"
                    '字节分布遮住，现有证据只能保证“至少一段超”，不能指认是哪一段。'),
            }
        else:
            disjunction = {
                'guaranteed': None, 'rule': 'not_certified',
                'basis': {'whole_low': whole['difference']['low'], 'tolerance_sum': tolerance_sum},
                'explanation': (
                    f"整段差值下界 {whole['difference']['low']:,} 未超过容差之和 "
                    f"{tolerance_sum:,}，且没有任一段在所有分布下必超；区间界不能证明"
                    '“必有一段超差”，需补样或按段追查。'),
            }
            if any(seg['may_exceed'] for seg in (left, right)):
                attribution = {
                    'segment': None, 'status': 'cannot_identify',
                    'explanation': '至少一段存在超差的合法分布，但没有一段在所有分布下必超。',
                }

    return {
        'cut': cut,
        'tolerance': query['tolerance'],
        'tolerance_sum_bytes': tolerance_sum,
        'segments': [left, right],
        'disjunction': disjunction,
        'attribution': attribution,
    }


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def reconcile(capture, raw):
    query = normalize_query(raw, capture)
    pairing = pair_continuity(capture, query)

    if query['direction'] == 'west':
        sender_side, sender_port, receiver_side, receiver_port = 'west', query['west'], 'east', query['east']
        direction_label = f"西端 {query['west']} 发送 → 东端 {query['east']} 接收（TX→RX）"
    else:
        sender_side, sender_port, receiver_side, receiver_port = 'east', query['east'], 'west', query['west']
        direction_label = f"东端 {query['east']} 发送 → 西端 {query['west']} 接收（TX→RX）"

    sender_end = build_end(capture, query, sender_side, sender_port, 'tx', 'sender')
    receiver_end = build_end(capture, query, receiver_side, receiver_port, 'rx', 'receiver')

    whole_sender = sender_end['bytes']['whole']
    whole_receiver = receiver_end['bytes']['whole']
    whole_difference = _difference(whole_sender, whole_receiver, query['end'] - query['start'])
    whole = {
        'start': query['start'], 'end': query['end'],
        'duration': query['end'] - query['start'],
        'sender_bytes': whole_sender, 'receiver_bytes': whole_receiver,
        'difference': whole_difference,
    }
    cut = _cut_analysis(query, sender_end, receiver_end, whole)

    issues = list(pairing['issues']) + sender_end['issues'] + receiver_end['issues']
    signable = pairing['continuous'] and sender_end['covered'] and receiver_end['covered']
    if not signable and not issues:
        issues.append({'code': 'evidence_incomplete', 'severity': 'blocker',
                       'message': '配对或窗口证据不满足签署条件', 'scope': None,
                       'side': None, 'port': None, 'samples': []})

    speeds = sorted({a['speed_mbps'] for end in (sender_end, receiver_end)
                    for w in end['windows'] for a in w['atoms'] if a['speed_mbps'] is not None})
    return {
        'model': MODEL,
        'query': query,
        'direction_label': direction_label,
        'pair': {'west': query['west'], 'east': query['east'],
                 'systems': capture['systems'], 'speed_mbps': speeds[0] if len(speeds) == 1 else None,
                 'speed_set': speeds},
        'cap': {
            'bytes_per_second_per_mbps': BYTE_CAP_PER_MBPS,
            'sender_cap_bps': (sender_end['speed_events'][-1]['speed'] * BYTE_CAP_PER_MBPS
                               if sender_end['speed_events'] else None),
            'receiver_cap_bps': (receiver_end['speed_events'][-1]['speed'] * BYTE_CAP_PER_MBPS
                                 if receiver_end['speed_events'] else None),
        },
        'signable': signable,
        'pairing': {'continuous': pairing['continuous'], 'checks': pairing['checks']},
        'ends': {'sender': sender_end, 'receiver': receiver_end},
        'whole': whole,
        'cut': cut,
        'issues': issues,
    }


# ---------------------------------------------------------------------------
# 签署件与复算
# ---------------------------------------------------------------------------

def attest(capture, raw):
    result = reconcile(capture, raw)
    if not result['signable']:
        codes = '、'.join(dict.fromkeys(issue['code'] for issue in result['issues'])) or '证据不完整'
        raise InputError(f'差值证据不满足签署条件（{codes}），请先处理下列影响范围与原始样本')
    query = result['query']
    body = {
        'format': 1, 'model': MODEL,
        'capture': capture, 'capture_id': identifier(capture),
        'request': query, 'result': result,
    }
    return {**body, 'id': identifier(body)}


def verify_attestation(raw):
    raw = obj(raw, '差值核验签署件')
    number(raw.get('format'), '签署版本', low=1, high=1)
    if raw.get('model') != MODEL:
        raise InputError('差值核验签署件模型版本不兼容')
    record = normalize_capture(raw.get('capture'))
    expected = attest(record, raw.get('request'))
    if raw != expected:
        raise InputError('差值核验签署件的录制、请求或复算结果不一致')
    return expected
