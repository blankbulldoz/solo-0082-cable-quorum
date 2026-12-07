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


def attribution(probe):
    task = json.loads((ROOT / 'examples' / 'attribution-task.json').read_text(encoding='utf-8'))
    report = probe.request('/api/attribution', task)
    assert report['schema'] == 'cq-attribution-1'
    assert report['consistent'] is True
    assert report['evidence_summary']['total'] == 4
    assert report['evidence_summary']['explained'] == 4
    assert report['evidence_summary']['conflict'] == 0
    for row in report['evidence']:
        assert row['verdict'] == 'explained'
        assert row['matching_modes'] == ['l2', 'l3', 'l4']
        assert row['separates'] is True  # 多模式同出口：本条记录分不开它们
    assert report['residual_count'] == 9
    assert report['side_candidates']['west']['surviving'] == ['l2', 'l3', 'l4']
    assert report['side_candidates']['east']['surviving'] == ['l2', 'l3', 'l4']
    assert report['claimed_state'] == {'west': 'still_possible', 'east': 'still_possible'}

    fixed = report['fixed']['best']
    assert [action['id'] for action in fixed['actions']] == ['q-final-w', 'q-post-e']
    assert (fixed['worst'], fixed['confirmed'], fixed['base_count']) == (1, 9, 9)
    assert len(fixed['branches']) == 9 and all(branch['confirmed'] for branch in fixed['branches'])
    for entry in report['fixed']['ranked']:
        assert entry['slot_pair'][0] != entry['slot_pair'][1]  # 同时段不得并排两次采集

    adaptive = report['adaptive']['best']
    assert adaptive['first']['id'] == 'q-first-w'
    policy = {node['first_reading']['port']: node for node in adaptive['policy']}
    assert set(policy) == {'w11', 'w12'}
    assert policy['w11']['decision']['item_id'] == 'q-final-w'   # 首读留在西端
    assert policy['w12']['decision']['item_id'] == 'q-final-e'   # 首读指向 l4 后改接东端
    confirmed_east = [b for b in policy['w12']['branches'] if b['combo_keys'] == ['l4+l2']]
    assert confirmed_east and confirmed_east[0]['confirmed'] is True
    demo = report['switch_demo']
    assert demo is not None and demo['flips_side'] is True
    assert {branch['final_side'] for branch in demo['branches']} == {'west', 'east'}

    repeat = probe.request('/api/attribution', task)
    assert repeat['fingerprint'] == report['fingerprint']  # 同输入稳定复算

    cap_id = report['capture_id']
    conflict = probe.request('/api/attribution', {
        'id': cap_id,
        'evidence': [{'id': 'c1', 'tick': 24, 'side': 'west', 'flow': 'mq-first-w', 'port': 'w01'}],
    })
    row = conflict['evidence'][0]
    assert row['verdict'] == 'conflict' and row['reason'] == 'egress_not_member'
    assert conflict['consistent'] is False

    inactive = probe.request('/api/attribution', {
        'id': cap_id,
        'evidence': [{'id': 'c2', 'tick': 24, 'side': 'west', 'flow': 'ev-w1', 'port': 'w02'}],
    })
    assert inactive['evidence'][0]['reason'] == 'flow_inactive'

    missing = probe.request('/api/attribution', {
        'id': cap_id,
        'evidence': [{'id': 'm1', 'tick': 8, 'side': 'west', 'flow': 'ev-w1', 'port': None}],
    })
    assert missing['evidence'][0]['verdict'] == 'missing'
    assert missing['residual_count'] == 9

    probe.request('/api/attribution', {
        'id': cap_id,
        'evidence': [{'tick': 1, 'side': 'west', 'flow': 'ghost', 'port': 'w01'}],
    }, 400)
    probe.request('/api/attribution', {
        'id': cap_id, 'menu': task['menu'], 'campaign': {'final_slot': 'missing-slot'},
    }, 400)

    yard_missing = probe.request('/api/attribution', {
        'id': probe.key,
        'evidence': [{'id': 'y-m', 'tick': 0, 'side': 'west', 'flow': 'copier-west', 'port': None}],
    })
    assert yard_missing['evidence'][0]['verdict'] == 'missing'
    assert yard_missing['capture_id'] == probe.key


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters, trial, seal, handoff, export, attribution)}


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
