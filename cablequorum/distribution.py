from .hashing import bucket
from .ports import OTHER, SIDES


def distribute(flows, tick, aggregate, policies, drain=None):
    """按发送端在获选组成员上做确定性哈希投影。

    drain 为排空重放提供的当刻上下文：
    - excluded: {发送端: {该端被排空成员的出口端口名}}，自由流的哈希候选须避开；
    - pins: {流标识: {'port','peer','window'}}，入口旧流在仍合格时强制留在排空成员；
    - rerouted: {流标识: {'window','reason'}}，已断裂钉住、本次按自由流改道的旧流。
    drain 为 None 时与历史行为完全一致（录制基线与硬限用候选不走排空）。
    """
    active = [f for f in flows if f['start'] <= tick < f['end']]
    chosen = aggregate['selected']
    available = chosen['members'] if aggregate['status'] == 'up' else []
    all_directions = {side: sorted(available, key=lambda pair: pair[side]) for side in SIDES}
    excluded = (drain or {}).get('excluded', {})
    candidate_directions = {
        side: [pair for pair in all_directions[side] if pair[side] not in excluded.get(side, ())]
        for side in SIDES
    }
    pins = (drain or {}).get('pins', {})
    rerouted = (drain or {}).get('rerouted', {})
    # 负载链接覆盖全部获选成员：被排空的成员仍在获选组中，其钉住流量与零负载都要可见。
    loads = {
        (side, pair[side]): dict(side=side, port=pair[side], peer=pair[OTHER[side]], rate=0,
                                 capacity=pair['speed'], flows=[])
        for side in SIDES for pair in all_directions[side]
    }
    assignments = []
    for flow in active:
        side = flow['side']
        result = dict(id=flow['id'], side=side, rate=flow['rate'])
        pin = pins.get(flow['id'])
        if pin is not None:
            link = loads[(side, pin['port'])]
            link['rate'] += flow['rate']
            link['flows'].append(flow['id'])
            assignment = dict(result, status='forwarded', port=pin['port'], peer=pin['peer'], bucket=None)
            if drain is not None:
                assignment['drain'] = {'role': 'pinned', 'window': pin['window']}
            assignments.append(assignment)
            continue
        ports = candidate_directions[side]
        if not ports:
            assignment = dict(result, status='blocked', port=None, peer=None, bucket=None)
            if drain is not None:
                assignment['drain'] = {'role': 'rerouted' if flow['id'] in rerouted else 'free'}
            assignments.append(assignment)
            continue
        slot = bucket(flow, policies[side], len(ports))
        pair = ports[slot]
        link = loads[side, pair[side]]
        link['rate'] += flow['rate']
        link['flows'].append(flow['id'])
        assignment = dict(result, status='forwarded', port=pair[side], peer=pair[OTHER[side]], bucket=slot)
        if drain is not None:
            broken = rerouted.get(flow['id'])
            assignment['drain'] = (
                {'role': 'rerouted', 'window': broken['window'], 'reason': broken['reason']}
                if broken else {'role': 'free'}
            )
        assignments.append(assignment)
    for link in loads.values():
        link['excess'] = max(0, link['rate'] - link['capacity'])
    return assignments, list(loads.values())
