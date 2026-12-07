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
