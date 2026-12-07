"""关键流优先的多负载选组：带宽承诺与点名承诺。

值班员为同一个检修时段提交若干份“可能同时负载”，每份写清两侧在跑的流与速率。
本模块沿用既有计算内核：

* 候选组仍来自 ``pairing.resolve`` + ``aggregation.elect`` 的双端配对与容量排序；
* 方向出口仍由 ``hashing.bucket`` 按发送端哈希到“按发送端端口名排序”的成员；
* 普通流与关键流同口时，只要该口总负载超过成员速率，关键流即判失守
  （``same_port_overage``），这与 ``distribution`` 的超额投影一致；
* 成员数低于 ``min_links`` 的组标记为不可接管，不参与任何承诺的选中。

两种承诺在同一份输入上并行打分：

``bandwidth``（应急带宽）
    每个候选组在每份负载下统计“在场且通过”的关键流速率之和，取所有负载的
    最小值作为该组可承诺的保底关键速率（任一份负载都至少能供这么多）。

``named``（交接单点名流）
    每条指定流只有在它出现的每一份负载里都通过，才算获承诺；得分是获承诺
    的指定流条数（优先保住最多条）。

同分裁决：最高分并列时优先“基线当前仍合格”的组（延续承载、避免无谓切换），
否则沿用 ``elect`` 的既有容量排序（总速率降序、键对稳定裁决）。
"""
import csv
import json
from io import StringIO
from pathlib import Path

from .flows import address, mac
from .hashing import bucket
from .policy import normalize as normalize_plan
from .replay import frames
from .values import InputError, choice, number, obj, rows, token

MODEL = 'cq-commitment-1'

BANDWIDTH = 'bandwidth'
NAMED = 'named'
COMMITMENT_KINDS = (BANDWIDTH, NAMED)

ROLE_CRITICAL = 'critical'
ROLE_NAMED = 'named'
ROLE_ORDINARY = 'ordinary'

DIRECTION_LABEL = {'west': '西端发送（西→东）', 'east': '东端发送（东→西）'}

EXAMPLE_CAPTURE = 'keyflow.json'
EXAMPLE_REQUEST = 'keyflow-choice.json'


# ---------------------------------------------------------------------------
# 输入规范化
# ---------------------------------------------------------------------------

def _id_list(value, name, limit=100):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > limit:
        raise InputError(f'{name} 应为至多 {limit} 项的标识数组')
    result = []
    for item in value:
        result.append(token(item, name))
    if len(set(result)) != len(result):
        raise InputError(f'{name} 存在重复标识')
    return result


def normalize_scenario_flow(row, record):
    """把负载中的一条流规范化为可哈希字典。

    两种写法：

    * ``{"ref": "<录制流id>", "rate": 400}``：复用录制流的方向与哈希字段，
      仅用本份负载的速率覆盖；
    * 内联完整流字段（id/side/rate 加二/三/四层键），用于值班员新拟的负载。
    """
    row = obj(row, '负载流')
    if row.get('ref') is not None:
        ref = token(row['ref'], '引用流')
        defined = next((flow for flow in record['flows'] if flow['id'] == ref), None)
        if defined is None:
            raise InputError(f'负载流引用的录制流不存在：{ref}')
        rate = number(row.get('rate', defined['rate']), '负载流速', low=1, high=800_000)
        return {key: defined[key] for key in (
            'id', 'side', 'rate', 'src_mac', 'dst_mac', 'src', 'dst',
            'protocol', 'sport', 'dport')} | {'rate': rate}
    flow_id = token(row.get('id'), '负载流标识')
    side = choice(row.get('side'), '发送端', ('west', 'east'))
    rate = number(row.get('rate'), '负载流速', low=1, high=800_000)
    src, dst = address(row.get('src')), address(row.get('dst'))
    from ipaddress import ip_address
    if ip_address(src).version != ip_address(dst).version:
        raise InputError(f'负载流 {flow_id} 的源和目的地址族应相同')
    protocol = choice(row.get('protocol', 'tcp'), '传输协议', ('tcp', 'udp'))
    return {
        'id': flow_id, 'side': side, 'rate': rate,
        'src_mac': mac(row.get('src_mac')), 'dst_mac': mac(row.get('dst_mac')),
        'src': src, 'dst': dst, 'protocol': protocol,
        'sport': number(row.get('sport'), '源端口', high=65535),
        'dport': number(row.get('dport'), '目的端口', high=65535),
    }


