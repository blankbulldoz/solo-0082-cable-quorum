from collections import defaultdict


def elect(candidates, min_links):
    groups = defaultdict(list)
    for pair in candidates:
        key = pair['west_key'], pair['east_key'], pair['speed']
        groups[key].append(pair)
    ordered = sorted(groups, key=lambda k: (-len(groups[k]) * k[2], k))
    ranked = [
        {'id': f'{west}:{east}:{speed}', 'capacity': len(groups[(west, east, speed)]) * speed,
         'members': groups[(west, east, speed)]}
        for west, east, speed in ordered
    ]
    chosen = ranked[0] if ranked else None
    if not chosen:
        status = 'no_group'
    elif len(chosen['members']) < min_links:
        status = 'below_min'
    else:
        status = 'up'
    return {'status': status, 'min_links': min_links, 'selected': chosen, 'groups': ranked}


def settle(aggregate, carrier, pending, tick, wait):
    selected = aggregate['selected']
    if selected is None or len(selected['members']) < aggregate['min_links']:
        return aggregate, None, None
    if carrier == selected['id']:
        return aggregate, carrier, None
    if pending is None or pending[0] != selected['id']:
        pending = (selected['id'], tick)
    if tick - pending[1] < wait:
        held = {**aggregate, 'status': 'holding', 'recover_since': pending[1], 'recover_at': pending[1] + wait}
        return held, None, pending
    return aggregate, selected['id'], None
