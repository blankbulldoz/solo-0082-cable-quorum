"""构造“换组前不可分、换组后可区分”的离线核验演示任务。

生成的 ``examples/attribution-task.json`` 是自包含任务包（录制 + 可信出口
记录 + 值班员可采菜单 + 采集安排）。字段搜索使用固定种子的确定性序列，
因此任何人重新运行 ``python3 -m cablequorum.demo_task --write ...`` 都会
得到同一份文件，配合 ``cablequorum.attribution`` 的指纹可复算。

拓扑设计（整数秒，半开区间）：

* t=0 起两个同速（1000 Mbps）三成员组共存：
  - G0 键对 100:200，端口 w01/w02/w03 ↔ e01/e02/e03，容量 3000，
    键序较小而获选；
  - G1 键对 110:210，端口 w11/w12/w13 ↔ e11/e12/e13，容量 3000，候补。
* t=20 同刻把 G0 六个端口置为载波中断，G0 失去全部候选；G1 接管获选。
* 换组前（t<20，成员序 [w01,w02,w03]/[e01,e02,e03]）四条可信记录所用流
  的 L2/L3/L4 桶全部撞在同一出口，证据不排除任何模式；
* 换组后（t>=20，成员序 [w11,w12,w13]/[e11,e12,e13]）菜单点出现
  2+1 分区、完美三分和粗分区，自适应决策树因此在两条首读分支间把末时段
  从西端改接东端（或反向）。
"""
import argparse
import random
from pathlib import Path

from .hashing import bucket
from .canonical import encode

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PATH = ROOT / 'examples' / 'attribution-task.json'
CAPTURE_EXAMPLE_PATH = ROOT / 'examples' / 'attribution-switch.json'

MODES = ('l2', 'l3', 'l4')


def _candidate_flow(rnd, side):
    west_src, west_dst = '192.0.2.', '198.51.100.'
    if side == 'west':
        src_ip = f'{west_src}{rnd.randrange(11, 240)}'
        dst_ip = f'{west_dst}{rnd.randrange(11, 240)}'
    else:
        src_ip = f'{west_dst}{rnd.randrange(11, 240)}'
        dst_ip = f'{west_src}{rnd.randrange(11, 240)}'
    return {
        'src_mac': ':'.join(f'{rnd.randrange(256):02x}' for _ in range(6)),
        'dst_mac': ':'.join(f'{rnd.randrange(256):02x}' for _ in range(6)),
        'src': src_ip, 'dst': dst_ip,
        'protocol': rnd.choice(('tcp', 'udp')),
        'sport': rnd.randrange(1024, 64000),
        'dport': rnd.choice((80, 443, 53, 161, 3100, 16080, rnd.randrange(1024, 64000))),
    }


def _find_fields(side, targets, seed):
    """找到让三种模式在 n=3 成员序下落到指定桶位的流字段。"""
    rnd = random.Random(seed)
    target = {mode: slot for mode, slot in zip(MODES, targets)}
    for _ in range(200000):
        fields = _candidate_flow(rnd, side)
        if all(bucket(fields, mode, 3) == target[mode] for mode in MODES):
            return fields
    raise RuntimeError(f'找不到满足分区 {target} 的流字段（seed={seed}）')


def _port_row(side, port):
    return {'side': side, 'port': port}


def _observation(tick, side, port, key, peer_system, peer_port, peer_key, carrier=True):
    return {
        'tick': tick, 'side': side, 'port': port,
        'carrier': carrier, 'sync': True, 'collect': True, 'distribute': True,
        'speed': 1000, 'key': key, 'peer_system': peer_system,
        'peer_port': peer_port, 'peer_key': peer_key,
    }