def normalize_request(raw, record):
    raw = obj(raw, '关键流选组请求')
    horizon = record['horizon']
    tick = number(raw.get('at', 0), '复核时刻', low=0, high=horizon)
    plan = normalize_plan(raw.get('plan') or {}, record)
    critical = _id_list(raw.get('critical'), '带宽关键流')
    named = _id_list(raw.get('named'), '点名关键流')
    target = raw.get('bandwidth_target')
    if target is not None:
        target = number(target, '应急带宽目标', low=0, high=100_000_000)
    scenarios = []
    seen = set()
    for sheet in rows(raw.get('scenarios'), '负载份', limit=8):
        scenario_id = token(sheet.get('id'), '负载标识')
        if scenario_id in seen:
            raise InputError(f'负载标识重复：{scenario_id}')
        seen.add(scenario_id)
        title = sheet.get('title', scenario_id)
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60 or not title.isprintable():
            raise InputError(f'负载 {scenario_id} 的标题应为 1 到 60 个可见字符')
        flows = [normalize_scenario_flow(row, record)
                 for row in rows(sheet.get('flows'), f'负载 {scenario_id} 的流', limit=80)]
        flow_ids = [flow['id'] for flow in flows]
        if len(flow_ids) != len(set(flow_ids)):
            raise InputError(f'负载 {scenario_id} 内同一流只能出现一次')
        scenarios.append({'id': scenario_id, 'title': title.strip(), 'flows': flows})
    if not scenarios:
        raise InputError('请至少提交一份可能负载')
    scenario_ids = {flow['id'] for sheet in scenarios for flow in sheet['flows']}
    warnings = []
    for flow_id in critical + named:
        if flow_id not in scenario_ids:
            warnings.append(f'指定流 {flow_id} 未出现在任何提交负载中，无法取得跨负载通过证据')
    return {
        'at': tick, 'plan': plan, 'critical': critical, 'named': named,
        'bandwidth_target': target, 'scenarios': scenarios, 'warnings': warnings,
    }


# ---------------------------------------------------------------------------
# 单组 × 单份负载的方向哈希投影
# ---------------------------------------------------------------------------

def project_scenario(group, scenario, hash_modes, tick):
    members = group['members']
    directions = {side: sorted(members, key=lambda pair: pair[side]) for side in ('west', 'east')}
    links = {}
    for side in ('west', 'east'):
        for pair in directions[side]:
            links[(side, pair[side])] = {
                'side': side, 'port': pair[side],
                'peer': pair['east'] if side == 'west' else pair['west'],
                'capacity': pair['speed'], 'rate': 0, 'flows': [],
            }
    verdicts = []
    for flow in scenario['flows']:
        side = flow['side']
        ports = directions[side]
        verdict = {
            'id': flow['id'], 'side': side, 'rate': flow['rate'],
            'bucket': None, 'port': None, 'peer': None,
            'capacity': None, 'port_rate': 0, 'excess': 0,
            'pass': False, 'reason': 'no_member', 'co_flows': [],
        }
        if not ports:
            verdicts.append(verdict)
            continue
        slot = bucket(flow, hash_modes[side], len(ports))
        pair = ports[slot]
        link = links[(side, pair[side])]
        link['rate'] += flow['rate']
        link['flows'].append(flow['id'])
        verdict.update({
            'bucket': slot, 'port': pair[side],
            'peer': pair['east'] if side == 'west' else pair['west'],
            'capacity': pair['speed'],
        })
        verdicts.append(verdict)
    for link in links.values():
        link['excess'] = max(0, link['rate'] - link['capacity'])
    for verdict in verdicts:
        if verdict['port'] is None:
            continue
        link = links[(verdict['side'], verdict['port'])]
        verdict['port_rate'] = link['rate']
        verdict['excess'] = link['excess']
        verdict['pass'] = link['excess'] == 0
        verdict['reason'] = 'ok' if link['excess'] == 0 else 'same_port_overage'
        verdict['co_flows'] = [
            {'id': fid, 'rate': next(f['rate'] for f in scenario['flows'] if f['id'] == fid)}
            for fid in link['flows'] if fid != verdict['id']
        ]
    return {
        'tick': tick, 'scenario_id': scenario['id'], 'title': scenario['title'],
        'links': list(links.values()), 'flows': verdicts,
    }


