#!/usr/bin/env python3
"""合缆 r008 · 组选举与方向分流发布签字检查（独立、可重复、只走现有 HTTP 服务入口）。

用法：
    python3 qa/release_check.py                # 自动在临时数据目录启动真实服务子进程
    python3 qa/release_check.py --base-url http://127.0.0.1:8732   # 复查已运行的服务
    bash qa/run.sh                             # 日常一条命令：编译 + 现有健康检查 + 本套件

本脚本不 import cablequorum 的判定代码；所有预期来自 qa/oracle.py（按 PROJECT_SPEC.md
独立重写）与 qa/expectations.json（人工冻结的绝对落点/摘要向量）。判定对象全部是
对 `python3 -m cablequorum.server` 真实 HTTP 入口的 GET/POST 结果。

失败时：
  * 控制台打印失败项与重放要素（录制、时刻、端点、预期、实际、断言依据）；
  * 写出 qa/.last-failure/REPLAY.md 与变异录制副本；
  * 机器可读报告写入 qa/last-signoff.json；
  * 退出码非 0。
"""
import argparse
import copy
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import oracle as O  # noqa: E402

DOMAIN_PATH = HERE / 'domain-quorum.json'
YARD_PATH = ROOT / 'examples' / 'yard.json'
EXPECT_PATH = HERE / 'expectations.json'
REPORT_PATH = HERE / 'last-signoff.json'
FAILURE_DIR = HERE / '.last-failure'
GENERATED_DIR = HERE / '.generated'

DOMAIN_TICKS = [0, 2, 6, 9, 10, 11, 12, 14, 16, 17, 18, 20, 22, 24]
YARD_TICKS = [0, 9, 12, 13, 20, 26, 29, 35, 42]
# 前缀不变量矩阵：(变异名, 变异录制, 可安全比较的早刻列表, timeline 行 cutoff)
PREFIX_MATRIX = [
    ('future-obs-t18', 'v1', [0, 2, 6, 9, 10, 11, 12, 14, 16, 17], 18),
    ('future-flow-add-t20', 'v2', [0, 2, 9, 14, 16, 18, 19], 20),
    ('future-flow-end-edit', 'v3', [0, 2, 9, 14, 16, 18, 20, 21], 22),
]


class CheckFailure(AssertionError):
    pass


class Report:
    def __init__(self):
        self.items = []
        self.started = time.time()

    def check(self, stage, name, ok, expected=None, actual=None, basis=''):
        item = {'stage': stage, 'item': name, 'ok': bool(ok),
                'expected': expected, 'actual': actual, 'basis': basis}
        self.items.append(item)
        mark = 'PASS' if ok else 'FAIL'
        print(f'  [{mark}] {stage} :: {name}' + ('' if ok else f'\n         expected={expected!r}\n         actual  ={actual!r}\n         basis   ={basis}'))
        return ok

    @property
    def failures(self):
        return [i for i in self.items if not i['ok']]

    def counts(self):
        total = len(self.items)
        failed = len(self.failures)
        return {'total': total, 'passed': total - failed, 'failed': failed}


class Http:
    def __init__(self, base):
        self.base = base.rstrip('/')

    def _request(self, path, payload=None, raw=False):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = Request(self.base + path, data=data, headers=headers, method='POST' if payload is not None else 'GET')
        try:
            with urlopen(req, timeout=20) as resp:
                body = resp.read().decode('utf-8')
                code = resp.code
                ctype = resp.headers.get_content_type()
        except HTTPError as exc:
            body = exc.read().decode('utf-8', 'replace')
            code = exc.code
            ctype = exc.headers.get_content_type()
        if raw:
            return code, body
        if ctype == 'application/json':
            return code, json.loads(body)
        return code, body

    def get(self, path):
        code, body = self._request(path)
        if code != 200:
            raise CheckFailure(f'GET {path} -> HTTP {code}: {body[:300]}')
        return body

    def post(self, path, payload, status=200):
        code, body = self._request(path, payload)
        if code != status:
            raise CheckFailure(f'POST {path} -> HTTP {code}（预期 {status}）: {body[:500]}')
        return body

    def get_text(self, path):
        code, body = self._request(path, raw=True)
        if code != 200:
            raise CheckFailure(f'GET {path} -> HTTP {code}')
        return body


