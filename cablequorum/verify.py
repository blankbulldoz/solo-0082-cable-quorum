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


def recovery(probe):
    key = probe.request('/api/captures', example('recovery'))['id']
    plan = {'id': key, 'plan': example('holddown')}
    timeline = {row['tick']: row for row in probe.request(f'/api/timeline?id={key}')}
    assert max(timeline) == 100 and 15 not in timeline
    assert timeline[5]['status'] == 'holding' and timeline[5]['capacity'] == 0
    assert timeline[8]['status'] == 'below_min'
    assert timeline[24]['status'] == 'holding' and timeline[24]['members'] == 3
    assert timeline[30]['status'] == 'up' and timeline[30]['capacity'] == 3000
    assert timeline[40]['status'] == 'up' and timeline[40]['members'] == 2
    assert timeline[45]['status'] == 'below_min'
    assert timeline[50]['status'] == 'holding' and timeline[60]['status'] == 'below_min'
    assert timeline[74]['status'] == 'up' and timeline[74]['group'] == '11:21:1000'
    assert timeline[76]['status'] == 'holding' and timeline[76]['group'] == '12:22:1000'
    assert timeline[76]['capacity'] == 0
    assert timeline[86]['status'] == 'up' and timeline[86]['group'] == '12:22:1000'
    assert timeline[90]['status'] == 'below_min'
    assert timeline[94]['status'] == 'holding' and timeline[100]['status'] == 'holding'
    frame = lambda tick: probe.request(f'/api/frame?id={key}&tick={tick}')
    assert frame(20)['aggregate']['recover_at'] == 30
    assert frame(48)['tick'] == 48 and frame(48)['aggregate']['status'] == 'below_min'
    assert all(flow['status'] == 'blocked' for flow in frame(20)['flows'])
    assert all(flow['status'] == 'forwarded' for flow in frame(30)['flows'])
    assert frame(76)['aggregate']['selected']['id'] == '12:22:1000'
    loads = probe.request(f'/api/loads?id={key}&tick=30')
    assert {row['port'] for row in loads['loads']} == {'w01', 'w02', 'w03', 'e01', 'e02', 'e03'}
    result = probe.request('/api/compare', plan)
    ticks = [row['tick'] for row in result]
    assert ticks == sorted(set(ticks))
    rows = {row['tick']: row for row in result}
    assert rows[25]['base']['status'] == 'holding' and rows[25]['candidate']['status'] == 'up'
    assert rows[30]['base']['status'] == 'up' and rows[30]['candidate']['status'] == 'below_min'
    assert rows[45]['base']['status'] == rows[45]['candidate']['status'] == 'below_min'
    assert rows[55]['base']['status'] == 'holding' and rows[55]['candidate']['status'] == 'up'
    assert rows[60]['base']['status'] == rows[60]['candidate']['status'] == 'below_min'
    assert rows[69]['base']['status'] == 'holding' and rows[69]['candidate']['status'] == 'up'
    assert rows[76]['base']['status'] == rows[76]['candidate']['status'] == 'holding'
    assert rows[81]['base']['status'] == 'holding' and rows[81]['candidate']['status'] == 'up'
    assert rows[86]['base']['status'] == rows[86]['candidate']['status'] == 'up'
    assert rows[99]['base']['status'] == 'holding' and rows[99]['candidate']['status'] == 'up'
    for tick, point in timeline.items():
        assert rows[tick]['base']['status'] == point['status']
    for tick in (25, 30, 55, 69, 81, 99):
        assert rows[tick]['flows']
        assert rows[tick]['base']['status'] == frame(tick)['aggregate']['status']
    receipt = probe.request('/api/seal', plan)
    assert probe.request('/api/verify', receipt)['id'] == receipt['id']


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters, trial, seal, handoff, export, recovery)}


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