def _trace(group, projection, verdict, roles):
    trace = {
        'group_id': group['id'], 'group_rank': group['rank'], 'tick': projection['tick'],
        'scenario_id': projection['scenario_id'], 'scenario_title': projection['title'],
        'side': verdict['side'], 'direction': DIRECTION_LABEL[verdict['side']],
        'flow_id': verdict['id'], 'roles': roles, 'rate': verdict['rate'],
        'bucket': verdict['bucket'], 'port': verdict['port'], 'peer': verdict['peer'],
        'capacity': verdict['capacity'], 'port_rate': verdict['port_rate'],
        'excess': verdict['excess'], 'reason': verdict['reason'],
        'co_flows': verdict['co_flows'],
    }
    role_text = '、'.join({'critical': '带宽关键流', 'named': '点名关键流'}.get(r, '普通流')
                         for r in roles)
    if verdict['port'] is None:
        trace['explanation'] = (
            f"负载「{projection['title']}」（{projection['scenario_id']}）· "
            f"{DIRECTION_LABEL[verdict['side']]}：{role_text} {verdict['id']} "
            f"在 {group['id']} 组没有可用成员出口，判失守。")
    else:
        co = '、'.join(f"{item['id']} {item['rate']}Mbps" for item in verdict['co_flows']) or '无'
        trace['explanation'] = (
            f"负载「{projection['title']}」（{projection['scenario_id']}）· "
            f"{DIRECTION_LABEL[verdict['side']]}：{role_text} {verdict['id']}"
            f"（{verdict['rate']} Mbps）按发送端哈希到 {group['id']} 组的 "
            f"{verdict['port']} 出口（第 {verdict['bucket']} 桶，对端 {verdict['peer']}）；"
            f"同口合计 {verdict['port_rate']}/{verdict['capacity']} Mbps，"
            f"超额 {verdict['excess']} Mbps；同口其他流：{co}。"
            f"普通流造成的同口过额同样判定关键流失守。")
    return trace


def evaluate_group(group, rank, request, current_id):
    """对一个候选组跑完所有负载，产出两种承诺的分数与可追踪明细。"""
    group = {**group, 'rank': rank}
    projections = [project_scenario(group, sheet, request['plan']['hash'], request['at'])
                   for sheet in request['scenarios']]
    critical, named = set(request['critical']), set(request['named'])
    min_links = request['plan']['min_links']
    eligible = len(group['members']) >= min_links

    # —— 带宽承诺：每份负载的关键流通过速率，取最差一份 ——
    per_scenario = []
    breaches = []
    for projection in projections:
        critical_verdicts = [v for v in projection['flows'] if v['id'] in critical]
        demand = sum(v['rate'] for v in critical_verdicts)
        served = sum(v['rate'] for v in critical_verdicts if v['pass'])
        failures = []
        for verdict in critical_verdicts:
            roles = ['critical'] + (['named'] if verdict['id'] in named else [])
            if not verdict['pass']:
                trace = _trace(group, projection, verdict, roles)
                failures.append(trace)
                breaches.append(trace)
        per_scenario.append({
            'scenario_id': projection['scenario_id'], 'title': projection['title'],
            'critical_demand': demand, 'critical_served': served,
            'critical_failed_rate': demand - served, 'failures': failures,
        })
    floor = min((row['critical_served'] for row in per_scenario), default=0)
    binding = next(row for row in per_scenario if row['critical_served'] == floor)

    # —— 点名承诺：每条指定流在其出现的每份负载都通过才获承诺 ——
    named_rows = []
    secured = 0
    for flow_id in request['named']:
        appearances = []
        for projection in projections:
            verdict = next((v for v in projection['flows'] if v['id'] == flow_id), None)
            if verdict is None:
                continue
            appearance = {key: verdict[key] for key in (
                'side', 'rate', 'bucket', 'port', 'peer',
                'capacity', 'port_rate', 'excess', 'pass', 'reason', 'co_flows')}
            appearance['scenario_id'] = projection['scenario_id']
            appearance['title'] = projection['title']
            appearances.append(appearance)
            if not verdict['pass']:
                roles = ['named'] + (['critical'] if flow_id in critical else [])
                breaches.append(_trace(group, projection, verdict, roles))
        guaranteed = bool(appearances) and all(item['pass'] for item in appearances)
        if guaranteed:
            secured += 1
        named_rows.append({
            'id': flow_id, 'appeared': bool(appearances), 'appearances': appearances,
            'guaranteed': guaranteed,
            'failed_appearances': [item for item in appearances if not item['pass']],
        })

    member_ports = [
        {'west': pair['west'], 'east': pair['east'], 'speed': pair['speed']}
        for pair in group['members']
    ]
    bandwidth = {
        'score': floor,
        'target': request['bandwidth_target'],
        'target_met': request['bandwidth_target'] is not None and floor >= request['bandwidth_target'],
        'per_scenario': per_scenario,
        'binding_scenario': binding['scenario_id'],
        'binding_title': binding['title'],
    }
    named_result = {'score': secured, 'total': len(request['named']), 'flows': named_rows}
    return {
        'id': group['id'], 'rank': rank,
        'members': len(group['members']), 'capacity': group['capacity'],
        'member_ports': member_ports,
        'eligible': eligible,
        'ineligible_reason': None if eligible else 'below_min',
        'current': group['id'] == current_id,
        'bandwidth': bandwidth, 'named': named_result,
        'breaches': breaches, 'projections': projections,
    }


