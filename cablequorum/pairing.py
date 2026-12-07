from .ports import OTHER, port_key


def assess(key, latest, systems, disabled):
    local = latest.get(key)
    if key in disabled:
        return 'isolated'
    if not local:
        return 'unseen'
    if not local['carrier']:
        return 'down'
    if not all(local[name] for name in ('sync', 'collect', 'distribute')):
        return 'waiting'
    side, port = key
    opposite = OTHER[side]
    remote_key = (opposite, local['peer_port'])
    remote = latest.get(remote_key)
    if local['peer_system'] != systems[opposite] or not remote:
        return 'peer_unknown'
    if remote_key in disabled or not remote['carrier']:
        return 'peer_down'
    if not all(remote[name] for name in ('sync', 'collect', 'distribute')):
        return 'peer_waiting'
    if remote['peer_system'] != systems[side] or remote['peer_port'] != port:
        return 'peer_mismatch'
    if remote['key'] != local['peer_key'] or local['key'] != remote['peer_key']:
        return 'key_mismatch'
    if remote['speed'] != local['speed']:
        return 'speed_mismatch'
    return 'ready'


def resolve(inventory, latest, systems, disabled):
    evidence = []
    candidates = []
    for port in inventory:
        key = port_key(port)
        local = latest.get(key)
        status = assess(key, latest, systems, disabled)
        evidence.append({**port, 'status': status, 'observed': local})
        if status == 'ready' and key[0] == 'west':
            candidates.append({
                'west': key[1], 'east': local['peer_port'], 'speed': local['speed'],
                'west_key': local['key'], 'east_key': local['peer_key'],
            })
    return candidates, evidence