def build_demo_task():
    # 每个角色的目标桶位见模块文档；固定种子保证可复算。
    specs = [
        # flow_id, side, interval, targets(l2,l3,l4), seed
        ('ev-w1', 'west', (0, 20), (1, 1, 1), 101),
        ('ev-w2', 'west', (0, 20), (2, 2, 2), 102),
        ('ev-e1', 'east', (0, 20), (1, 1, 1), 103),
        ('ev-e2', 'east', (0, 20), (0, 0, 0), 104),
        ('mq-pre-w', 'west', (0, 20), (0, 0, 0), 105),
        ('mq-first-w', 'west', (20, 60), (0, 0, 1), 106),
        ('mq-final-w', 'west', (20, 60), (0, 1, 2), 107),
        ('mq-final-e', 'east', (20, 60), (0, 1, 1), 108),
        ('mq-post-e', 'east', (20, 60), (0, 1, 2), 109),
    ]
    flows = []
    for flow_id, side, interval, targets, seed in specs:
        fields = _find_fields(side, targets, seed)
        flows.append({
            'id': flow_id, 'side': side, 'start': interval[0], 'end': interval[1],
            'rate': 120 + (seed % 9) * 40, **fields,
        })

    ports = ([_port_row('west', p) for p in ('w01', 'w02', 'w03', 'w11', 'w12', 'w13')]
             + [_port_row('east', p) for p in ('e01', 'e02', 'e03', 'e11', 'e12', 'e13')])

    observations = []
    group_specs = [
        # 西端端口, 东端端口, 西键, 东键
        ('w01', 'e01', 100, 200), ('w02', 'e02', 100, 200), ('w03', 'e03', 100, 200),
        ('w11', 'e11', 110, 210), ('w12', 'e12', 110, 210), ('w13', 'e13', 110, 210),
    ]
    for west_port, east_port, west_key, east_key in group_specs:
        observations.append(_observation(0, 'west', west_port, west_key,
                                        'gate-east-b', east_port, east_key))
        observations.append(_observation(0, 'east', east_port, east_key,
                                        'gate-west-a', west_port, west_key))
    # t=20 同刻撤除 G0：六个端口载波中断，先全部应用再求值。
    for west_port, east_port, west_key, east_key in group_specs[:3]:
        observations.append(_observation(20, 'west', west_port, west_key,
                                        'gate-east-b', east_port, east_key, carrier=False))
        observations.append(_observation(20, 'east', east_port, east_key,
                                        'gate-west-a', west_port, west_key, carrier=False))

    capture = {
        'format': 1,
        'title': '闸口换组 · 哈希模式离线核验演示',
        'horizon': 60,
        'systems': {'west': 'gate-west-a', 'east': 'gate-east-b'},
        'ports': ports,
        'min_links': 2,
        # 交接人照抄的哈希模式，未经可信出口核验；引擎必须把三种模式都列为候选。
        'hash': {'west': 'l4', 'east': 'l2'},
        'observations': observations,
        'flows': flows,
        'counters': [],
    }

    evidence = [
        {'id': 'ew1', 'tick': 8, 'side': 'west', 'flow': 'ev-w1', 'port': 'w02'},
        {'id': 'ew2', 'tick': 10, 'side': 'west', 'flow': 'ev-w2', 'port': 'w03'},
        {'id': 'ee1', 'tick': 12, 'side': 'east', 'flow': 'ev-e1', 'port': 'e02'},
        {'id': 'ee2', 'tick': 14, 'side': 'east', 'flow': 'ev-e2', 'port': 'e01'},
    ]
    menu = [
        {'id': 'q-pre-w', 'slot': 's-pre', 'tick': 16, 'side': 'west', 'flow': 'mq-pre-w'},
        {'id': 'q-first-w', 'slot': 's-first', 'tick': 24, 'side': 'west', 'flow': 'mq-first-w'},
        {'id': 'q-final-w', 'slot': 's-final', 'tick': 40, 'side': 'west', 'flow': 'mq-final-w'},
        {'id': 'q-final-e', 'slot': 's-final', 'tick': 40, 'side': 'east', 'flow': 'mq-final-e'},
        {'id': 'q-post-e', 'slot': 's-post', 'tick': 44, 'side': 'east', 'flow': 'mq-post-e'},
    ]
    task = {
        'schema': 'cq-attribution-task-1',
        'title': '换组前后哈希可区分性 · 两探针交接演示任务',
        'story': (
            '接班拿到四条换组前的可信出口记录；录制里的双向哈希是交接人照抄的。'
            't=20 获选组由 100:200 切到 110:210：换组前所有候选模式在可采流上撞同一出口，'
            '换组后才出现区分机会。探针共两次采集，最后一个时段 s-final 同时有东西两侧可采流，'
            '但同一时段只能接一侧；请对比班前排定两次与看完首条再定末段两种交接。'
        ),
        'capture': capture,
        'evidence': evidence,
        'menu': menu,
        'campaign': {'final_slot': 's-final'},
    }
    return task


def write_demo(path=EXAMPLE_PATH, capture_path=CAPTURE_EXAMPLE_PATH):
    task = build_demo_task()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(encode(task) + '\n', encoding='utf-8')
    capture_path = Path(capture_path)
    capture_path.parent.mkdir(parents=True, exist_ok=True)
    capture_path.write_text(encode(task['capture']) + '\n', encoding='utf-8')
    return path, capture_path, task


def main(argv=None):
    parser = argparse.ArgumentParser(description='生成换组核验演示任务包')
    parser.add_argument('--write', default=str(EXAMPLE_PATH), help='任务包写入路径')
    parser.add_argument('--capture-write', default=str(CAPTURE_EXAMPLE_PATH), help='纯录制写入路径')
    args = parser.parse_args(argv)
    path, capture_path, task = write_demo(args.write, args.capture_write)
    print(f'wrote {path} ({len(encode(task))} bytes)')
    print(f'wrote {capture_path} ({len(encode(task["capture"]))} bytes)')


if __name__ == '__main__':
    main()
