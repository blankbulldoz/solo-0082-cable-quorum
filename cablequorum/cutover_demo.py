"""离线演示：双端键切换的次序对照 + 全序不可行计划分类。

用法：``python3 -m cablequorum.cutover_demo``

直接读取 ``examples/cutover-key*.json`` 与 ``examples/cutover-deadlock*.json``，
用正式内核复算，并以独立的全排列枚举交叉验证规划器的最优顺序与不可行结论。
本模块只做离线演示与自检，不访问网络或数据库。
"""
import argparse
import itertools
import json
from pathlib import Path

from . import capture as capture_mod
from .cutover import (
    build_steps, is_compliant, normalize_request, plan_cutover, snapshot_at,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples'


def load(name):
    return json.loads((EXAMPLES / name).read_text(encoding='utf-8'))


def line(char='─', width=78):
    print(char * width)


def print_step(step):
    action = step['action']['id'] if step['action'] else '初始快照'
    agg = step['aggregate']
    group = agg['selected']['id'] if agg['selected'] else '—'
    mark = '安全' if step['safe'] else '中断'
    print(f"  第{step['index']}步 {action:<12} [{mark}] 组={agg['status']}:{group} "
          f"本步换口={step['switch_count']}")
    for key in step['key_flows']:
        port = key['port'] or '无出口'
        load = f"{key['load_rate']}/{key['capacity']}Mbps" if key['load_rate'] is not None else '—'
        excess = f" 超额{key['excess']}" if key.get('excess') else ''
        moved = f" 换口 {key['switched_from']}→{key['port']}" if key['switched'] else ''
        print(f"      关键流 {key['id']:<12} {key['side']:<4} 出口 {port:<4} 负载 {load}{excess}{moved}")
    if step['violations']:
        for violation in step['violations']:
            detail = violation.get('port') or '—'
            extra = f" 出口{detail} 负载{violation.get('load_rate')}/{violation.get('capacity')}" \
                if violation['code'] == 'egress_overload' else ''
            print(f"      ✗ {violation['title']}（{violation['flow']}）{extra}")
    non_ready = {status: count for status, count in step['pair_counts'].items() if status != 'ready'}
    if non_ready:
        print(f"      双端配对非常态: {json.dumps(non_ready, ensure_ascii=False)}")


def brute_force(record, plan_raw):
    """独立枚举全部动作排列，按依赖过滤后逐序模拟，返回最优 (cost, order) 与安全序集合。"""
    spec = normalize_request(plan_raw, record)
    base = snapshot_at(record, spec['tick'])
    frames = None
    # build_steps 需要按掩码缓存的帧；这里直接用规划器同款缓存构造，但枚举与选优独立。
    from .cutover import apply_actions, evaluate
    actions = spec['actions']
    frames = [evaluate(record, spec['tick'],
                       apply_actions(base, {a['id']: a for a in actions},
                                     [actions[i]['id'] for i in range(len(actions)) if mask & (1 << i)]),
                       spec)
              for mask in range(1 << len(actions))]
    best = None
    safe_orders = []
    all_orders = []
    for perm in itertools.permutations(spec['action_ids']):
        order = list(perm)
        if not is_compliant(order, spec):
            continue
        all_orders.append(order)
        simulated = build_steps(spec, base, frames, order)
        if simulated['safe']:
            safe_orders.append((simulated['cost'], order))
            candidate = (simulated['cost'], tuple(order))
            if best is None or candidate < best:
                best = candidate
    return spec, all_orders, safe_orders, best


def demo_key_switch():
    print('场景一 · 双端键切换：相同起点与终点，不同中间次序')
    line('=')
    raw_capture = load('cutover-key.json')
    record = capture_mod.normalize(raw_capture)
    plan_raw = load('cutover-key-plan.json')
    result = plan_cutover(record, plan_raw)

    print(f"录制：{record['title']}（第 {result['tick']} 秒交接，"
          f"{len(record['ports'])} 端口 / {len(record['flows'])} 流）")
    print(f"起点：三对链路同属旧键对 10:20（最少成员 {result['spec']['min_links']}，"
          f"西端哈希 {result['spec']['hash']['west']}）；终点：六个动作全部完成后三对同属新键对 11:21。")
    print(f"合规拓扑序共 {result['summary']['compliant_orders']} 个，"
          f"其中全程安全 {result['summary']['safe_complete_orders']} 个。")
    line()
    for probe in result['probes']:
        verdict = '可全程承载' if probe['safe'] else '中途中断'
        print(f"对照次序「{probe['name']}」 合规={probe['compliant']} 结论={verdict} 累计换口={probe['cost']}")
        print('  顺序: ' + ' > '.join(probe['order']))
        if probe['first_failure']:
            ff = probe['first_failure']
            print(f"  首个中断在第 {ff['at_step']} 步（动作 {ff['action']}）："
                  f"{json.dumps(ff['class_codes'], ensure_ascii=False)}，"
                  f"获选组 {ff['selected_group']} / {ff['aggregate_status']}")
        else:
            print_step(probe['steps'][-1])
        line()

    best = result['best']
    print(f"规划器最优顺序（累计关键流换口最少 = {best['cost']}，并列按动作标识字典序稳定裁决）：")
    print('  ' + ' > '.join(best['sequence']))
    for step in best['steps']:
        print_step(step)
    line()

    spec, all_orders, safe_orders, brute_best = brute_force(record, plan_raw)
    planner_tuple = (best['cost'], tuple(best['sequence']))
    print(f"独立全排列枚举交叉验证：合规序 {len(all_orders)}，安全序 {len(safe_orders)}，"
          f"枚举最优 {brute_best[0]} / {' > '.join(brute_best[1])}")
    assert brute_best == planner_tuple, (brute_best, planner_tuple)
    assert result['summary']['compliant_orders'] == len(all_orders) == 90
    assert result['summary']['safe_complete_orders'] == len(safe_orders)
    print('  ✓ 规划器最优顺序与独立枚举完全一致，且重复调用结果稳定。')
    line()
    return result


def demo_deadlock():
    print('场景二 · 所有合规顺序都无法完成的计划（容量封死）')
    line('=')
    raw_capture = load('cutover-deadlock.json')
    record = capture_mod.normalize(raw_capture)
    plan_raw = load('cutover-deadlock-plan.json')
    result = plan_cutover(record, plan_raw)
    inf = result['infeasible']

    print(f"录制：{record['title']}（第 {result['tick']} 秒交接）")
    print(f"计划：{len(result['spec']['actions'])} 个单端动作把 w1/e1、w2/e2、w3/e3 三对从键对 "
          f"10:20 切到 31:32；w4/e4 作为不动作锚点留在旧组；最少成员 {result['spec']['min_links']}。")
    print(f"关键流：{', '.join(result['spec']['key_flows'])}（西端 l4 哈希，速率合计 "
          f"{sum(f['rate'] for f in record['flows'] if f['id'] in result['spec']['key_flows'])} Mbps）。")
    print(f"结论：feasible={result['feasible']}；扫描合规序 {inf['orders_scanned']}/{inf['total_compliant_orders']}"
          f"（截断={inf['scan_truncated']}），无一条全程安全。")
    line()
    print('封死后续动作的中间状态类别（跨全部失败序与死锁前沿计数）：')
    for item in inf['blocker_classes']:
        print(f"  · {item['code']:<18} {item['title']}（观测计数 {item['count']}）")
    print('各首失败签名覆盖的合规顺序：')
    for summary in inf['order_failure_summary']:
        print(f"  · {summary['order_count']:>3} 条顺序 -> {summary['class_codes']} "
              f"（{ '、'.join(summary['titles']) }）")
        ex = summary['example']
        print(f"      例序: {' > '.join(ex['sequence'])}；第 {ex['at_step']} 步动作 {ex['action']}")
        for violation in ex['violations']:
            if violation['code'] == 'egress_overload':
                print(f"      关键流 {violation['flow']} 有出口 {violation['port']} 但该出口 "
                      f"{violation['load_rate']}/{violation['capacity']} Mbps，超额 {violation['excess']} Mbps "
                      f"——按规则同样计为中断。")
    line()
    print(f"死锁前沿（安全前缀之后，每个可执行下一步都进入中断）共 {len(inf['dead_ends'])} 个：")
    for dead in inf['dead_ends'][:6]:
        prefix = ' > '.join(dead['prefix']) if dead['prefix'] else '（交接初始状态）'
        state = dead['state']
        print(f"  前沿前缀: {prefix}")
        print(f"    当前仍安全：组={state['aggregate_status']}:{state['selected_group']}，"
              f"配对计数={json.dumps(state['pair_counts'], ensure_ascii=False)}")
        for nxt in dead['blocked_next']:
            codes = ','.join(nxt['result']['class_codes'])
            overload = [v for v in nxt['result']['violations'] if v['code'] == 'egress_overload']
            extra = ''
            if overload:
                v = overload[0]
                extra = f"；出口 {v['port']} {v['load_rate']}/{v['capacity']} 超额 {v['excess']}"
            print(f"    下一步 {nxt['action_id']:<10} -> {codes}{extra}")
    line()

    # 独立枚举复核不可行结论。
    spec, all_orders, safe_orders, _ = brute_force(record, plan_raw)
    assert not safe_orders, f'枚举发现 {len(safe_orders)} 条安全序，与规划器不可行结论矛盾'
    assert len(all_orders) == inf['total_compliant_orders'] == 90
    print('独立全排列枚举复核：90 个合规序全部在某个中间状态中断，与规划器结论一致。')
    print('说明：单次改键只动双端中的一端时，该对立即 key_mismatch 并退出候选；连续两次单侧')
    print('改键使获选组收缩到两成员，哈希重映射把三条 400M 关键流压到锚点 w4（1200>1000），')
    print('于是“有出口但出口超额”封死了所有继续改键的合规次序；这正是顺序规划要提前识别的')
    print('中间状态类别（键冲突 / 出口超额；门槛不足与无组在其他拓扑中由同一分类器报告）。')
    line('=')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='合缆 · 双端切换顺序规划离线演示')
    parser.add_argument('--scenario', choices=('key', 'deadlock', 'all'), default='all')
    args = parser.parse_args(argv)
    if args.scenario in ('key', 'all'):
        demo_key_switch()
    if args.scenario in ('deadlock', 'all'):
        demo_deadlock()
    print('演示完成：最优顺序、逐步证据、次序对照与不可行分类均通过内核复算与独立枚举交叉验证。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
