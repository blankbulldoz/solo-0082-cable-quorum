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


def commitment(probe):
    from .commitment import choose, load_example_result

    capture = example('keyflow')
    key = probe.request('/api/captures', capture)['id']
    doc = example('keyflow-choice')
    doc['id'] = key
    result = probe.request('/api/commitment', doc)

    bandwidth = result['selection']['bandwidth']
    named = result['selection']['named']
    assert bandwidth['group_id'] == '12:22:1000' and bandwidth['score'] == 900
    assert named['group_id'] == '11:21:1000' and named['score'] == 3
    assert result['contrast']['same_choice'] is False

    groups = {group['id']: group for group in result['groups']}
    assert [group['id'] for group in result['groups']] == [
        '12:22:1000', '11:21:1000', '13:23:1000']
    assert groups['13:23:1000']['eligible'] is False
    assert groups['13:23:1000']['ineligible_reason'] == 'below_min'
    assert all(row['group_id'] != '13:23:1000' for row in bandwidth['ranking'])
    assert all(row['group_id'] != '13:23:1000' for row in named['ranking'])

    overturn = result['contrast']['overturn']
    assert overturn['scenario_id'] == 'load-peak'
    assert overturn['side'] == 'east' and overturn['port'] == 'kb-e2'
    assert overturn['flow_id'] == 'ne-2' and overturn['excess'] == 50
    assert any(co['id'] == 'op-e' and co['rate'] == 750 for co in overturn['co_flows'])

    group_a = groups['11:21:1000']
    binding = next(row for row in group_a['bandwidth']['per_scenario']
                   if row['scenario_id'] == 'load-peak')
    assert binding['critical_served'] == 400 and binding['critical_failed_rate'] == 500
    trace = binding['failures'][0]
    assert trace['side'] == 'west' and trace['port'] == 'ka-w1'
    assert trace['flow_id'] == 'cw-b' and trace['excess'] == 100
    assert any(co['id'] == 'op-w' for co in trace['co_flows'])

    for group in result['groups']:
        for projection in group['projections']:
            for link in projection['links']:
                on_port = [v for v in projection['flows']
                           if v['side'] == link['side'] and v['port'] == link['port']]
                assert link['rate'] == sum(v['rate'] for v in on_port)
                assert link['excess'] == max(0, link['rate'] - link['capacity'])
            for verdict in projection['flows']:
                if verdict['port'] is not None:
                    assert verdict['pass'] == (verdict['excess'] == 0)

    b_named = {row['id']: row for row in groups['12:22:1000']['named']['flows']}
    assert b_named['ne-2']['guaranteed'] is False
    assert {item['scenario_id'] for item in b_named['ne-2']['appearances']} == {
        'load-day', 'load-peak'}
    assert all(row['guaranteed'] for row in groups['11:21:1000']['named']['flows'])
    assert result['context']['current_group'] == '12:22:1000'

    csv_text = probe.request('/api/commitment/export', doc)
    exported = list(csv.DictReader(StringIO(csv_text)))
    assert exported and 'overturn' not in csv_text
    assert any(row['group_id'] == '12:22:1000'
               and row['scenario_id'] == 'load-peak' and row['flow_id'] == 'ne-2'
               and row['verdict'] == 'fail' and row['egress_port'] == 'kb-e2'
               and row['excess_mbps'] == '50' for row in exported)
    assert any(row['group_id'] == '13:23:1000' and row['below_min_gate'] == 'true'
               for row in exported)
    assert any(row['roles'] == 'critical;named' and row['flow_id'] == 'cw-a' for row in exported)

    probe.request('/api/commitment', {'id': 'absent', 'at': 0, 'plan': doc['plan'],
                                      'critical': doc['critical'], 'named': doc['named'],
                                      'scenarios': doc['scenarios']}, 404)
    bad_plan = deepcopy(doc)
    bad_plan['plan']['disabled'] = [{'side': 'west', 'port': 'ghost', 'start': 0, 'end': 5}]
    probe.request('/api/commitment', bad_plan, 400)
    bad_scenarios = deepcopy(doc)
    bad_scenarios['scenarios'] = []
    probe.request('/api/commitment', bad_scenarios, 400)
    probe.request('/api/commitment', {'scenarios': doc['scenarios']}, 400)

    at_ten = deepcopy(doc)
    at_ten['at'] = 10
    r10 = probe.request('/api/commitment', at_ten)
    assert r10['context']['current_group'] == '11:21:1000'
    assert probe.request(f'/api/frame?id={key}&tick=10')['aggregate']['selected']['id'] == '11:21:1000'
    assert probe.request(f'/api/frame?id={key}&tick=0')['aggregate']['selected']['id'] == '12:22:1000'
    # 第 10 秒 kb-w3 中断后 A/B 同为 2 成员、投影同分：并列保留基线当前组 A
    assert r10['selection']['bandwidth']['group_id'] == '11:21:1000'
    assert r10['selection']['bandwidth']['tie_rule'] == 'current_continuity'
    assert r10['selection']['named']['tie_rule'] == 'current_continuity'
    active = {flow['id'] for flow in probe.request(f'/api/loads?id={key}&tick=21')['flows']}
    capture_flow_ids = {flow['id'] for flow in capture['flows']}
    assert {'cw-b', 'ne-2', 'audit-west'} <= capture_flow_ids
    assert 'cw-b' not in active and 'ne-2' not in active and 'cw-a' in active

    def ev(group_id, rank, bandwidth_score=0, named_score=0, eligible=True):
        return {'id': group_id, 'rank': rank, 'eligible': eligible,
                'bandwidth': {'score': bandwidth_score}, 'named': {'score': named_score}}

    ranked = choose([ev('cap', 0, bandwidth_score=100), ev('crit', 1, named_score=3)],
                    'named', 'cap')
    assert ranked['group_id'] == 'crit' and ranked['tie_rule'] == 'unique_top'
    tied_current = choose([ev('g1', 0, 100), ev('gcur', 1, 100)], 'bandwidth', 'gcur')
    assert tied_current['group_id'] == 'gcur' and tied_current['tie_rule'] == 'current_continuity'
    tied_order = choose([ev('g1', 0, 100), ev('g2', 1, 100), ev('gcur', 2, 50)],
                       'bandwidth', 'gcur')
    assert tied_order['group_id'] == 'g1' and tied_order['tie_rule'] == 'existing_order'
    excluded = choose([ev('bad', 0, 999, eligible=False), ev('ok', 1, 100)],
                      'bandwidth', 'bad')
    assert excluded['group_id'] == 'ok'

    _record, _document, demo = load_example_result()
    assert demo['selection']['bandwidth']['group_id'] == '12:22:1000'
    assert demo['selection']['named']['group_id'] == '11:21:1000'


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters, trial, seal, handoff, export, commitment)}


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
