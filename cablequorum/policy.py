from .ports import SIDES, port_key
from .values import InputError, choice, number, obj, rows, token, unique

HASH_MODES = ('l2', 'l3', 'l4')

# 检修区间的两种处置方式：
# isolate = 现有「限用」：区间内把该端口判为隔离，双端成员立即移出候选，流马上换口。
# drain   = 「排空」：成员保持实际资格与获选身份，只钉住区间起点前已在该成员上的旧流，
#           新流与故障改道流不得再分到该成员；钉住一旦因失步/隔离/换组断裂即永久释放。
WINDOW_ISOLATE = 'isolate'
WINDOW_DRAIN = 'drain'
WINDOW_MODES = (WINDOW_ISOLATE, WINDOW_DRAIN)


def normalize(raw, capture):
    raw = obj(raw, '检修候选')
    horizon = capture['horizon']
    ports = {port_key(row) for row in capture['ports']}
    policies = obj(raw.get('hash', {}), '方向策略')
    windows = []
    for row in rows(raw.get('disabled', []), '限用或排空区间', limit=32):
        side = choice(row.get('side'), '检修设备端', SIDES)
        port = token(row.get('port'), '检修端口')
        if (side, port) not in ports:
            raise InputError('检修端口未登记')
        mode = choice(row.get('mode', WINDOW_ISOLATE), '检修处置方式', WINDOW_MODES)
        start = number(row.get('start'), '区间起点', high=horizon - 1)
        end = number(row.get('end'), '区间终点', low=start + 1, high=horizon)
        windows.append(dict(side=side, port=port, mode=mode, start=start, end=end))
    return {
        'min_links': number(raw.get('min_links', capture['min_links']), '最少成员数', low=1, high=32),
        'hash': {s: choice(policies.get(s, capture['hash'][s]), '哈希模式', HASH_MODES) for s in SIDES},
        'disabled': unique(windows, lambda r: (*port_key(r), r['start'], r['end']), '检修区间'),
    }


def disabled(policy, tick):
    """半开区间 [start, end) 内处于硬限用（立即隔离）的端口键。"""
    return {
        port_key(r) for r in policy['disabled']
        if r['mode'] == WINDOW_ISOLATE and r['start'] <= tick < r['end']
    }


def drain_windows(policy):
    """候选中的全部排空区间（生命周期由 DrainTracker 按刻重放）。"""
    return [r for r in policy['disabled'] if r['mode'] == WINDOW_DRAIN]


def active_drain(policy, tick):
    return [r for r in drain_windows(policy) if r['start'] <= tick < r['end']]
