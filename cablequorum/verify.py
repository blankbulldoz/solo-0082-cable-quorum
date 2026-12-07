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


def approval(probe):
    case = probe.request('/examples/approval-case.json')
    assert case['kind'] == 'cable-quorum-approval-case'
    demo = probe.request('/api/approval/demo')
    assert demo['application']['title'] == case['application']['title']
    result = probe.request('/api/approval/evaluate', case)
    summary = result['summary']
    assert summary['combinations'] == 8
    assert (summary['direct_approve'], summary['label_required'], summary['denied']) == (2, 5, 1)
    batch = {row['combo_key']: row for row in result['batch']}
    assert set(batch) == {'∅', 'A', 'B', 'C', 'A+B', 'A+C', 'B+C', 'A+B+C'}
    assert batch['∅']['disposition'] == 'direct_approve'
    assert batch['C']['disposition'] == 'direct_approve'
    assert {p['record_id'] for p in batch['C']['permits']} == {'WR-JIA', 'WR-YI'}
    assert batch['A']['disposition'] == 'label_required' and batch['A']['required_label'] == '07-B'
    assert batch['B']['required_label'] == '07-B'
    star = batch['A+B']
    assert star['disposition'] == 'label_required' and star['required_label'] == '07-A'
    assert {p['record_id']: p['decision'] for p in star['permits']} == {'WR-JIA': 'permit', 'WR-YI': 'deny'}
    assert batch['A+C']['required_label'] == '07-B' and batch['B+C']['required_label'] == '07-B'
    assert batch['A+B+C']['disposition'] == 'denied'

    records = {r['record_id']: r for r in result['record_results']}
    assert records['WR-JIA']['minimal_failures'] == ['A', 'B']
    assert records['WR-YI']['minimal_failures'] == ['A+B']
    jia_a = next(v for v in records['WR-JIA']['verdicts'] if v['combo_key'] == 'A')
    assert jia_a['minimal_failure'] is True
    assert jia_a['subset_check']['verified_subsets'] == ['∅']
    failure = jia_a['failure']
    assert failure['first_tick'] == 8 and failure['criteria'] == ['egress_overload']
    assert failure['selected_group']['id'] == '17:27:2000'
    assert failure['selected_group']['status'] == 'up'
    assert failure['selected_group']['member_count'] == 2
    egress = failure['egress'][0]
    assert (egress['side'], egress['port'], egress['peer']) == ('west', 'w2', 'e2')
    assert (egress['rate'], egress['capacity'], egress['excess']) == (2100, 2000, 100)
    assert {'guard-core', 'guard-pulse', 'guard-peak'} <= set(egress['protected_flows'])
    assert [d['id'] for d in egress['covering_domains']] == ['B']
    assert {d['id']: d['label'] for d in failure['field_domains']} == {'A': 'PDU-A-01', 'B': 'PDU-B-02'}

    yi_ab = next(v for v in records['WR-YI']['verdicts'] if v['combo_key'] == 'A+B')
    assert yi_ab['survives'] is False and yi_ab['minimal_failure'] is True
    assert yi_ab['subset_check']['all_verified_and_survive'] is True
    assert yi_ab['subset_check']['verified_subsets'] == ['∅', 'A', 'B']
    assert yi_ab['failure']['first_tick'] == 8
    assert yi_ab['failure']['egress'][0]['port'] == 'w3'

    recovery = next(p for p in records['WR-JIA']['recovery_paths']
                    if p['from_combo'] == 'A' and p['add_domain'] == 'B' and p['to_combo'] == 'A+B')
    assert recovery['mechanism'] == 'group_switch' and recovery['tick'] == 8
    assert recovery['before']['group'] == '17:27:2000'
    assert recovery['before']['overloaded_egress'] == ['west:w2']
    assert recovery['after']['group'] == '18:28:1000'
    assert recovery['after']['status'] == 'up'
    assert recovery['after']['member_count'] == 3 and recovery['after']['capacity'] == 3000
    assert recovery['after']['overloaded_egress'] == [] and recovery['after']['blocked_protected'] == []
    # 恢复见证只引用本批实际核过的组合
    assert all(p['to_combo'] in batch for r in result['record_results'] for p in r['recovery_paths'])

    tagged_a = probe.request('/api/approval/evaluate', {**case, 'observed_tag': '07-A'})
    assert tagged_a['tag_check']['status'] == 'matched' and tagged_a['tag_check']['matched_record'] == 'WR-JIA'
    tagged = {row['combo_key']: row['disposition'] for row in tagged_a['batch']}
    assert tagged['A+B'] == 'approved' and tagged['A'] == 'rejected' and tagged['C'] == 'approved'
    tagged_b = probe.request('/api/approval/evaluate', {**case, 'observed_tag': '07-B'})
    tagged_b_rows = {row['combo_key']: row['disposition'] for row in tagged_b['batch']}
    assert tagged_b_rows['A+B'] == 'rejected' and tagged_b_rows['A'] == 'approved'
    probe.request('/api/approval/evaluate', {**case, 'observed_tag': '07-X'}, 400)

    stored = probe.request('/api/captures', case['capture'])
    by_id = probe.request('/api/approval/evaluate',
                          {'id': stored['id'], 'application': case['application']})
    assert {row['combo_key']: row['disposition'] for row in by_id['batch']} == \
           {row['combo_key']: row['disposition'] for row in result['batch']}
    by_capture_id = probe.request('/api/approval/evaluate',
                                  {'capture_id': stored['id'], 'application': case['application']})
    assert by_capture_id['summary']['combinations'] == 8
    alias = probe.request('/api/approvals/evaluate', case)
    assert alias['summary']['direct_approve'] == 2 and alias['summary']['label_required'] == 5
    bad_port = deepcopy(case)
    bad_port['application']['domains'][0]['ports'][0]['port'] = 'ghost'
    probe.request('/api/approval/evaluate', bad_port, 400)
    dup = deepcopy(case)
    dup['application']['combinations'].append(deepcopy(dup['application']['combinations'][1]))
    probe.request('/api/approval/evaluate', dup, 400)
    probe.request('/api/approval/evaluate', {'id': 'missing-capture', 'application': case['application']}, 404)

    sealed = probe.request('/api/approval/seal', case)
    assert sealed['summary']['label_required'] == 5
    listed = probe.request('/api/approvals')
    assert any(row['id'] == sealed['id'] for row in listed)
    receipt = probe.request('/api/approvals/' + sealed['id'])
    assert receipt['model'] == 'cq-approval-1' and receipt['result']['batch'][4]['combo_key'] == 'A+B'
    probe.request('/api/approvals/absent', status=404)

    page = probe.request('/')
    assert '检修审批' in page and 'data-pane="approval"' in page
    assert '/web/approval.css' in page and '/web/app.js' in page
    panel = probe.request('/web/approval-panel.js')
    assert 'approval' in panel and 'label_required' in panel
    css = probe.request('/web/approval.css')
    assert 'combo-card' in css


CHECKS = {fn.__name__: fn for fn in (intake, reopen, pairing, election, timeline, load, counters, trial, seal, handoff, export, approval)}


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