# ---------------------------------------------------------------------------
# 裁决与同分规则（纯函数，便于独立核验）
# ---------------------------------------------------------------------------

def _score(evaluation, kind):
    return evaluation['bandwidth']['score'] if kind == BANDWIDTH else evaluation['named']['score']


def choose(evaluations, kind, current_id):
    """在合格组中按承诺分数选组，返回确定性裁决与完整排序。"""
    scored = [(ev, _score(ev, kind)) for ev in evaluations if ev['eligible']]
    if not scored:
        return {'kind': kind, 'group_id': None, 'score': 0, 'tied': False,
                'tied_ids': [], 'current_group_id': current_id,
                'current_qualified': False, 'tie_rule': 'no_eligible_group', 'ranking': []}
    top = max(score for _, score in scored)
    tied = [ev for ev, score in scored if score == top]
    current_qualified = any(ev['id'] == current_id for ev, _ in scored)

    def order_key(item):
        ev, score = item
        return (-score, 0 if ev['id'] == current_id else 1, ev['rank'])

    winner, winner_score = sorted(scored, key=order_key)[0]
    if len(tied) == 1:
        tie_rule = 'unique_top'
    elif winner['id'] == current_id:
        tie_rule = 'current_continuity'
    else:
        tie_rule = 'existing_order'
    ranking = [
        {'group_id': ev['id'], 'score': score, 'rank': ev['rank'],
         'current': ev['id'] == current_id}
        for ev, score in sorted(scored, key=order_key)
    ]
    return {
        'kind': kind, 'group_id': winner['id'], 'score': winner_score,
        'tied': len(tied) > 1, 'tied_ids': [ev['id'] for ev in sorted(tied, key=lambda e: e['rank'])],
        'current_group_id': current_id, 'current_qualified': current_qualified,
        'tie_rule': tie_rule, 'ranking': ranking,
    }


def build_contrast(evaluations, selection):
    """找出两种承诺的分歧，并定位“推翻较强承诺”的具体负载与方向证据。"""
    by_id = {ev['id']: ev for ev in evaluations}
    bw = selection[BANDWIDTH]
    named = selection[NAMED]
    same = bw['group_id'] == named['group_id']
    overturn = None
    flip_flows = []
    if not same and bw['group_id'] and named['group_id']:
        named_winner = by_id[named['group_id']]
        bw_winner = by_id[bw['group_id']]
        for row in named_winner['named']['flows']:
            if not row['guaranteed']:
                continue
            other = next((item for item in bw_winner['named']['flows'] if item['id'] == row['id']), None)
            if other is None or other['guaranteed']:
                continue
            for failed in other['failed_appearances']:
                trace = next((t for t in bw_winner['breaches']
                              if t['scenario_id'] == failed['scenario_id']
                              and t['flow_id'] == row['id'] and t['side'] == failed['side']), None)
                entry = {'flow_id': row['id'], 'trace': trace}
                flip_flows.append(entry)
                if overturn is None and trace is not None:
                    overturn = trace
    return {
        'same_choice': same,
        'bandwidth_winner': bw['group_id'],
        'named_winner': named['group_id'],
        'overturn': overturn,
        'flip_flows': flip_flows,
        'summary': _contrast_summary(same, bw, named, overturn),
    }


