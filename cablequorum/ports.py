from .values import InputError, choice, flag, number, token, unique

SIDES = ('west', 'east')
OTHER = {'west': 'east', 'east': 'west'}


def port_key(row):
    return row['side'], row['port']


def members(data):
    cleaned = [dict(side=choice(r.get('side'), '设备端', SIDES), port=token(r.get('port'), '端口')) for r in data]
    if {r['side'] for r in cleaned} != set(SIDES):
        raise InputError('录制应含西端和东端端口')
    return unique(cleaned, port_key, '端口')


def observation(row, ports, horizon):
    side = choice(row.get('side'), '设备端', SIDES)
    port = token(row.get('port'), '端口')
    if (side, port) not in ports:
        raise InputError('找不到观测所属端口')
    peer_port = row.get('peer_port')
    return {
        'tick': number(row.get('tick'), '观测时刻', high=horizon), 'side': side, 'port': port,
        'carrier': flag(row.get('carrier'), '载波'), 'sync': flag(row.get('sync'), '同步'),
        'collect': flag(row.get('collect'), '接收资格'), 'distribute': flag(row.get('distribute'), '发送资格'),
        'speed': number(row.get('speed'), '端口速率', low=1, high=800_000),
        'key': number(row.get('key'), '聚合键', high=65535),
        'peer_system': token(row['peer_system'], '对端系统') if row.get('peer_system') is not None else None,
        'peer_port': token(peer_port, '对端端口') if peer_port is not None else None,
        'peer_key': number(row['peer_key'], '对端键', high=65535) if row.get('peer_key') is not None else None,
    }


def tick_port(row):
    return row['tick'], *port_key(row)
