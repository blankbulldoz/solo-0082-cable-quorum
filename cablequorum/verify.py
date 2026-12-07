"""Bounded checks against the deployed HTTP entry point and synthetic demo inputs."""
import argparse
from contextlib import contextmanager
import csv
from copy import deepcopy
from io import StringIO
import json
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .server import ROOT, create_server


def example(name):
    return json.loads((ROOT / 'examples' / f'{name}.json').read_text(encoding='utf-8'))


@contextmanager
def loopback():
    with TemporaryDirectory(prefix='cable-quorum-') as directory, create_server(0, directory, False) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .05})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


class Probe:
    def __init__(self, base):
        self.base = base
        self.capture = example('yard')
        self.key = self.request('/api/captures', self.capture)['id']
        self.plan = {'id': self.key, 'plan': example('outage')}

    def request(self, path, payload=None, status=200):
        data = json.dumps(payload).encode() if payload is not None else None
        try:
            response = urlopen(Request(self.base + path, data, {'Content-Type': 'application/json'}), timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            assert response.code == status, (path, response.code, status)
            body = response.read().decode()
            if response.headers.get_content_type() == 'application/json':
                return json.loads(body)
            return body

    def view(self, name, tick=0):
        return self.request(f'/api/{name}?id={self.key}&tick={tick}')


def intake(probe):
    assert '端口复核' in probe.request('/')
    assert probe.request('/examples/yard.json') == probe.capture
    reordered = deepcopy(probe.capture)
    for key in ('ports', 'observations', 'flows', 'counters'):
        reordered[key].reverse()
    assert probe.request('/api/captures', reordered)['id'] == probe.key
    reordered['observations'].append(deepcopy(reordered['observations'][0]))
    probe.request('/api/captures', reordered, 400)
    assert len(probe.request('/api/captures')) == 1


def reopen(probe):
    saved = probe.request('/api/captures')[0]
    assert saved['id'] == probe.key
    content = probe.request('/api/captures/' + saved['id'])
    assert content['systems'] == probe.capture['systems']
    assert content['min_links'] == 2
    probe.request('/api/captures/absent', status=404)


def pairing(probe):
    at_nine = {r['port']: r['status'] for r in probe.view('pairs', 9)}
    assert at_nine['e04'] == 'waiting' and at_nine['w01'] == 'peer_waiting'
    at_29 = {r['port']: r['status'] for r in probe.view('pairs', 29)}
    assert at_29['e02'] == at_29['w02'] == 'key_mismatch'
    assert len([r for r in probe.view('pairs', 0) if r['status'] == 'ready']) == 10


def election(probe):
    assert probe.view('frame', 0)['aggregate']['selected']['id'] == '17:27:1000'
    assert probe.view('frame', 13)['aggregate']['selected']['id'] == '18:28:1000'
    no_ports = deepcopy(probe.capture)
    no_ports['observations'] = []
    key = probe.request('/api/captures', no_ports)['id']
    frame = probe.request(f'/api/frame?id={key}&tick=0')
    assert frame['aggregate']['status'] == 'no_group' and frame['flows'][0]['status'] == 'blocked'


def timeline(probe):
    ticks = probe.view('timeline')
    boundaries = [point['tick'] for point in ticks]
    assert boundaries == sorted(set(boundaries))
    assert set((0, 8, 9, 13, 29, 42)).issubset(boundaries)
    by_tick = {row['tick']: row for row in ticks}
    assert by_tick[13]['capacity'] == 2000 and by_tick[42]['offered'] == 0
    probe.request(f'/api/frame?id={probe.key}&tick=43', status=400)


def load(probe):
    frame = probe.view('loads', 12)
    mapped = {flow['id']: flow for flow in frame['flows']}
    assert {r['side'] for r in frame['loads']} == {'west', 'east'}
    assert 'status-west' in mapped and 'labels-east' not in mapped
    for row in frame['loads']:
        assert row['rate'] == sum(mapped[flow]['rate'] for flow in row['flows'])
        assert all(mapped[flow]['port'] == row['port'] for flow in row['flows'])
    assert 'catalog-west' not in {r['id'] for r in probe.view('loads', 29)['flows']}


def counters(probe):
    by_port = lambda tick: {r['port']: r for r in probe.view('counters', tick)}
    assert by_port(0)['w01']['status'] == 'first'
    assert by_port(8)['w01']['tx_mbps'] == 440
    assert by_port(16)['w01']['window'] == [8, 16]
    assert by_port(24)['w01']['status'] == 'reset'
    assert by_port(9)['w01']['status'] == 'missing'


def trial(probe):
    rows = probe.request('/api/compare', probe.plan)
    by_tick = {row['tick']: row for row in rows}
    assert by_tick[5]['base']['capacity'] == 3000 and by_tick[5]['candidate']['capacity'] == 2000
    assert by_tick[5]['candidate']['excess'] > 0
    assert by_tick[24]['tick'] == 24
    bad = deepcopy(probe.plan)
    bad['plan']['disabled'][0]['port'] = 'unknown'
    probe.request('/api/compare', bad, 400)
    repeat = probe.view('frame', 5)
    assert repeat['aggregate']['selected']['capacity'] == 3000


def seal(probe):
    receipt = probe.request('/api/seal', probe.plan)
    assert probe.request('/api/seal', probe.plan) == receipt
    assert probe.request('/api/receipts') == [{'id': receipt['id'], 'title': probe.capture['title']}]
    assert probe.request('/api/receipts/' + receipt['id']) == receipt
    probe.request('/api/receipts/absent', status=404)


def handoff(probe):
    receipt = probe.request('/api/seal', probe.plan)
    with loopback() as base:
        other = object.__new__(Probe)
        other.base = base
        forged = dict(receipt, plan=dict(receipt['plan'], min_links=3))
        other.request('/api/verify', forged, 400)
        assert other.request('/api/captures') == other.request('/api/receipts') == []
        assert other.request('/api/verify', receipt)['id'] == receipt['id']
        assert other.request('/api/captures')[0]['id'] == probe.key
        assert other.request('/api/receipts/' + receipt['id']) == receipt


def export(probe):
    rows = list(csv.DictReader(StringIO(probe.view('export'))))
    assert rows and {'west', 'east'} <= {r['side'] for r in rows}
    assert any(row['tick'] == '13' and row['port'] == 'w04' for row in rows)
    probe.request('/api/export?id=absent', status=404)


def cutover(probe):
    key_capture = example('cutover-key')
    key_id = probe.request('/api/captures', key_capture)['id']
    key_plan = example('cutover-key-plan')
    body = {'id': key_id, **key_plan}
    first = probe.request('/api/cutover', body)
    assert first['model'] == 'cq-cutover-1' and first['tick'] == 0
    assert first['feasible'] is True and first['infeasible'] is None
    assert first['summary']['compliant_orders'] == 90
    assert first['summary']['safe_complete_orders'] == 54
    assert first['summary']['best_switch_count'] == 6
    best = first['best']
    assert best['sequence'] == [
        'w1-rekey', 'e1-rekey', 'w3-rekey', 'e3-rekey', 'w2-rekey', 'e2-rekey']
    assert best['cost'] == 6 and len(best['steps']) == 7
    assert all(step['safe'] for step in best['steps'])
    assert all(step['aggregate'] and step['pairs'] is not None and step['key_flows']
               and step['loads'] is not None for step in best['steps'])
    after_first = best['steps'][1]
    assert after_first['action']['id'] == 'w1-rekey' and after_first['switch_count'] == 3
    assert {k['id']: (k['port'], k['switched_from'], k['switched']) for k in after_first['key_flows']} == {
        'key-copier': ('w2', 'w1', True), 'key-index': ('w2', 'w1', True),
        'key-sync': ('w2', 'w1', True)}
    after_fourth = best['steps'][4]
    assert after_fourth['action']['id'] == 'e3-rekey' and after_fourth['switch_count'] == 3
    assert all(k['port'] == 'w1' and k['switched_from'] == 'w2' for k in after_fourth['key_flows'])
    # 同样输入重复请求必须得到完全一致的最优顺序（稳定裁决）。
    repeat = probe.request('/api/cutover', body)
    assert repeat['best'] == best
    by_name = {p['name']: p for p in first['probes']}
    pair = by_name['逐对切换：完成一对双端键再动下一对']
    batch = by_name['先改完三端西键，再统一改东键']
    assert pair['compliant'] is True and pair['safe'] is True and pair['cost'] == 9
    assert batch['compliant'] is True and batch['safe'] is False
    assert batch['first_failure']['at_step'] == 3 and batch['first_failure']['action'] == 'w3-rekey'
    assert batch['first_failure']['class_codes'] == ['no_group', 'key_mismatch']
    assert all(step['safe'] for step in pair['steps'])

    dead_capture = example('cutover-deadlock')
    dead_id = probe.request('/api/captures', dead_capture)['id']
    dead_plan = example('cutover-deadlock-plan')
    dead = probe.request('/api/cutover', {'id': dead_id, **dead_plan})
    assert dead['feasible'] is False and dead['best'] is None
    inf = dead['infeasible']
    assert inf['total_compliant_orders'] == 90
    assert inf['orders_scanned'] == 90 and inf['scan_truncated'] is False
    codes = {row['code'] for row in inf['blocker_classes']}
    assert {'egress_overload', 'key_mismatch'} <= codes
    assert len(inf['order_failure_summary']) == 1
    signature = inf['order_failure_summary'][0]
    assert signature['order_count'] == 90
    assert 'egress_overload' in signature['class_codes']
    assert len(inf['dead_ends']) == 6
    assert dead['initial']['safe'] is True
    dead_action_ids = {a['id'] for a in dead_plan['actions']}
    for sample in inf['failure_examples']:
        if sample['kind'] == 'order_first_failure':
            assert sorted(sample['order']) == sorted(dead_action_ids)
            assert sample['failure']['sequence'] == sample['order']
    for frontier in inf['dead_ends']:
        assert frontier['blocked_next']
        for nxt in frontier['blocked_next']:
            assert nxt['result']['class_codes']
            assert any(v['code'] == 'egress_overload' and v['excess'] > 0
                       for v in nxt['result']['violations'])
    # 逐步证据中必须能看到“有出口但超额”的关键流明细（中断判据的可复算证据）。
    overload_evidence = [v for summary in inf['order_failure_summary']
                         for v in summary['example']['violations']
                         if v['code'] == 'egress_overload']
    assert overload_evidence and overload_evidence[0]['excess'] == 200

    # 输入校验：未知关键流、依赖环、未登记端口均拒绝；未知录制标识 404。
    bad_flow = deepcopy(body)
    bad_flow['key_flows'] = ['ghost-flow']
    probe.request('/api/cutover', bad_flow, 400)
    cyclic = {'id': key_id, 'tick': 0, 'key_flows': ['key-copier'], 'hash': key_plan['hash'],
              'min_links': 1, 'actions': [
                  {'id': 'a', 'side': 'west', 'port': 'w1', 'op': 'set_key', 'key': 1,
                   'peer_key': 2, 'after': ['b']},
                  {'id': 'b', 'side': 'east', 'port': 'e1', 'op': 'set_key', 'key': 2,
                   'peer_key': 1, 'after': ['a']}]}
    probe.request('/api/cutover', cyclic, 400)
    bad_port = deepcopy(body)
    bad_port['actions'][0]['port'] = 'w99'
    probe.request('/api/cutover', bad_port, 400)
    probe.request('/api/cutover', {**key_plan, 'id': 'absent-capture'}, 404)


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters,
                                      trial, seal, handoff, export, cutover)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workflow', choices=CHECKS, nargs='?')
    args = parser.parse_args()
    for name in ([args.workflow] if args.workflow else CHECKS):
        with loopback() as base:
            CHECKS[name](Probe(base))
        print(f'{name} OK')


if __name__ == '__main__':
    main()
