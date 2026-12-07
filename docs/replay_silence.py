"""沉默成员裁定说明的复算脚本（docs/silent-member-decision.md 的配套材料）。

从仓库根目录运行：

    python3 docs/replay_silence.py

脚本只读 examples/ 下的录制，调用 cablequorum 现有重放内核，不修改任何项目行为。
输出三段内容，与决策说明中的表格一一对应：

1. 三份录制的内容标识与西端沉默区间；
2. 关键时刻在「沿用最后观测」（模型现有口径）下的获选组、容量与方向流落点；
3. 「到期失效」口径的模拟（删去沉默端观测后重放，等价于沉默开始即判未知）、
   逐端口观测陈旧度，以及跨过沉默区间的计数窗口。
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cablequorum import capture, policy  # noqa: E402
from cablequorum.canonical import identifier  # noqa: E402
from cablequorum.replay import frames  # noqa: E402

RECORDINGS = ('yard', 'silence-standby', 'silence-desync')
SILENT_SIDE = 'west'
SILENCE_START = 27  # 西端最后一条观测在 tick 26，沉默从 27 起
KEY_TICKS = {
    'yard': (24, 26, 28, 29, 32, 35, 42),
    'silence-standby': (28, 29, 35, 42),
    'silence-desync': (35, 38, 42),
}
COUNTER_TICKS = (24, 32)  # w01 在 24 复位、w01/e04 的跨沉默窗口在 32 闭合


def load(name):
    raw = json.loads((ROOT / 'examples' / f'{name}.json').read_text(encoding='utf-8'))
    normalized = capture.normalize(raw)
    return normalized, policy.normalize({}, normalized)


def print_frame(frame):
    aggregate = frame['aggregate']
    selected = aggregate['selected']
    capacity = selected['capacity'] if selected and aggregate['status'] == 'up' else 0
    members = '-' if not selected else ','.join(f"{p['west']}|{p['east']}" for p in selected['members'])
    offered = sum(flow['rate'] for flow in frame['flows'])
    blocked = sum(flow['rate'] for flow in frame['flows'] if flow['status'] == 'blocked')
    print(f"  t={frame['tick']:>2} {aggregate['status']:<9} 组={selected['id'] if selected else '-':<11} "
          f"容量={capacity:>4} 在供={offered:>4} 受阻={blocked:>4} 成员={members}")
    for flow in frame['flows']:
        landing = flow['port'] if flow['status'] == 'forwarded' else '受阻'
        print(f"      {flow['id']:<14}{flow['side']:<5}{flow['rate']:>4} Mbps -> {landing}")


def replay(cap, pol, ticks, label):
    print(f'  [{label}]')
    for frame in frames(cap, pol, ticks):
        print_frame(frame)


def expire(cap):
    """模拟「沉默即失效」：删去沉默端全部观测。

    沉默开始之后，沉默端各端口状态被视为未知，等价于这些端口从未有过观测；
    对沉默开始之后的时刻重放，结果与任何在沉默期内已触发的有限超时一致。
    """
    return dict(cap, observations=[o for o in cap['observations'] if o['side'] != SILENT_SIDE])


def staleness(cap, ticks):
    last = {}
    for obs in cap['observations']:
        key = (obs['side'], obs['port'])
        last.setdefault(key, []).append(obs['tick'])
    print('  逐端口最后观测时刻（相对当刻的陈旧秒数）')
    for tick in ticks:
        ages = []
        for (side, port), seen in sorted(last.items()):
            before = [t for t in seen if t <= tick]
            ages.append(f'{port}:{"无" if not before else tick - max(before)}')
        print(f"    t={tick:>2} " + ' '.join(ages))


def counter_windows(cap, pol, ticks):
    print('  沉默相关计数窗口（counters 视图口径）')
    for frame in frames(cap, pol, sorted(set(ticks) | set(COUNTER_TICKS))):
        for row in frame['counters']:
            if row['status'] in ('measured', 'reset') and row['port'] in ('w01', 'e04'):
                detail = f"窗口={row['window']} 代={row.get('epoch')}"
                if row['status'] == 'measured':
                    detail += f" tx={row['tx_bytes']}B/{row['tx_mbps']}Mbps rx={row['rx_bytes']}B/{row['rx_mbps']}Mbps"
                print(f"    t={frame['tick']:>2} {row['port']:<4} {row['status']:<9} {detail}")


def main():
    for name in RECORDINGS:
        cap, pol = load(name)
        ticks = KEY_TICKS[name]
        west_last = max(o['tick'] for o in cap['observations'] if o['side'] == 'west')
        east_last = max(o['tick'] for o in cap['observations'] if o['side'] == 'east')
        print(f"== {name} 标识={identifier(cap)}")
        print(f"   标题={cap['title']} 西端最后观测={west_last} 东端最后观测={east_last} 终点={cap['horizon']}")
        replay(cap, pol, ticks, '沿用最后观测（模型现有口径）')
        replay(expire(cap), pol, [t for t in ticks if t >= SILENCE_START], '到期失效（模拟：沉默端观测视为不存在）')
        staleness(cap, ticks)
        counter_windows(cap, pol, ticks)
        print()


if __name__ == '__main__':
    main()
