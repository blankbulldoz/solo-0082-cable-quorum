"""独立签字预言机（independent sign-off oracle）。

本模块只依据 PROJECT_SPEC.md 与 examples/yard.json 所体现的模型契约，用标准库
重新实现“双端资格 -> 组排名 -> 方向哈希落点 -> 容量归集”这条判定链。
它刻意不 import cablequorum 包中的任何模块：发布检查通过真实 HTTP 服务入口取得
公开结果，再与本预言机的逐项预测比对。

哈希契约（冻结于 qa/expectations.json，可供人工一行复算）：
  * 摘要：blake2b，digest_size=8（64 bit），person=b'CableQuorum-v1'
  * 输入：按模式字段顺序用 NUL 连接的字符串
      l2 = src_mac, dst_mac
      l3 = src, dst
      l4 = src, dst, protocol, sport, dport
  * 取整：int.from_bytes(digest, 'big') % 获选列表成员数
  * 列表：获选组内配对按“发送端端口名”升序排列（sorted by pair[side]）
"""
import hashlib

SIDES = ('west', 'east')
OTHER = {'west': 'east', 'east': 'west'}
HASH_FIELDS = {
    'l2': ('src_mac', 'dst_mac'),
    'l3': ('src', 'dst'),
    'l4': ('src', 'dst', 'protocol', 'sport', 'dport'),
}
PERSON = b'CableQuorum-v1'


def canonical(value):
    """与服务端 canonical.encode 相同的规范序列化（仅用于比对，不参与判定）。"""
    import json
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False)


def prefix_latest(observations, tick):
    """只应用 tick <= T 的观测；同刻批次一次性全部应用（先全部应用再求值）。"""
    latest = {}
    ordered = sorted(observations, key=lambda r: (r['tick'], r['side'], r['port']))
    for obs in ordered:
        if obs['tick'] > tick:
            break
        latest[(obs['side'], obs['port'])] = obs
    return latest


def assess(key, latest, systems, disabled):
    """逐端资格判定，规则逐条对应 PROJECT_SPEC.md“记录与计算”第 1 条。"""
    side, port = key
    local = latest.get(key)
    if key in disabled:
        return 'isolated'
    if local is None:
        return 'unseen'
    if not local['carrier']:
        return 'down'
    if not all(local[name] for name in ('sync', 'collect', 'distribute')):
        return 'waiting'
    opposite = OTHER[side]
    remote_key = (opposite, local['peer_port'])
    remote = latest.get(remote_key)
    if local.get('peer_system') != systems[opposite] or remote is None:
        return 'peer_unknown'
    if remote_key in disabled or not remote['carrier']:
        return 'peer_down'
    if not all(remote[name] for name in ('sync', 'collect', 'distribute')):
        return 'peer_waiting'
    if remote.get('peer_system') != systems[side] or remote['peer_port'] != port:
        return 'peer_mismatch'
    if remote['key'] != local['peer_key'] or local['key'] != remote['peer_key']:
        return 'key_mismatch'
    if remote['speed'] != local['speed']:
        return 'speed_mismatch'
    return 'ready'


def resolve(record, tick, disabled=None, latest=None):
    """返回 (status_by_key, evidence_rows, candidates)。"""
    disabled = disabled or set()
    if latest is None:
        latest = prefix_latest(record['observations'], tick)
    systems = record['systems']
    statuses = {}
    evidence = []
    candidates = []
    for port_row in record['ports']:
        key = (port_row['side'], port_row['port'])
        status = assess(key, latest, systems, disabled)
        statuses[key] = status
        evidence.append({'side': key[0], 'port': key[1], 'status': status,
                         'observed': latest.get(key)})
        if status == 'ready' and key[0] == 'west':
            local = latest[key]
            candidates.append({
                'west': key[1],
                'east': local['peer_port'],
                'speed': local['speed'],
                'west_key': local['key'],
                'east_key': local['peer_key'],
            })
    return statuses, evidence, candidates


