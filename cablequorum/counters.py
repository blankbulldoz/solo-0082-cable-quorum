from collections import defaultdict

from .ports import SIDES, port_key, tick_port
from .values import InputError, choice, number, token, unique


def normalize(data, ports, horizon):
    samples = []
    for r in data:
        side = choice(r.get('side'), '计数设备端', SIDES)
        port = token(r.get('port'), '计数端口')
        if (side, port) not in ports:
            raise InputError('找不到计数所属端口')
        samples.append(dict(
            tick=number(r.get('tick'), '采样时刻', high=horizon), side=side, port=port,
            epoch=token(r.get('epoch'), '采集代'), tx=number(r.get('tx'), '发送计数', high=2**64-1),
            rx=number(r.get('rx'), '接收计数', high=2**64-1),
        ))
    return unique(samples, tick_port, '计数采样')


def sample_index(samples):
    previous = {}
    indexed = defaultdict(dict)
    for sample in samples:
        key = port_key(sample)
        indexed[sample['tick']][key] = (previous.get(key), sample)
        previous[key] = sample
    return indexed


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
    return {
        'status': 'measured', 'window': window, 'epoch': new['epoch'],
        'tx_bytes': tx, 'rx_bytes': rx,
        'tx_mbps': round(tx * 8 / (window[1] - window[0]) / 1_000_000, 3),
        'rx_mbps': round(rx * 8 / (window[1] - window[0]) / 1_000_000, 3),
    }