def _contrast_summary(same, bw, named, overturn):
    if same:
        return f'两种承诺在同一份输入下都选中 {bw["group_id"]}。'
    text = (f'同一份检修输入下两种承诺选择了不同组：带宽承诺选中 {bw["group_id"]}'
            f'（保底关键速率 {bw["score"]} Mbps），点名承诺选中 {named["group_id"]}'
            f'（保住 {named["score"]} 条指定流）。')
    if overturn is not None:
        text += f' 推翻带宽优先组点名承诺的关键证据见：{overturn["explanation"]}'
    return text


def analyze(record, raw):
    request = normalize_request(raw, record)
    # 用与工作台完全相同的重放内核取得该时刻的计划上下文组和基线当前组。
    plan_frame = next(frames(record, request['plan'], [request['at']]))
    baseline_policy = normalize_plan({}, record)
    baseline_frame = next(frames(record, baseline_policy, [request['at']]))
    baseline_aggregate = baseline_frame['aggregate']
    current_id = (baseline_aggregate['selected']['id']
                  if baseline_aggregate['status'] == 'up' and baseline_aggregate['selected']
                  else None)
    groups = plan_frame['aggregate']['groups']
    evaluations = [evaluate_group(group, rank, request, current_id)
                    for rank, group in enumerate(groups)]
    selection = {
        BANDWIDTH: choose(evaluations, BANDWIDTH, current_id),
        NAMED: choose(evaluations, NAMED, current_id),
    }
    contrast = build_contrast(evaluations, selection)
    return {
        'model': MODEL,
        'capture_id': None,  # 由服务层填充（存储标识），内核保持与存储无关
        'title': raw.get('title') if isinstance(raw, dict) else None,
        'tick': request['at'],
        'plan': request['plan'],
        'commitment': {
            'critical': request['critical'], 'named': request['named'],
            'bandwidth_target': request['bandwidth_target'],
        },
        'scenarios': [{'id': s['id'], 'title': s['title'], 'flow_count': len(s['flows'])}
                      for s in request['scenarios']],
        'warnings': request['warnings'],
        'context': {
            'tick': request['at'],
            'min_links': request['plan']['min_links'],
            'hash': request['plan']['hash'],
            'current_group': current_id,
            'baseline_status': baseline_aggregate['status'],
            'plan_status': plan_frame['aggregate']['status'],
            'plan_selected': plan_frame['aggregate']['selected']['id']
            if plan_frame['aggregate']['selected'] else None,
        },
        'groups': evaluations,
        'selection': selection,
        'contrast': contrast,
    }


# ---------------------------------------------------------------------------
# CSV 明细导出（组 × 负载 × 方向流 一行，含裁决与同口证据）
# ---------------------------------------------------------------------------

CSV_HEADERS = [
    'tick', 'group_id', 'group_rank', 'eligible', 'below_min_gate',
    'bandwidth_floor_mbps', 'bandwidth_binding_scenario',
    'named_secured', 'named_total', 'named_guaranteed',
    'scenario_id', 'scenario_title', 'side', 'direction', 'flow_id', 'roles',
    'rate_mbps', 'bucket', 'egress_port', 'peer_port', 'port_rate_mbps',
    'capacity_mbps', 'excess_mbps', 'verdict', 'failure_reason', 'co_flows',
]


