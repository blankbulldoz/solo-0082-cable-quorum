from .hashing import bucket
from .ports import OTHER, SIDES


def distribute(flows, tick, aggregate, policies):
    active = [f for f in flows if f['start'] <= tick < f['end']]
    chosen = aggregate['selected']
    available = chosen['members'] if aggregate['status'] == 'up' else []
    directions = {side: sorted(available, key=lambda pair: pair[side]) for side in SIDES}
    loads = {
        (side, pair[side]): dict(side=side, port=pair[side], peer=pair[OTHER[side]], rate=0,
                                 capacity=pair['speed'], flows=[])
        for side in SIDES for pair in directions[side]
    }
    assignments = []
    for flow in active:
        side = flow['side']
        ports = directions[side]
        result = dict(id=flow['id'], side=side, rate=flow['rate'])
        if not ports:
            assignments.append(dict(result, status='blocked', port=None, peer=None, bucket=None))
            continue
        slot = bucket(flow, policies[side], len(ports))
        pair = ports[slot]
        link = loads[side, pair[side]]
        link['rate'] += flow['rate']
        link['flows'].append(flow['id'])
        assignments.append(dict(result, status='forwarded', port=pair[side], peer=pair[OTHER[side]], bucket=slot))
    for link in loads.values():
        link['excess'] = max(0, link['rate'] - link['capacity'])
    return assignments, list(loads.values())