def elect(candidates, min_links):
    """组按总速率降序，再以键对+速率元组稳定裁决；最少成员数只作用于获选组。"""
    groups = {}
    order = []
    for pair in candidates:
        gkey = (pair['west_key'], pair['east_key'], pair['speed'])
        if gkey not in groups:
            groups[gkey] = []
            order.append(gkey)
        groups[gkey].append(pair)
    ranked_keys = sorted(groups, key=lambda k: (-len(groups[k]) * k[2], k))
    ranked = [
        {'id': f'{west}:{east}:{speed}',
         'capacity': len(groups[(west, east, speed)]) * speed,
         'members': groups[(west, east, speed)]}
        for west, east, speed in ranked_keys
    ]
    chosen = ranked[0] if ranked else None
    if not chosen:
        status = 'no_group'
    elif len(chosen['members']) < min_links:
        status = 'below_min'
    else:
        status = 'up'
    return {'status': status, 'min_links': min_links,
            'selected': chosen, 'groups': ranked}


def hash_input(flow, mode):
    return '\0'.join(str(flow[name]) for name in HASH_FIELDS[mode])


def bucket(flow, mode, count):
    """独立复算确定性摘要落点，返回 (slot, digest_hex, hash_input)。"""
    text = hash_input(flow, mode)
    digest = hashlib.blake2b(text.encode('ascii'), digest_size=8, person=PERSON).digest()
    value = int.from_bytes(digest, 'big')
    return value % count, digest.hex(), text


def ordered_members(aggregate, side, ordering='sender'):
    """获选组成员按发送端端口名排列。

    ordering='sender' 是规格要求的正确规则；ordering='peer' 是 CE-1 反例使用的
    缺陷规则（按对端侧端口名排序），仅用于鉴别力演示。
    """
    members = aggregate['selected']['members'] if aggregate['status'] == 'up' else []
    if ordering == 'sender':
        return sorted(members, key=lambda pair: pair[side])
    if ordering == 'peer':
        return sorted(members, key=lambda pair: pair[OTHER[side]])
    raise ValueError(ordering)


def distribute(record, tick, aggregate, ordering='sender'):
    """与服务同构的方向分流与出口归集；返回 (assignments, loads)。"""
    policies = record['hash']
    active = [f for f in record['flows'] if f['start'] <= tick < f['end']]
    directions = {side: ordered_members(aggregate, side, ordering) for side in SIDES}
    loads = {
        (side, pair[side]): {'side': side, 'port': pair[side],
                             'peer': pair[OTHER[side]], 'rate': 0,
                             'capacity': pair['speed'], 'flows': []}
        for side in SIDES for pair in directions[side]
    }
    assignments = []
    for flow in active:
        side = flow['side']
        ports = directions[side]
        result = {'id': flow['id'], 'side': side, 'rate': flow['rate']}
        if not ports:
            assignments.append({**result, 'status': 'blocked', 'port': None,
                                'peer': None, 'bucket': None})
            continue
        slot, digest_hex, _ = bucket(flow, policies[side], len(ports))
        pair = ports[slot]
        link = loads[(side, pair[side])]
        link['rate'] += flow['rate']
        link['flows'].append(flow['id'])
        assignments.append({**result, 'status': 'forwarded', 'port': pair[side],
                            'peer': pair[OTHER[side]], 'bucket': slot})
    for link in loads.values():
        link['excess'] = max(0, link['rate'] - link['capacity'])
    return assignments, list(loads.values())


def counter_view(record, tick):
    """独立复算 counters.sample_index + measurement 在某刻对每端口的输出。"""
    samples = sorted(record['counters'], key=lambda r: (r['tick'], r['side'], r['port']))
    previous = {}
    indexed = {}
    for sample in samples:
        key = (sample['side'], sample['port'])
        indexed[sample['tick']] = indexed.get(sample['tick'], {})
        indexed[sample['tick']][key] = (previous.get(key), sample)
        previous[key] = sample
    out = {}
    for port_row in record['ports']:
        key = (port_row['side'], port_row['port'])
        pair = indexed.get(tick, {}).get(key)
        out[key] = measurement(pair)
    return out