def render_csv(result):
    critical = set(result['commitment']['critical'])
    named = set(result['commitment']['named'])
    named_guarantee = {}
    for evaluation in result['groups']:
        named_guarantee[evaluation['id']] = {
            row['id']: row['guaranteed'] for row in evaluation['named']['flows']}
    output = StringIO(newline='')
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(CSV_HEADERS)
    for evaluation in result['groups']:
        for projection in evaluation['projections']:
            for verdict in projection['flows']:
                roles = []
                if verdict['id'] in critical:
                    roles.append(ROLE_CRITICAL)
                if verdict['id'] in named:
                    roles.append(ROLE_NAMED)
                if not roles:
                    roles.append(ROLE_ORDINARY)
                if verdict['port'] is None:
                    verdict_label = 'blocked'
                elif verdict['pass']:
                    verdict_label = 'pass'
                else:
                    verdict_label = 'fail'
                guaranteed = ''
                if verdict['id'] in named:
                    guaranteed = 'true' if named_guarantee[evaluation['id']].get(verdict['id']) else 'false'
                co = ' '.join(f"{item['id']}:{item['rate']}" for item in verdict['co_flows'])
                writer.writerow([
                    result['tick'], evaluation['id'], evaluation['rank'],
                    'true' if evaluation['eligible'] else 'false',
                    'false' if evaluation['eligible'] else 'true',
                    evaluation['bandwidth']['score'],
                    evaluation['bandwidth']['binding_scenario'],
                    evaluation['named']['score'], evaluation['named']['total'], guaranteed,
                    projection['scenario_id'], projection['title'],
                    verdict['side'], DIRECTION_LABEL[verdict['side']], verdict['id'],
                    ';'.join(roles), verdict['rate'], verdict['bucket'],
                    verdict['port'] or '', verdict['peer'] or '', verdict['port_rate'],
                    verdict['capacity'] if verdict['capacity'] is not None else '',
                    verdict['excess'], verdict_label, verdict['reason'], co,
                ])
    return output.getvalue()


# ---------------------------------------------------------------------------
# 自带演示：python3 -m cablequorum.commitment
# ---------------------------------------------------------------------------

def example_paths(root=None):
    root = Path(root) if root else Path(__file__).resolve().parents[1] / 'examples'
    return root / EXAMPLE_CAPTURE, root / EXAMPLE_REQUEST


def load_example_result(root=None):
    from . import capture as capture_module
    capture_path, request_path = example_paths(root)
    record = capture_module.normalize(json.loads(capture_path.read_text(encoding='utf-8')))
    document = json.loads(request_path.read_text(encoding='utf-8'))
    return record, document, analyze(record, document)


def format_report(record, result):
    lines = [
        f"关键流优先选组演示：{record['title']}",
        f"复核时刻第 {result['tick']} 秒 · 门槛 {result['context']['min_links']} 成员 · "
        f"哈希 west={result['plan']['hash']['west']} east={result['plan']['hash']['east']} · "
        f"基线当前组 {result['context']['current_group']}",
        '',
        '候选组（沿用容量排序）：',
    ]
    for ev in result['groups']:
        gate = '合格' if ev['eligible'] else f"低于门槛（{ev['members']}<{result['context']['min_links']}）不可接管"
        lines.append(
            f"  #{ev['rank']} {ev['id']} 成员 {ev['members']} 容量 {ev['capacity']} · {gate} · "
            f"带宽保底 {ev['bandwidth']['score']} Mbps（绑定 {ev['bandwidth']['binding_scenario']}） · "
            f"点名保住 {ev['named']['score']}/{ev['named']['total']}")
    bw, nm = result['selection'][BANDWIDTH], result['selection'][NAMED]
    named_total = len(result['commitment']['named'])
    lines += [
        '',
        f"带宽承诺选中：{bw['group_id']}（保底 {bw['score']} Mbps，裁决 {bw['tie_rule']}）",
        f"点名承诺选中：{nm['group_id']}（{nm['score']}/{named_total} 条，裁决 {nm['tie_rule']}）",
        '',
        result['contrast']['summary'],
    ]
    overturn = result['contrast']['overturn']
    if overturn:
        lines += ['', '推翻证据（负载 / 方向 / 出口）：', overturn['explanation']]
    return '\n'.join(lines)


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='关键流优先选组：运行内置双承诺对照示例')
    parser.add_argument('--csv', action='store_true', help='输出示例的明细 CSV')
    parser.add_argument('--examples-dir', default=None, help='示例目录（默认仓库 examples）')
    args = parser.parse_args(argv)
    record, _document, result = load_example_result(args.examples_dir)
    if args.csv:
        print(render_csv(result))
        return
    print(format_report(record, result))
    if result['selection'][BANDWIDTH]['group_id'] == result['selection'][NAMED]['group_id']:
        raise SystemExit('示例未能展示两种承诺选组差异')


if __name__ == '__main__':
    main()