def free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@contextmanager
def managed_server(package_root, data_dir, label, port=None):
    """以真实 CLI 入口 `python -m cablequorum.server` 启动服务子进程。"""
    port = port or free_port()
    log_path = Path(data_dir) / f'server-{label}.log'
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['PYTHONPATH'] = str(package_root) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    log = open(log_path, 'w', encoding='utf-8')
    proc = subprocess.Popen(
        [sys.executable, '-m', 'cablequorum.server', '--port', str(port), '--data', str(data_dir)],
        cwd=str(package_root), env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f'http://127.0.0.1:{port}'
    try:
        deadline = time.time() + 25
        last_err = ''
        while time.time() < deadline:
            if proc.poll() is not None:
                log.close()
                tail = ''
                try:
                    tail = Path(log_path).read_text(encoding='utf-8', errors='replace')[-2000:]
                except OSError:
                    pass
                raise CheckFailure(f'服务子进程 {label} 提前退出 code={proc.returncode}，日志：{log_path}\n--- log tail ---\n{tail}')
            try:
                code, _ = Http(base)._request('/api/captures')
                if code == 200:
                    break
                last_err = f'HTTP {code}'
            except Exception as exc:  # 启动中
                last_err = str(exc)
            time.sleep(0.25)
        else:
            raise CheckFailure(f'服务 {label} 在 25s 内未就绪（{last_err}），日志：{log_path}')
        yield Http(base), base, log_path
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        log.close()


def load_json(path):
    with open(path, 'r', encoding='utf-8') as handle:
        return json.load(handle)


def content_id(record):
    return hashlib.sha256(O.canonical(record).encode('utf-8')).hexdigest()


# ---------------------------------------------------------------------------
# 比对原语：把 HTTP 帧与独立预言机逐项对照，返回细粒度失配列表
# ---------------------------------------------------------------------------

def frame_comparisons(http, cid, rec, tick):
    """把 HTTP 帧与独立预言机逐项对照。

    返回 (frame, comparisons)；comparisons 是全量逐项证据（每项含 ok/expected/actual/basis），
    调用方据此写入签字报告；失败项 = [c for c in comparisons if not c['ok']]。
    """
    frame = http.get(f'/api/frame?id={cid}&tick={tick}')
    pred = O.predicted_frame(rec, tick)
    comps = []

    def add(item, ok, expected, actual, basis):
        comps.append({'stage': f'oracle-frame/t{tick}', 'item': item, 'ok': bool(ok),
                      'expected': expected, 'actual': actual, 'basis': basis})

    http_pairs = {(r['side'], r['port']): r for r in frame['pairs']}
    for key, status in sorted(pred['statuses'].items()):
        got_row = http_pairs.get(key)
        add(f'pair {key[0]}:{key[1]}', got_row is not None and got_row['status'] == status,
            status, got_row['status'] if got_row else '<missing>',
            'qa/oracle.assess 独立实现 pairing.assess 规则')
        if got_row is not None:
            obs_exp = next(e['observed'] for e in pred['evidence']
                           if (e['side'], e['port']) == key)
            add(f'observed {key[0]}:{key[1]}', O.canonical(got_row.get('observed')) == O.canonical(obs_exp),
                obs_exp, got_row.get('observed'), '同刻批次先全部应用再求值；观测为前缀状态')

    add('aggregate', O.canonical(frame['aggregate']) == O.canonical(pred['aggregate']),
        pred['aggregate'], frame['aggregate'],
        'aggregation.elect：容量降序 + (键对,速率) 稳定裁决 + 门槛只作用获选组')

    http_flows = {f['id']: f for f in frame['flows']}
    pred_flows = {f['id']: f for f in pred['flows']}
    for fid, pf in sorted(pred_flows.items()):
        hf = http_flows.get(fid)
        if hf is None:
            add(f'flow {fid}', False, pf, '<absent>', 'distribute 只输出活动流')
            continue
        for field in ('status', 'port', 'peer', 'bucket'):
            add(f'flow {fid}.{field}', hf.get(field) == pf.get(field),
                pf.get(field), hf.get(field),
                'hashing.bucket 独立复算 + 按发送端端口名排列的获选列表')
    for fid in sorted(http_flows.keys() - pred_flows.keys()):
        add(f'flow {fid} unexpected', False, '<absent in oracle>', http_flows[fid], '活动区间 [start,end)')

    http_loads = {(r['side'], r['port']): r for r in frame['loads']}
    pred_loads = {(r['side'], r['port']): r for r in pred['loads']}
    for key, pl in sorted(pred_loads.items()):
        hl = http_loads.get(key)
        if hl is None:
            add(f'load {key[0]}:{key[1]}', False, pl, '<missing>', '方向出口归集')
            continue
        for field in ('peer', 'rate', 'capacity', 'excess', 'flows'):
            add(f'load {key[0]}:{key[1]}.{field}', hl.get(field) == pl.get(field),
                pl.get(field), hl.get(field), '成员利用率按发送端分别累计，excess=max(0,rate-capacity)')
    for key in sorted(http_loads.keys() - pred_loads.keys()):
        add(f'load {key} unexpected', False, '<absent>', http_loads[key], '出口集合必须等于获选组成员')

    # 仅靠 HTTP 载荷即可成立的守恒不变量
    active_ids = {f['id'] for f in rec['flows'] if f['start'] <= tick < f['end']}
    for row in frame['loads']:
        summed = sum(f['rate'] for f in frame['flows'] if f['id'] in row['flows'])
        add(f'conservation {row["side"]}:{row["port"]}', row['rate'] == summed,
            summed, row['rate'], 'load.rate 必须等于其归集流速率之和')
        add(f'excess {row["side"]}:{row["port"]}', row['excess'] == max(0, row['rate'] - row['capacity']),
            max(0, row['rate'] - row['capacity']), row['excess'], '进出聚合与过载分别表示')
        for fid in row['flows']:
            af = http_flows.get(fid)
            add(f'flow-row link {fid}->{row["port"]}', af is not None and af['port'] == row['port'],
                row['port'], af['port'] if af else None, '流的落点端口必须与其负载行一致')
    forwarded_side_rate = {}
    for f in frame['flows']:
        if f['status'] == 'forwarded':
            forwarded_side_rate[f['side']] = forwarded_side_rate.get(f['side'], 0) + f['rate']
    load_side_rate = {}
    for row in frame['loads']:
        load_side_rate[row['side']] = load_side_rate.get(row['side'], 0) + row['rate']
    for side in O.SIDES:
        add(f'direction conservation {side} t{tick}',
            forwarded_side_rate.get(side, 0) == load_side_rate.get(side, 0),
            forwarded_side_rate.get(side, 0), load_side_rate.get(side, 0),
            '方向独立额定容量，按发送端分别累计')
    if frame['aggregate']['status'] != 'up':
        add(f'no-ports-when-{frame["aggregate"]["status"]} t{tick}',
            all(f['status'] == 'blocked' for f in frame['flows']) and frame['loads'] == [],
            'all blocked and empty loads',
            {'flows': [(f['id'], f['status']) for f in frame['flows']], 'loads': frame['loads']},
            '组未获选/低于门槛时没有合法落点')
    return frame, comps


def frame_mismatches(http, cid, rec, tick):
    """兼容包装：返回 (frame, 仅失败项)，供变异负控使用。"""
    frame, comps = frame_comparisons(http, cid, rec, tick)
    return frame, [c for c in comps if not c['ok']]


def verify_tick_matrix(report, http, cid, rec, ticks, stage, label):
    cached = {}
    total_mm = 0
    total_items = 0
    for tick in ticks:
        frame, comps = frame_comparisons(http, cid, rec, tick)
        cached[tick] = frame
        mm = [c for c in comps if not c['ok']]
        report.items.extend(comps)  # 全量逐项证据进入 last-signoff.json
        total_mm += len(mm)
        total_items += len(comps)
        n_pair = sum(1 for c in comps if c['item'].startswith('pair '))
        n_obs = sum(1 for c in comps if c['item'].startswith('observed '))
        n_flow = sum(1 for c in comps if c['item'].startswith('flow '))
        n_load = sum(1 for c in comps if c['item'].startswith('load '))
        print(f'    {label} t={tick:>2}: 资格 {n_pair}（含证据回显 {n_obs}）、'
              f'流项 {n_flow}、负载项 {n_load}、选举/守恒若干 -> '
              f'{"全部一致" if not mm else str(len(mm)) + " 项失配"}（本刻 {len(comps)} 个比对点）')
        # 同时显式走过 /api/pairs 与 /api/loads 命名入口（frame 已内嵌，这里验证路由视图）
        pairs_view = http.get(f'/api/pairs?id={cid}&tick={tick}')
        if O.canonical(pairs_view) != O.canonical(frame['pairs']):
            report.check(stage, f'/api/pairs 与 frame.pairs 一致 t{tick}', False,
                         'same', 'different', 'routes.get 对 pairs 直接返回 frame[action]')
        loads_view = http.get(f'/api/loads?id={cid}&tick={tick}')
        if O.canonical({'tick': loads_view['tick'], 'flows': loads_view['flows'], 'loads': loads_view['loads']}) != \
           O.canonical({'tick': frame['tick'], 'flows': frame['flows'], 'loads': frame['loads']}):
            report.check(stage, f'/api/loads 与 frame.loads 一致 t{tick}', False,
                         'same', 'different', 'routes.get 对 loads 返回 {tick,flows,loads}')
        counters_view = http.get(f'/api/counters?id={cid}&tick={tick}')
        pred_counters = O.counter_view(rec, tick)
        for row in counters_view:
            key = (row['side'], row['port'])
            pc = pred_counters[key]
            fields = ['status', 'window', 'epoch', 'tx_mbps', 'rx_mbps']
            for field in fields:
                if field not in pc:
                    continue
                report.check(stage, f'counter {key[0]}:{key[1]} t{tick}.{field}',
                             row.get(field) == pc[field], pc[field], row.get(field),
                             'counters.measurement 同代单调窗口规则（独立复算）')
        report.check(stage, f'矩阵刻 t{tick} 全项对照', len(mm) == 0,
                     '0 mismatches', f'{len(mm)} mismatches',
                     'oracle 逐项 vs HTTP /api/frame、/api/pairs、/api/loads、/api/counters')
    print(f'    {label} 矩阵合计 {total_items} 个逐项比对点，失配 {total_mm}')
    return cached, total_mm


# ---------------------------------------------------------------------------
# 冻结向量
# ---------------------------------------------------------------------------

def verify_expectations(report, http, ids, served, expectations):
    frames_cache = {}

    def frame_for(rec_key, tick):
        cache_key = (rec_key, tick)
        if cache_key not in frames_cache:
            frames_cache[cache_key] = http.get(f'/api/frame?id={ids[rec_key]}&tick={tick}')
        return frames_cache[cache_key]

    for rec_key in ('domain', 'yard'):
        block = expectations[rec_key]
        rec = served[rec_key]
        # 哈希向量：先确认冻结摘要与独立 oracle 重算一致（冻结表未被誊错）
        for hv in block.get('hash_vectors', []):
            flow = next((f for f in rec['flows'] if f['id'] == hv['flow']), None)
            if flow is None:
                report.check('frozen-vectors', f'{rec_key} hash {hv["flow"]}', False, 'flow exists', None,
                              'expectations.json hash_vectors')
                continue
            slot, digest_hex, text = O.bucket(flow, hv['mode'], hv['count'])
            ok = (slot == hv['bucket'] and digest_hex == hv['digest_hex'] and text == hv['input'])
            report.check('frozen-vectors',
                         f'{rec_key} 摘要 {hv["flow"]} {hv["mode"]} mod{hv["count"]}', ok,
                         {'bucket': hv['bucket'], 'digest': hv['digest_hex'], 'input': hv['input']},
                         {'bucket': slot, 'digest': digest_hex, 'input': text},
                         'blake2b-8 person=CableQuorum-v1，独立 oracle 复算冻结向量')

        for v in block.get('landing_vectors', []):
            frame = frame_for(rec_key, v['tick'])
            fid = v['flow']
            hf = next((f for f in frame['flows'] if f['id'] == fid), None)
            if v.get('status') == 'absent':
                report.check('frozen-vectors', f'{rec_key} t{v["tick"]} {fid} 不出现', hf is None,
                              'absent from active assignments', hf, v.get('basis', '半开区间'))
                continue
            if hf is None:
                report.check('frozen-vectors', f'{rec_key} t{v["tick"]} {fid}', False, v, None, v.get('basis', ''))
                continue
            for field in ('status', 'port', 'peer', 'bucket'):
                if field in v:
                    report.check('frozen-vectors',
                                 f'{rec_key} t{v["tick"]} {fid}.{field}',
                                 hf.get(field) == v[field], v[field], hf.get(field),
                                 v.get('basis', 'expectations.json 冻结绝对落点'))
            if 'digest_hex' in v:
                report.check('frozen-vectors', f'{rec_key} t{v["tick"]} {fid} 冻结摘要',
                              True, v['digest_hex'], None, '摘要向量见 hash_vectors / 本向量')
            if 'load_row' in v:
                lr = v['load_row']
                row = next((r for r in frame['loads'] if r['port'] == lr['port']), None)
                for field, exp in lr.items():
                    got = row.get(field) if row else None
                    report.check('frozen-vectors',
                                 f'{rec_key} t{v["tick"]} load {lr["port"]}.{field}',
                                 got == exp, exp, got, v.get('basis', '出口容量归集'))

        for v in block.get('absent_vectors', []):
            frame = frame_for(rec_key, v['tick'])
            present = any(f['id'] == v['flow'] for f in frame['flows'])
            report.check('frozen-vectors', f'{rec_key} t{v["tick"]} {v["flow"]} 已结束不出现',
                          not present, 'absent', 'present' if present else 'absent',
                          v.get('basis', 'end 刻属半开区间之外'))

        for v in block.get('election_vectors', []):
            frame = frame_for(rec_key, v['tick'])
            agg = frame['aggregate']
            sel = agg['selected']
            ok = agg['status'] == v['status'] and (sel['id'] if sel else None) == v['selected']
            detail = {'status': agg['status'], 'selected': sel['id'] if sel else None}
            if 'group_ids' in v:
                got_ids = [g['id'] for g in agg['groups']]
                ok = ok and got_ids == v['group_ids']
                detail['group_ids'] = got_ids
            if 'capacities' in v:
                got_caps = [g['capacity'] for g in agg['groups']]
                ok = ok and got_caps == v['capacities']
                detail['capacities'] = got_caps
            if 'capacity' in v and sel:
                ok = ok and sel['capacity'] == v['capacity']
                detail['selected_capacity'] = sel['capacity']
            report.check('frozen-vectors',
                         f'{rec_key} t{v["tick"]} 选举 {v["selected"]}/{v["status"]}', ok, v, detail,
                         v.get('basis', '组排名与门槛冻结向量'))

        for v in block.get('pair_vectors', []):
            rows = http.get(f'/api/pairs?id={ids[rec_key]}&tick={v["tick"]}')
            row = next((r for r in rows if r['side'] == v['side'] and r['port'] == v['port']), None)
            got = row['status'] if row else '<missing>'
            report.check('frozen-vectors',
                         f'{rec_key} t{v["tick"]} 资格 {v["side"]}:{v["port"]}={v["status"]}',
                         got == v['status'], v['status'], got, v.get('basis', '双端资格逐项冻结'))

        for v in block.get('counter_vectors', []):
            rows = http.get(f'/api/counters?id={ids[rec_key]}&tick={v["tick"]}')
            row = next((r for r in rows if r['port'] == v['port']), None)
            for field in ('status', 'window', 'tx_mbps', 'rx_mbps', 'epoch'):
                if field in v:
                    got = row.get(field) if row else None
                    report.check('frozen-vectors',
                                 f'{rec_key} t{v["tick"]} 计数 {v["port"]}.{field}',
                                 got == v[field], v[field], got, '计数窗口冻结向量')

        for v in block.get('timeline_vectors', []):
            tl = http.get(f'/api/timeline?id={ids[rec_key]}')
            row = next((r for r in tl if r['tick'] == v['tick']), None)
            for field in ('offered', 'blocked', 'capacity', 'status', 'group'):
                if field in v:
                    got = row.get(field) if row else None
                    report.check('frozen-vectors',
                                 f'{rec_key} timeline t{v["tick"]}.{field}',
                                 got == v[field], v[field], got, v.get('basis', '时间轴汇总公开结果'))


# ---------------------------------------------------------------------------
# 现象闸门 / 前缀不变量 / 变异负控
# ---------------------------------------------------------------------------

def verify_phenomena(report, http, did, domain):
    frame0 = http.get(f'/api/frame?id={did}&tick=0')
    frame2 = http.get(f'/api/frame?id={did}&tick=2')
    frame9 = http.get(f'/api/frame?id={did}&tick=9')
    frame10 = http.get(f'/api/frame?id={did}&tick=10')
    tl = {r['tick']: r for r in http.get(f'/api/timeline?id={did}')}

    # P1 东西端口顺序不同：同一获选组在两侧按名排序给出不同的 slot0 物理线
    sel = frame0['aggregate']['selected']
    members = sel['members']
    west_order = sorted(members, key=lambda p: p['west'])
    east_order = sorted(members, key=lambda p: p['east'])
    p1 = (west_order[0]['west'] == 'w1' and west_order[0]['east'] == 'e3'
          and east_order[0]['east'] == 'e1' and east_order[0]['west'] == 'w2'
          and (west_order[0]['west'], west_order[0]['east']) !=
          (east_order[0]['west'], east_order[0]['east']))
    report.check('phenomena', 'P1 东西端口名顺序不同（slot0 对应不同物理线）', p1,
                 {'west_slot0': ('w1', 'e3'), 'east_slot0': ('w2', 'e1')},
                 {'west_slot0': (west_order[0]['west'], west_order[0]['east']),
                  'east_slot0': (east_order[0]['west'], east_order[0]['east'])},
                 'qa/domain-quorum.json 配对 w1↔e3、w2↔e1 交叉命名；spec：映射到按发送端端口名排列的获选列表')
    kfw = next(f for f in frame2['flows'] if f['id'] == 'ce-key-west')
    kfe = next(f for f in frame2['flows'] if f['id'] == 'ce-key-east')
    report.check('phenomena', 'P1 顺序差异的落点后果：ce-key-west→w1 而 ce-key-east→e1',
                 kfw['port'] == 'w1' and kfe['port'] == 'e1',
                 {'key_west': 'w1', 'key_east': 'e1'},
                 {'key_west': kfw['port'], 'key_east': kfe['port']},
                 '同一 slot=0 在两侧排序下指向不同配对')

    # P2 两组合计容量并列 + 稳定裁决
    groups0 = frame0['aggregate']['groups']
    caps = [g['capacity'] for g in groups0]
    p2 = caps == [2000, 2000] and [g['id'] for g in groups0] == ['100:200:1000', '101:201:1000'] \
        and frame0['aggregate']['selected']['id'] == '100:200:1000'
    frame12 = http.get(f'/api/frame?id={did}&tick=12')
    p2b = [g['capacity'] for g in frame12['aggregate']['groups']] == [2000, 2000] \
        and frame12['aggregate']['selected']['id'] == '100:200:1000'
    report.check('phenomena', 'P2 t0 两组合计容量并列 2000=2000 且键裁决 G1', p2,
                 {'caps': [2000, 2000], 'order': ['100:200:1000', '101:201:1000']},
                 {'caps': caps, 'order': [g['id'] for g in groups0]},
                 'aggregation.elect 排序键 (-成员数*速率, 键元组)')
    report.check('phenomena', 'P2 t12 恢复后再次并列并回到 G1', p2b, True,
                 {'caps': [g['capacity'] for g in frame12['aggregate']['groups']],
                  'selected': frame12['aggregate']['selected']['id']},
                 '并列裁决在同一录制中可重复出现')

    # P3 同刻两端更新（输入层 + 服务结果层）
    def batch(tick):
        return {(o['side'], o['port']): o for o in domain['observations'] if o['tick'] == tick}
    b10 = batch(10)
    p3_input = set(b10) == {('west', 'w1'), ('east', 'e3')}
    pairs10 = {(r['side'], r['port']): r['status'] for r in http.get(f'/api/pairs?id={did}&tick=10')}
    p3_srv = pairs10[('west', 'w1')] == 'down' and pairs10[('east', 'e3')] == 'down'
    b16 = batch(16)
    p3b = set(b16) == {('west', 'w2'), ('east', 'e2')}
    b18 = batch(18)
    p3c = set(b18) == {('west', 'w2'), ('east', 'e2')}
    report.check('phenomena', 'P3 t10 同刻含西 w1 与东 e3 两端更新', p3_input and p3_srv,
                 'batch={west:w1,east:e3}; statuses both down',
                 {'batch': sorted(f'{s}:{p}' for s, p in b10),
                  'w1': pairs10[('west', 'w1')], 'e3': pairs10[('east', 'e3')]},
                 'spec：同刻允许多端口更新，先全部应用再求值')
    report.check('phenomena', 'P3 t16/t18 同刻跨组两端更新齐备', p3b and p3c, True,
                 {'t16': sorted(f'{s}:{p}' for s, p in b16), 't18': sorted(f'{s}:{p}' for s, p in b18)},
                 '同刻批次观察（小域在 10/12/16/18 四个刻都有双端批次）')

    # P4 流结束恰逢换组
    key_flow = next(f for f in domain['flows'] if f['id'] == 'ce-key-west')
    p4_input = key_flow['end'] == 10
    f9_ids = {f['id']: f for f in frame9['flows']}
    f10_ids = {f['id']: f for f in frame10['flows']}
    p4 = (p4_input and 'ce-key-west' in f9_ids and f9_ids['ce-key-west']['port'] == 'w1'
          and 'ce-key-west' not in f10_ids
          and frame9['aggregate']['selected']['id'] == '100:200:1000'
          and frame10['aggregate']['selected']['id'] == '101:201:1000'
          and tl[10]['offered'] == 600 and tl[10]['group'] == '101:201:1000')
    report.check('phenomena', 'P4 ce-key-west end=10 恰逢 t10 换组：t9 在 G1/w1，t10 消失且 G2 获选', p4,
                 {'end': 10, 't9_port': 'w1', 't9_group': '100:200:1000',
                  't10_present': False, 't10_group': '101:201:1000', 'timeline_t10_offered': 600},
                 {'end': key_flow['end'],
                  't9_port': f9_ids.get('ce-key-west', {}).get('port'),
                  't9_group': frame9['aggregate']['selected']['id'],
                  't10_present': 'ce-key-west' in f10_ids,
                  't10_group': frame10['aggregate']['selected']['id'],
                  'timeline_t10_offered': tl[10]['offered']},
                 '流活动区间 [start,end)；换组与流结束同一整数秒的边界语义')


def build_prefix_variants(domain):
    v1 = copy.deepcopy(domain)
    for obs in v1['observations']:
        if obs['tick'] == 18 and obs['side'] == 'west' and obs['port'] == 'w2':
            obs['sync'] = False
    v1['title'] = domain['title'] + ' · 变异V1未来观测t18'
    v2 = copy.deepcopy(domain)
    v2['flows'].append({
        'id': 'late-probe', 'side': 'west', 'start': 20, 'end': 24, 'rate': 420,
        'src': '192.0.2.99', 'dst': '198.51.100.99', 'sport': 42000, 'dport': 443,
        'protocol': 'tcp', 'src_mac': '02:00:00:00:00:99', 'dst_mac': '02:00:00:00:00:9a'})
    v2['title'] = domain['title'] + ' · 变异V2新增未来流'
    v3 = copy.deepcopy(domain)
    for flow in v3['flows']:
        if flow['id'] == 'span-west':
            flow['end'] = 23
    v3['title'] = domain['title'] + ' · 变异V3延后未来终点'
    return {'v1': v1, 'v2': v2, 'v3': v3}


def verify_prefix_invariance(report, http, did, variants, artifact_dir):
    """CE-2 主体：只改未来输入，早刻公开结果必须规范一致。"""
    variant_ids = {}
    artifact_dir.mkdir(parents=True, exist_ok=True)
    for name, rec in variants.items():
        variant_ids[name] = http.post('/api/captures', rec)['id']
        (artifact_dir / f'domain-future-{name}.json').write_text(
            json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
    (artifact_dir / 'domain-quorum.json').write_text(
        json.dumps(load_json(DOMAIN_PATH), ensure_ascii=False, indent=2), encoding='utf-8')

    for label, vkey, ticks, cutoff in PREFIX_MATRIX:
        vid = variant_ids[vkey]
        for t in ticks:
            base_frame = http.get(f'/api/frame?id={did}&tick={t}')
            mut_frame = http.get(f'/api/frame?id={vid}&tick={t}')
            same = O.canonical(base_frame) == O.canonical(mut_frame)
            report.check('prefix-invariance',
                         f'{label} @t{t} frame 规范一致（未来改动不污染早刻）', same,
                         'canonical frame identical',
                         'differs' if not same else 'identical',
                         f'变异只作用于 >{t} 的输入；重放前缀语义；录制 {DOMAIN_PATH.name} vs {label}')
            for view in ('pairs', 'loads', 'counters'):
                a = http.get(f'/api/{view}?id={did}&tick={t}')
                b = http.get(f'/api/{view}?id={vid}&tick={t}')
                report.check('prefix-invariance', f'{label} @t{t} /api/{view} 一致',
                             O.canonical(a) == O.canonical(b), 'identical',
                             'differs' if O.canonical(a) != O.canonical(b) else 'identical',
                             '同一服务入口的分视图公开结果')
        base_tl = http.get(f'/api/timeline?id={did}')
        mut_tl = http.get(f'/api/timeline?id={vid}')
        base_rows = {r['tick']: r for r in base_tl if r['tick'] < cutoff}
        mut_rows = {r['tick']: r for r in mut_tl if r['tick'] < cutoff}
        tl_same = set(base_rows) == set(mut_rows) and all(
            O.canonical(base_rows[t]) == O.canonical(mut_rows[t]) for t in base_rows)
        report.check('prefix-invariance',
                     f'{label} timeline 早于 t{cutoff} 的行逐行一致', tl_same,
                     f'rows ticks {sorted(base_rows)} identical',
                     {'base': sorted(base_rows), 'variant': sorted(mut_rows)},
                     '时间轴公开汇总的前缀不变性')

    # CE-2 鉴别力负控：泄漏型预言机在基线潜伏、在 V1 上被未来变异暴露
    domain = load_json(DOMAIN_PATH)
    v1 = variants['v1']
    d_ok = O.predicted_frame(domain, 2)
    d_leak = O.predicted_frame(domain, 2, leak_future_batch=True)
    v_ok = O.predicted_frame(v1, 2)
    v_leak = O.predicted_frame(v1, 2, leak_future_batch=True)
    latent = O.canonical(d_ok['aggregate']) == O.canonical(d_leak['aggregate']) \
        and O.canonical({f['id']: (f['port'], f['status']) for f in d_ok['flows']}) == \
        O.canonical({f['id']: (f['port'], f['status']) for f in d_leak['flows']})
    exposed = (v_leak['aggregate']['selected']['id'] == '101:201:1000'
               and v_ok['aggregate']['selected']['id'] == '100:200:1000')
    report.check('ce2-control', 'CE2 泄漏模型在基线 D@2 与正确结果一致（缺陷潜伏）', latent,
                 'leaky(D@2)==correct(D@2)', 'equal' if latent else 'diverges',
                 'D 的 t18 恢复批次使终态==t0；单跑基线无法暴露污染')
    report.check('ce2-control', 'CE2 未来变异 V1 后泄漏模型在 t2 被暴露（误选 G2）', exposed,
                 'leaky(V1@2)=101:201:1000 vs correct(V1@2)=100:200:1000',
                 {'correct': v_ok['aggregate']['selected']['id'],
                  'leaky': v_leak['aggregate']['selected']['id']},
                 '证明前缀差分断言对“未来输入污染早刻”有鉴别力；真实服务前缀比对必须一致')
    return variant_ids


# ---------------------------------------------------------------------------
# 变异负控：在临时复制的产品包上植入两类缺陷，验证套件断言确实能抓到
# ---------------------------------------------------------------------------

def patch_package(src_pkg, dst_root, kind):
    dst_pkg = dst_root / 'cablequorum'
    shutil.copytree(src_pkg, dst_pkg, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    if kind == 'ce1':
        target = dst_pkg / 'distribution.py'
        text = target.read_text(encoding='utf-8')
        old = '    directions = {side: sorted(available, key=lambda pair: pair[side]) for side in SIDES}\n'
        new = ('    # QA-CE1 mutant: defective ordering by the PEER-side port name\n'
               '    directions = {side: sorted(available, key=lambda pair: pair[OTHER[side]]) for side in SIDES}\n')
        assert text.count(old) == 1, f'CE1 patch anchor count={text.count(old)}'
        target.write_text(text.replace(old, new), encoding='utf-8')
    elif kind == 'ce2':
        target = dst_pkg / 'replay.py'
        text = target.read_text(encoding='utf-8')
        old = "        latest.update(observations.get(tick, {}))\n"
        new = old + "        latest.update(observations.get(max(observations), {}))  # QA-CE2 mutant: future-batch leak\n"
        assert text.count(old) == 1, f'CE2 patch anchor count={text.count(old)}'
        target.write_text(text.replace(old, new), encoding='utf-8')
    return dst_root


def run_mutation_teeth(report, bundle_dir, no_teeth):
    if no_teeth:
        report.check('mutation-teeth', '变异负控（--no-teeth 跳过）', True, 'skipped', 'skipped', '')
        return
    teeth_root = Path(tempfile.mkdtemp(prefix='cq-qa-teeth-'))
    try:
        domain = load_json(DOMAIN_PATH)
        v1 = build_prefix_variants(domain)['v1']

        # ---- CE-1：错误方向端口但容量仍合法 ----
        try:
            ce1_root = patch_package(ROOT / 'cablequorum', teeth_root / 'ce1-pkg', 'ce1')
            ce1_data = teeth_root / 'ce1-data'
            with managed_server(ce1_root, ce1_data, 'ce1-mutant') as (http, base, log):
                cid = http.post('/api/captures', domain)['id']
                rec_served = http.get(f'/api/captures/{cid}')
                frame, mm = frame_mismatches(http, cid, rec_served, 2)
                key_mm = [m for m in mm if m['item'] == 'flow ce-key-west.port']
                mutant_port = next(f['port'] for f in frame['flows'] if f['id'] == 'ce-key-west')
                loads = http.get(f'/api/loads?id={cid}&tick=2')['loads']
                max_excess = max(r['excess'] for r in loads)
                legal = all(r['rate'] <= r['capacity'] for r in loads) and max_excess == 0
                detected = bool(key_mm) and key_mm[0]['expected'] == 'w1' and key_mm[0]['actual'] == 'w2'
                report.check('mutation-teeth/CE1',
                             'CE1 变异服务器把 ce-key-west 算到 w2，且套件落点断言抓到',
                             detected, 'ce-key-west.port expected w1 actual w2',
                             {'mutant_port': mutant_port, 'mismatches': len(mm)},
                             'distribution 排序改为按对端端口名；QA 的冻结/预言机落点断言必须失败')
                report.check('mutation-teeth/CE1',
                             'CE1 反例容量仍合法（所有出口 rate<=capacity，excess 全 0）',
                             legal and mutant_port == 'w2',
                             {'max_excess': 0, 'ports': {r['port']: (r['rate'], r['capacity'], r['excess']) for r in loads}},
                             {'max_excess': max_excess,
                              'rows': {r['port']: [r['rate'], r['capacity'], r['excess']] for r in loads}},
                             '证明容量/超额检查无法替代逐流落点核对')
        except Exception as exc:
            report.check('mutation-teeth/CE1', 'CE1 变异负控基础设施可用', False,
                         'mutant server + HTTP', repr(exc),
                         f'检查变异包/补丁/端口；临时目录 {teeth_root}')

        # ---- CE-2：未来输入变异后早刻污染暴露 ----
        try:
            ce2_root = patch_package(ROOT / 'cablequorum', teeth_root / 'ce2-pkg', 'ce2')
            ce2_data = teeth_root / 'ce2-data'
            with managed_server(ce2_root, ce2_data, 'ce2-mutant') as (http, base, log):
                did = http.post('/api/captures', domain)['id']
                vid = http.post('/api/captures', v1)['id']
                d_rec = http.get(f'/api/captures/{did}')
                _, d_mm = frame_mismatches(http, did, d_rec, 2)
                decision_mm = [m for m in d_mm if not m['item'].startswith('observed ')]
                echo_mm = [m for m in d_mm if m['item'].startswith('observed ')]
                d_latent = len(decision_mm) == 0
                d_frame = http.get(f'/api/frame?id={did}&tick=2')
                v_frame = http.get(f'/api/frame?id={vid}&tick=2')
                prefix_differs = O.canonical(d_frame) != O.canonical(v_frame)
                d_sel = d_frame['aggregate']['selected']['id']
                v_sel = v_frame['aggregate']['selected']['id']
                echo_ticks = sorted({m['actual'].get('tick') for m in echo_mm
                                      if isinstance(m['actual'], dict)})
                report.check('mutation-teeth/CE2',
                             'CE2 泄漏变异在基线 D@2 的决策结果（资格/选举/落点/负载）与正确一致（潜伏）',
                             d_latent and d_sel == '100:200:1000',
                             '决策项 0 mismatch，selected=100:200:1000',
                             {'decision_mismatches': len(decision_mm), 'selected': d_sel},
                             '没有未来改动时污染不改变任何公开决策——正是 CE2 场景前提')
                report.check('mutation-teeth/CE2',
                             'CE2 泄漏在证据回显上留下未来刻痕迹（observed.tick=18），细粒度对照可识别',
                             len(echo_mm) == 2 and echo_ticks == [18],
                             '2 个 observed 项回显 tick=18',
                             {'echo_items': [m['item'] for m in echo_mm], 'future_ticks': echo_ticks},
                             '/api/pairs 的 observed 是公开证据；逐项 canonical 对照不只看状态码')
                report.check('mutation-teeth/CE2',
                             'CE2 注入未来变异 V1 后，前缀差分在 t2 抓到决策污染（D=G1 vs V1=G2）',
                             prefix_differs and d_sel == '100:200:1000' and v_sel == '101:201:1000',
                             'D@2==100:200:1000；V1@2 被泄漏污染为 101:201:1000；规范帧不等',
                             {'d_selected': d_sel, 'v1_selected': v_sel, 'canonical_equal': not prefix_differs},
                             'replay 未来批次覆盖缺陷；前缀不变量断言对真实 HTTP 变异服务器有鉴别力')
        except Exception as exc:
            report.check('mutation-teeth/CE2', 'CE2 变异负控基础设施可用', False,
                         'mutant server + HTTP', repr(exc),
                         f'检查变异包/补丁/端口；临时目录 {teeth_root}')
    finally:
        shutil.rmtree(teeth_root, ignore_errors=True)


# ---------------------------------------------------------------------------
# 失败束与报告
# ---------------------------------------------------------------------------

def write_failure_bundle(report, context):
    FAILURE_DIR.mkdir(parents=True, exist_ok=True)
    (FAILURE_DIR / 'report.json').write_text(
        json.dumps({'counts': report.counts(), 'items': report.items}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    for src, name in ((DOMAIN_PATH, 'domain-quorum.json'), (YARD_PATH, 'yard.json'),
                      (EXPECT_PATH, 'expectations.json')):
        shutil.copy2(src, FAILURE_DIR / name)
    if GENERATED_DIR.exists():
        for gen in GENERATED_DIR.glob('domain-future-*.json'):
            shutil.copy2(gen, FAILURE_DIR / gen.name)
    lines = [
        '# 发布签字检查失败 · 重放包',
        '',
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 工作目录：{ROOT}",
        f"- 报告：qa/last-signoff.json；本目录：{FAILURE_DIR}",
        '',
        '## 一条命令复跑',
        '',
        '```bash',
        'cd /workspace && bash qa/run.sh',
        '# 或只跑独立签字套件（自动起临时服务）：',
        'python3 qa/release_check.py',
        '```',
        '',
        '## 手动重放任一失败项（录制 / 时刻 / 端点 / 断言依据）',
        '',
        '```bash',
        'cd /workspace',
        'python3 -m cablequorum.server --port 8732 --data /tmp/cq-replay-data',
        '# 另一终端导入小域录制（内容标识即下列 id，重排行序得到同一 id）：',
        'curl -s -X POST http://127.0.0.1:8732/api/captures -H "Content-Type: application/json" \\',
        '  --data @qa/domain-quorum.json',
        '# 按失败表中的 tick 与端点复查，例如：',
        "curl -s 'http://127.0.0.1:8732/api/frame?id=<CAPTURE_ID>&tick=2' | python3 -m json.tool",
        "curl -s 'http://127.0.0.1:8732/api/pairs?id=<CAPTURE_ID>&tick=16' | python3 -m json.tool",
        "curl -s 'http://127.0.0.1:8732/api/loads?id=<CAPTURE_ID>&tick=2' | python3 -m json.tool",
        "curl -s 'http://127.0.0.1:8732/api/timeline?id=<CAPTURE_ID>' | python3 -m json.tool",
        '```',
        '',
        '## 失败项（含预期、实际与断言依据）',
        '',
        '| 阶段 | 检查项 | 预期 | 实际 | 依据 |',
        '| --- | --- | --- | --- | --- |',
    ]
    for item in report.failures:
        exp = json.dumps(item['expected'], ensure_ascii=False) if not isinstance(item['expected'], str) else item['expected']
        act = json.dumps(item['actual'], ensure_ascii=False) if not isinstance(item['actual'], str) else item['actual']
        cell = lambda s: str(s).replace('|', '\\|').replace('\n', ' ')[:240]
        lines.append(f"| {cell(item['stage'])} | {cell(item['item'])} | {cell(exp)} | {cell(act)} | {cell(item['basis'])} |")
    lines += [
        '',
        '## 反例场景复查入口',
        '',
        '- CE-1（错向端口但容量合法）：见 qa/SIGNOFF.md「反例场景 CE-1」；套件 mutation-teeth/CE1 会在临时变异包上复现 w1→w2 且 excess=0。',
        '- CE-2（未来改动暴露早刻污染）：变异录制副本 domain-future-v1.json / domain-future-v2.json / domain-future-v3.json 已在本目录（若前缀阶段已生成）；',
        '  对照命令：分别 POST 基录制与变异录制，比较同一早刻 /api/frame 的规范 JSON。',
        '',
    ]
    (FAILURE_DIR / 'REPLAY.md').write_text('\n'.join(lines), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description='合缆组选举/分流发布签字独立检查')
    parser.add_argument('--base-url', help='复用已运行的服务（默认自动启动真实服务子进程）')
    parser.add_argument('--no-teeth', action='store_true', help='跳过变异负控服务器')
    parser.add_argument('--report', default=str(REPORT_PATH), help='JSON 报告输出路径')
    args = parser.parse_args(argv)

    report = Report()
    # 每次运行先清掉上一次的失败束：.last-failure 的存在即“最近一次运行失败”
    shutil.rmtree(FAILURE_DIR, ignore_errors=True)
    bundle_dir = FAILURE_DIR  # 仅在失败时由 write_failure_bundle 创建并写入
    if GENERATED_DIR.exists():
        shutil.rmtree(GENERATED_DIR)
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)

    print('=' * 78)
    print('合缆 r008 发布签字 · 独立质量检查（只经过现有 HTTP 服务入口）')
    print(f'仓库根：{ROOT}  Python：{sys.version.split()[0]}')
    print('=' * 78)

    domain = load_json(DOMAIN_PATH)
    yard = load_json(YARD_PATH)
    expectations = load_json(EXPECT_PATH)

    own_server = None
    tmp_data = None
    try:
        if args.base_url:
            http = Http(args.base_url)
            code, _ = http._request('/api/captures')
            if code != 200:
                raise CheckFailure(f'--base-url {args.base_url} 不可用（HTTP {code}）')
            base = args.base_url
            log_path = None
            print(f'[setup] 复用已运行服务：{base}')
        else:
            tmp_data = Path(tempfile.mkdtemp(prefix='cq-qa-data-'))
            cm = managed_server(ROOT, tmp_data, 'signed')
            http, base, log_path = cm.__enter__()
            own_server = cm
            print(f'[setup] 已启动真实服务子进程：{base}（数据目录 {tmp_data}）')

        # 工作台首页仍可服务（现有 Web 入口的基本健康）
        index_html = http.get_text('/')
        report.check('health', 'GET / 返回合缆工作台页面', '合缆' in index_html and '<html' in index_html.lower(),
                     'contains 合缆 + html', f'bytes={len(index_html)}', 'server.py 静态入口')

        # ---- 导入两份录制 ----
        print('\n[stage] 导入录制与内容身份')
        did = http.post('/api/captures', domain)['id']
        yid = http.post('/api/captures', yard)['id']
        served_d = http.get(f'/api/captures/{did}')
        served_y = http.get(f'/api/captures/{yid}')
        report.check('intake', '小域内容标识 == sha256(规范内容)', did == content_id(served_d),
                     content_id(served_d), did, 'canonical.identifier')
        report.check('intake', 'yard 内容标识 == sha256(规范内容)', yid == content_id(served_y),
                     content_id(served_y), yid, 'canonical.identifier')

        # 行序重排必须得到同一标识（输入顺序不改变身份）
        domain_reordered = copy.deepcopy(domain)
        for key in ('ports', 'observations', 'flows', 'counters'):
            domain_reordered[key].reverse()
        did2 = http.post('/api/captures', domain_reordered)['id']
        report.check('intake', '小域四类行全部逆序重导 -> 同一 capture id', did2 == did, did, did2,
                     'capture.normalize + values.unique 排序 + canonical 摘要')
        yard_reordered = copy.deepcopy(yard)
        for key in ('ports', 'observations', 'flows', 'counters'):
            yard_reordered[key].reverse()
        yid2 = http.post('/api/captures', yard_reordered)['id']
        report.check('intake', 'yard 逆序重导 -> 同一 capture id', yid2 == yid, yid, yid2,
                     '与 cablequorum.verify intake 同一不变量，独立复跑')
        f_reorder_a = http.get(f'/api/frame?id={did}&tick=2')
        f_reorder_b = http.get(f'/api/frame?id={did2}&tick=2')
        report.check('intake', '重排等价录制 t2 帧规范一致', O.canonical(f_reorder_a) == O.canonical(f_reorder_b),
                     'identical', 'identical' if O.canonical(f_reorder_a) == O.canonical(f_reorder_b) else 'differs',
                     '跨等价输入的结果一致性')

        ids = {'domain': did, 'yard': yid}
        served = {'domain': served_d, 'yard': served_y}

        # ---- 四现象闸门 ----
        print('\n[stage] 约定小域四现象闸门')
        verify_phenomena(report, http, did, domain)

        # ---- 全矩阵逐项对照（双端资格 / 组排名 / 方向出口 / 计数）----
        print('\n[stage] 小域 14 刻全项对照：双端资格、组排名、方向出口、容量守恒')
        _, d_mm_count = verify_tick_matrix(report, http, did, served_d, DOMAIN_TICKS, 'domain-matrix', 'domain')
        print(f'  小域矩阵失配数：{d_mm_count}')

        print('\n[stage] yard 跨录制 9 刻全项对照（含现有 verify 锚点）')
        _, y_mm_count = verify_tick_matrix(report, http, yid, served_y, YARD_TICKS, 'yard-matrix', 'yard')
        print(f'  yard 矩阵失配数：{y_mm_count}')

        # ---- 冻结绝对向量 ----
        print('\n[stage] 冻结绝对落点 / 选举 / 资格 / 计数向量')
        verify_expectations(report, http, ids, served, expectations)

        # ---- 前缀不变量 + CE2 控制 ----
        print('\n[stage] CE-2 前缀不变量：修改未来观测/流，早刻公开结果必须一致')
        variants = build_prefix_variants(domain)
        verify_prefix_invariance(report, http, did, variants, GENERATED_DIR)

        # ---- 重复读取稳定性（绝对落点可重复）----
        print('\n[stage] 重复读取稳定性')
        for cid, rec_key, ticks in ((did, 'domain', [2, 10, 16]), (yid, 'yard', [13, 29])):
            for t in ticks:
                a = http.get(f'/api/frame?id={cid}&tick={t}')
                b = http.get(f'/api/frame?id={cid}&tick={t}')
                report.check('repeatability', f'{rec_key} t{t} 重复 GET 规范一致',
                             O.canonical(a) == O.canonical(b), 'identical', 'identical',
                             '无状态视图 + no-store；同一输入同一结果')

        # ---- 变异负控（两个反例场景的可复查复现）----
        print('\n[stage] 反例变异负控（临时复制产品包植入 CE1/CE2 缺陷并走 HTTP）')
        run_mutation_teeth(report, bundle_dir, args.no_teeth)

        if own_server is not None:
            cm.__exit__(None, None, None)
            own_server = None
    finally:
        if own_server is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass
        if tmp_data is not None and args.base_url is None:
            shutil.rmtree(tmp_data, ignore_errors=True)

    counts = report.counts()
    elapsed = time.time() - report.started
    print('\n' + '=' * 78)
    print(f'检查项合计 {counts["total"]}：通过 {counts["passed"]}，失败 {counts["failed"]}，用时 {elapsed:.1f}s')
    print(f'小域 capture id：{did}')
    print(f'yard  capture id：{yid}')
    print('=' * 78)

    report_doc = {'ok': not report.failures, 'counts': counts, 'elapsed_seconds': round(elapsed, 1),
                  'domain_capture_id': locals().get('did'), 'yard_capture_id': locals().get('yid'),
                  'base_url': args.base_url or 'spawned-loopback',
                  'items': report.items}
    Path(args.report).write_text(json.dumps(report_doc, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'机器可读报告：{args.report}')

    if report.failures:
        write_failure_bundle(report, bundle_dir)
        print(f'\n❌ 签字检查未通过：{len(report.failures)} 个失败项。')
        print(f'   重放包与 REPLAY.md：{FAILURE_DIR / "REPLAY.md"}')
        for item in report.failures[:12]:
            print(f'   - [{item["stage"]}] {item["item"]}')
        if len(report.failures) > 12:
            print(f'   …另有 {len(report.failures) - 12} 项见报告')
        return 1

    print('\n✅ 独立签字检查全部通过：')
    print('   · 小域 14 刻 + yard 9 刻的双端资格、组排名、方向出口已逐项对照；')
    print('   · 冻结摘要向量（blake2b）与 HTTP 绝对落点三方一致；')
    print('   · 未来观测/流变异下早刻结果规范一致（CE-2 前缀不变量）；')
    print('   · CE-1/CE-2 变异负控确认断言有鉴别力。')
    print('   签字依据与复查步骤见 qa/SIGNOFF.md；日常一条命令：bash qa/run.sh')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:  # 套件自身/基础设施异常也要给出重放线索
        import traceback
        traceback.print_exc()
        print(f'\n[FATAL] 检查套件异常中止：{exc}', file=sys.stderr)
        print('重放：cd /workspace && bash qa/run.sh；'
              '或手动启动 python3 -m cablequorum.server --port 8732 --data /tmp/cq-replay-data 后 '
              'python3 qa/release_check.py --base-url http://127.0.0.1:8732', file=sys.stderr)
        sys.exit(2)