def measurement(pair):
    if pair is None:
        return {'status': 'missing', 'window': None}
    old, new = pair
    if old is None:
        return {'status': 'first', 'window': None, 'epoch': new['epoch']}
    window = [old['tick'], new['tick']]
    if old['epoch'] != new['epoch']:
        return {'status': 'reset', 'window': window, 'epoch': new['epoch']}
    tx, rx = new['tx'] - old['tx'], new['rx'] - old['rx']
    if min(tx, rx) < 0:
        return {'status': 'decreased', 'window': window, 'epoch': new['epoch']}
    span = window[1] - window[0]
    return {'status': 'measured', 'window': window, 'epoch': new['epoch'],
            'tx_bytes': tx, 'rx_bytes': rx,
            'tx_mbps': round(tx * 8 / span / 1_000_000, 3),
            'rx_mbps': round(rx * 8 / span / 1_000_000, 3)}


def predicted_frame(record, tick, disabled=None, ordering='sender', leak_future_batch=False):
    """生成某刻的完整预言帧。

    leak_future_batch=True 模拟 CE-2 所针对的污染型重放：在正常前缀状态之上，
    再把“全录制最大时刻的观测批次”覆盖进来（共享游标/全量索引缺陷的简化模型）。
    基线上若最终状态恰好回到初始状态，该缺陷在 D 上不可见；只有改动未来输入后
    才会在早期时刻暴露。
    """
    latest = prefix_latest(record['observations'], tick)
    if leak_future_batch and record['observations']:
        max_tick = max(o['tick'] for o in record['observations'])
        for obs in record['observations']:
            if obs['tick'] == max_tick:
                latest[(obs['side'], obs['port'])] = obs
    statuses, evidence, candidates = resolve(record, tick, disabled, latest=latest)
    aggregate = elect(candidates, record['min_links'])
    assignments, loads = distribute(record, tick, aggregate, ordering=ordering)
    return {'tick': tick, 'statuses': statuses, 'evidence': evidence,
            'aggregate': aggregate, 'flows': assignments, 'loads': loads}


def load_recording(path):
    import json
    with open(path, 'r', encoding='utf-8') as handle:
        return json.load(handle)


if __name__ == '__main__':  # 手工推导辅助：打印小域全部检查刻的预言表
    import sys
    rec = load_recording(sys.argv[1] if len(sys.argv) > 1 else 'qa/domain-quorum.json')
    ticks = [int(x) for x in sys.argv[2:]] or [0, 2, 9, 10, 12, 16, 18, 24]
    for t in ticks:
        frame = predicted_frame(rec, t)
        agg = frame['aggregate']
        print(f'--- tick {t}: status={agg["status"]} selected={agg["selected"]["id"] if agg["selected"] else None}')
        print('  pairs:', {f'{k[0]}:{k[1]}': v for k, v in sorted(frame['statuses'].items())})
        for a in frame['flows']:
            extra = ''
            if a['status'] == 'forwarded':
                _, h, _ = bucket(next(f for f in rec['flows'] if f['id'] == a['id']),
                                 rec['hash'][a['side']],
                                 len(agg['selected']['members']) if agg['status'] == 'up' else 0)
                extra = f' digest={h}'
            print(f'  flow {a["id"]:14s} {a["side"]:5s} {a["status"]:9s} port={a["port"]} '
                  f'peer={a["peer"]} bucket={a["bucket"]}{extra}')
        for row in frame['loads']:
            print(f'  load {row["side"]:5s} {row["port"]}->{row["peer"]} '
                  f'rate={row["rate"]} cap={row["capacity"]} excess={row["excess"]} '
                  f'flows={row["flows"]}')
