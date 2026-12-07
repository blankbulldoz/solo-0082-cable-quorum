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


def reconcile(probe):
    demo = example('reconcile-demo')
    preset = example('reconcile-preset')
    assert probe.request('/examples/reconcile-demo.json') == demo
    assert probe.request('/examples/reconcile-preset.json') == preset
    key = probe.request('/api/captures', demo)['id']
    request = dict(preset['request'])

    result = probe.request('/api/reconcile', {'id': key, **request})
    assert result['signable'] is True
    assert result['pairing']['continuous'] is True
    assert result['cap']['sender_cap_bps'] == result['cap']['receiver_cap_bps'] == 12_500_000
    whole = result['whole']['difference']
    assert (whole['low'], whole['high']) == (30_000_000, 30_000_000)
    cut = result['cut']
    by_id = {seg['id']: seg for seg in cut['segments']}
    assert (by_id['left']['difference']['low'], by_id['left']['difference']['high']) == (-10_000_000, 35_000_000)
    assert (by_id['right']['difference']['low'], by_id['right']['difference']['high']) == (-5_000_000, 40_000_000)
    assert by_id['left']['must_exceed'] is False and by_id['left']['may_exceed'] is True
    assert by_id['right']['must_exceed'] is False and by_id['right']['may_exceed'] is True
    assert cut['tolerance_sum_bytes'] == 20_000_000
    assert cut['disjunction']['guaranteed'] is True
    assert cut['disjunction']['rule'] == 'whole_exceeds_tolerance_sum'
    assert cut['attribution']['segment'] is None
    assert cut['attribution']['status'] == 'cannot_identify'
    # 接收端跨切点自然窗口的容量收紧界：[5,000,000, 50,000,000]
    cross = next(w for w in result['ends']['receiver']['windows'] if w['start'] == 6 and w['end'] == 20)
    assert cross['bounds']['left'] == {'low': 5_000_000, 'high': 50_000_000}

    # GET 查询参数入口给出同一份结论
    query = ('/api/reconcile?id=' + key + '&west=w09&east=e09&direction=west'
             '&start=0&end=20&cut=10&tol_left=10000000&tol_right=10000000')
    via_get = probe.request(query)
    assert via_get['whole']['difference'] == whole
    assert via_get['cut']['disjunction'] == cut['disjunction']

    # 签署 -> 重复签署同件 -> 列表/下载 -> 导入复算
    attestation = probe.request('/api/reconcile-sign', {'id': key, **request})
    assert attestation['model'] == 'cq-reconcile-1' and attestation['id']
    assert probe.request('/api/reconcile-sign', {'id': key, **request})['id'] == attestation['id']
    listings = probe.request('/api/reconciliations')
    assert listings == [{'id': attestation['id'], 'title': demo['title']}]
    assert probe.request('/api/reconciliations/' + attestation['id']) == attestation
    verified = probe.request('/api/verify', attestation)
    assert verified['kind'] == 'reconcile' and verified['capture_id'] == key
    probe.request('/api/reconciliations/absent', status=404)

    def anomaly(name, mutate, code, scope_start, scope_end, sample_ticks):
        raw = deepcopy(demo)
        mutate(raw)
        bad_key = probe.request('/api/captures', raw)['id']
        verdict = probe.request('/api/reconcile', {'id': bad_key, **request})
        assert verdict['signable'] is False, name
        issues = [issue for issue in verdict['issues'] if issue['code'] == code]
        assert issues, (name, [i['code'] for i in verdict['issues']])
        issue = issues[0]
        assert issue['scope']['start'] == scope_start and issue['scope']['end'] == scope_end, (name, issue['scope'])
        assert [sample['tick'] for sample in issue['samples']] == sample_ticks
        probe.request('/api/reconcile-sign', {'id': bad_key, **request}, status=400)
        print(f'  reconcile anomaly {name} OK')

    def reset(raw):
        for sample in raw['counters']:
            if sample['side'] == 'east' and sample['port'] == 'e09' and sample['tick'] == 20:
                sample['epoch'] = 'gen-e9-reset'

    def pair_change(raw):
        raw['observations'].append({
            'tick': 12, 'side': 'west', 'port': 'w09', 'carrier': True, 'sync': True,
            'collect': True, 'distribute': True, 'speed': 100, 'key': 41,
            'peer_system': 'edge-b', 'peer_port': 'e99', 'peer_key': 77})

    def missing_sample(raw):
        raw['counters'] = [s for s in raw['counters']
                            if not (s['side'] == 'east' and s['port'] == 'e09' and s['tick'] == 0)]

    def cap_conflict(raw):
        for sample in raw['counters']:
            if sample['side'] == 'east' and sample['port'] == 'e09' and sample['tick'] == 20:
                sample['rx'] = 999_000_000

    anomaly('reset', reset, 'reset', 6, 20, [6, 20])
    anomaly('pair-replaced', pair_change, 'pair_replaced', 12, 20, [12, 0])
    anomaly('missing-anchor', missing_sample, 'missing_anchor', 0, 6, [6])
    anomaly('cap-conflict', cap_conflict, 'cap_conflict', 6, 20, [6, 20])

    # 反向方向（东→西）同样可算且可签署
    reverse = probe.request('/api/reconcile', {'id': key, **{**request, 'direction': 'east'}})
    assert reverse['signable'] is True and reverse['whole']['difference'] == {
        'low': 4_000_000, 'high': 4_000_000, 'low_mbps': 1.6, 'high_mbps': 1.6}


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters,
                                     reconcile, trial, seal, handoff, export)}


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
