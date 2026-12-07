from . import counters, flows, ports
from .policy import HASH_MODES
from .values import InputError, choice, number, obj, rows, token, unique


def normalize(raw):
    raw = obj(raw, '录制')
    number(raw.get('format'), '录制版本', low=1, high=1)
    horizon = number(raw.get('horizon'), '录制终点', low=1, high=86400)
    title = raw.get('title')
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60 or not title.isprintable():
        raise InputError('录制标题应为 1 到 60 个可见字符')
    systems = obj(raw.get('systems'), '端点系统')
    systems = {s: token(systems.get(s), '系统标识') for s in ports.SIDES}
    if len(set(systems.values())) != 2:
        raise InputError('两个设备的系统标识应不同')
    members = ports.members(rows(raw.get('ports'), '端口', limit=32))
    keys = {ports.port_key(row) for row in members}
    modes = obj(raw.get('hash'), '方向哈希')
    return {
        'format': 1, 'title': title.strip(), 'horizon': horizon, 'systems': systems,
        'ports': members, 'min_links': number(raw.get('min_links'), '最少成员数', low=1, high=32),
        'recover_wait': number(raw.get('recover_wait', 0), '恢复等待', low=0, high=3600),
        'hash': {side: choice(modes.get(side), '哈希模式', HASH_MODES) for side in ports.SIDES},
        'observations': unique(
            [ports.observation(r, keys, horizon) for r in rows(raw.get('observations'), '端口观测')],
            ports.tick_port, '同刻端口观测',
        ),
        'flows': flows.normalize(rows(raw.get('flows'), '流', limit=200), horizon),
        'counters': counters.normalize(rows(raw.get('counters'), '计数采样'), keys, horizon),
    }
