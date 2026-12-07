from .ports import SIDES, port_key
from .values import InputError, choice, number, obj, rows, token, unique

HASH_MODES = ('l2', 'l3', 'l4')


def normalize(raw, capture):
    raw = obj(raw, '检修候选')
    horizon = capture['horizon']
    ports = {port_key(row) for row in capture['ports']}
    policies = obj(raw.get('hash', {}), '方向策略')
    windows = []
    for row in rows(raw.get('disabled', []), '限用区间', limit=32):
        side = choice(row.get('side'), '限用设备端', SIDES)
        port = token(row.get('port'), '限用端口')
        if (side, port) not in ports:
            raise InputError('限用端口未登记')
        start = number(row.get('start'), '限用起点', high=horizon - 1)
        end = number(row.get('end'), '限用终点', low=start + 1, high=horizon)
        windows.append(dict(side=side, port=port, start=start, end=end))
    return {
        'min_links': number(raw.get('min_links', capture['min_links']), '最少成员数', low=1, high=32),
        'recover_wait': number(raw.get('recover_wait', capture['recover_wait']), '恢复等待', low=0, high=3600),
        'hash': {s: choice(policies.get(s, capture['hash'][s]), '哈希模式', HASH_MODES) for s in SIDES},
        'disabled': unique(windows, lambda r: (*port_key(r), r['start'], r['end']), '限用区间'),
    }


def disabled(policy, tick):
    return {port_key(r) for r in policy['disabled'] if r['start'] <= tick < r['end']}
