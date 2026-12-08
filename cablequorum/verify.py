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


def drain(probe):
    demo = example('drain-demo')
    key = probe.request('/api/captures', demo)['id']
    plan = example('drain-plan')
    request = {'id': key, 'plan': plan}
    rows = probe.request('/api/compare', request)
    # 整段重放确定性：同样的候选第二次试算必须逐行一致（封存摘要也依赖这一点）。
    assert rows == probe.request('/api/compare', request)
    by_tick = {row['tick']: row for row in rows}
    assert [row['tick'] for row in rows] == sorted(by_tick)
    assert {6, 9, 10, 12, 16, 24}.issubset(by_tick)

    window = by_tick[6]['drain']['windows'][0]
    assert (window['side'], window['port'], window['start'], window['end'], window['state']) == (
        'west', 'w03', 6, 24, 'draining')
    assert window['member'] == {'west': 'w03', 'east': 'e03', 'speed': 1000, 'group': '11:21:1000'}
    pins = {pin['id']: pin for pin in window['pins']}
    assert set(pins) == {'old-west-a', 'old-west-b', 'old-east-a'}
    assert pins['old-west-a']['egress'] == pins['old-west-b']['egress'] == 'w03'
    assert pins['old-east-a']['egress'] == 'e03'
    newcomers = {flow['id']: flow for flow in window['new_flows']}
    assert newcomers['new-west-at6']['start'] == 6
    # 窗口起点恰好有新流：不算入口旧占用，排空路由把它分到幸存者 w01。
    assert newcomers['new-west-at6']['port'] == 'w01'

    changed_at_nine = {change['id']: change for change in by_tick[9]['flows']}
    assert (changed_at_nine['new-east-later']['old']['port'],
            changed_at_nine['new-east-later']['new']['port']) == ('e01', 'e02')

    ended = {pin['id']: pin for pin in by_tick[10]['drain']['windows'][0]['pins']}['old-west-a']
    assert ended['outcome'] == 'ended' and ended['release_tick'] == 10

    broken = by_tick[12]['drain']['windows'][0]
    assert any(event['kind'] == 'break' and event['tick'] == 12 for event in broken['events'])
    broken_pins = {pin['id']: pin for pin in broken['pins']}
    assert broken_pins['old-west-b']['outcome'] == 'rerouted'
    assert broken_pins['old-west-b']['current_port'] == 'w02'
    assert broken_pins['old-east-a']['outcome'] == 'rerouted'
    assert broken_pins['old-east-a']['current_port'] == 'e01'
    assert '同步' in broken_pins['old-west-b']['reason']
    assert broken['ready_at'] == 12 and broken['ready_basis'] == 'reroute'
    assert by_tick[12]['base']['members'] == by_tick[12]['candidate']['members'] == 2

    recovered = by_tick[16]['drain']['windows'][0]
    assert any(event['kind'] == 'recover' and event['tick'] == 16 for event in recovered['events'])
    changed_at_sixteen = {change['id']: change for change in by_tick[16]['flows']}
    # 录制基线在恢复后按普通哈希把旧流认回 w03/e03；排空候选必须拒绝认回旧占用。
    assert (changed_at_sixteen['old-west-b']['old']['port'],
            changed_at_sixteen['old-west-b']['new']['port']) == ('w03', 'w02')
    assert (changed_at_sixteen['old-east-a']['old']['port'],
            changed_at_sixteen['old-east-a']['new']['port']) == ('e03', 'e01')
    recovered_pins = {pin['id']: pin for pin in recovered['pins']}
    assert recovered_pins['old-west-b']['current_port'] == 'w02'
    assert recovered_pins['old-east-a']['current_port'] == 'e01'
    assert all(change['new']['drain']['role'] in ('rerouted', 'free')
               for change in by_tick[16]['flows'] if change['new']['drain'])

    closed = by_tick[24]['drain']['windows'][0]
    assert closed['active'] is False and closed['state'] == 'closed'

    receipt = probe.request('/api/seal', request)
    assert probe.request('/api/seal', request) == receipt
    with loopback() as base:
        other = object.__new__(Probe)
        other.base = base
        verified = other.request('/api/verify', receipt)
        assert verified['id'] == receipt['id']
        assert other.request('/api/captures/' + verified['capture_id'])['title'] == demo['title']

    # 无中断的干净排空：w01/e01 在 l4 下只钉住 old-east-a（0→20），
    # 原流自然结束的第 20 秒即成员可下线时刻，依据为原流结束而非故障改道。
    clean_plan = {
        'min_links': 2, 'hash': {'west': 'l4', 'east': 'l4'},
        'disabled': [{'side': 'west', 'port': 'w01', 'start': 4, 'end': 26, 'mode': 'drain'}],
    }
    clean_rows = probe.request('/api/compare', {'id': key, 'plan': clean_plan})
    clean_ledger = [row['drain']['windows'][0] for row in clean_rows
                    if row['drain'] and row['drain']['windows']][-1]
    assert clean_ledger['ready_at'] == 20 and clean_ledger['ready_basis'] == 'flow_end'
    clean_pin = clean_ledger['pins'][0]
    assert clean_pin['id'] == 'old-east-a' and clean_pin['egress'] == 'e01'
    assert clean_pin['outcome'] == 'ended' and clean_pin['release_tick'] == 20


def export(probe):
    rows = list(csv.DictReader(StringIO(probe.view('export'))))
    assert rows and {'west', 'east'} <= {r['side'] for r in rows}
    assert any(row['tick'] == '13' and row['port'] == 'w04' for row in rows)
    probe.request('/api/export?id=absent', status=404)


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters, trial, drain, seal, handoff, export)}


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
