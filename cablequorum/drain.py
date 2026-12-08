"""排空（pinned drain）重放状态机。

硬限用（mode=isolate）在区间内直接把端口判为隔离、成员移出获选组；排空（mode=drain）
则不改变成员的实际资格，而是维护一条一次性的「入口占用钉住」生命周期：

1. 区间起点 w0 的当刻，取 w0 之前已经活动（flow.start < w0）且在普通投影下落在该
   双端成员任一端口上的流，组成钉住队列；起点恰为 w0 的流属于新流，不钉住。
2. 钉住流在「成员仍实际合格且留在获选组」的每个刻继续强制落在该成员上。
3. 一旦失步/隔离/键冲突/换组/低于门槛，钉住立即断裂，原流按排空感知的普通哈希改道，
   或在没有候选时显示受阻；断裂是永久的——窗口内链路恢复也不把旧占用认回来。
4. 每条钉住流记录释放刻（自然结束或断裂改道）；窗口的 ready_at 取最后一条原占用的
   释放刻，即成员可安排下线的时刻。

所有状态都由同一组有序边界刻确定性重放得到，因此逐刻跳看、整段 compare 与封存后
接班复算使用同一份台账。
"""
from .distribution import distribute

SIDE_TEXT = {'west': '西端', 'east': '东端'}

REASON_TEXT = {
    'down': '载波中断',
    'waiting': '同步或收发资格未就绪',
    'unseen': '尚无端口观测',
    'isolated': '被检修硬限用隔离',
    'peer_unknown': '对端系统未确认',
    'peer_down': '对端载波中断或被限用',
    'peer_waiting': '对端同步或收发未就绪',
    'peer_mismatch': '双端未互指',
    'key_mismatch': '双端聚合键冲突',
    'speed_mismatch': '双端速率不同',
    'group': '成员仍合格，但所在组未获选或低于最少成员数',
}

OUTCOME_TEXT = {
    'keeping': '钉住保留中',
    'ended': '原流自然结束',
    'rerouted': '资格中断立即改道',
    'window_end': '排空窗口结束，恢复普通哈希',
}

READY_BASIS_TEXT = {
    'flow_end': '最后一条原流自然结束',
    'reroute': '最后一条原占用因资格中断改道释放',
    'window_end': '排空窗口结束',
    'empty': '进入排空时无旧流占用',
}


class DrainTracker:
    def __init__(self, capture, policy):
        self.flows = {flow['id']: flow for flow in capture['flows']}
        self.hash_modes = policy['hash']
        self.tick = 0
        self._current_assignments = {}
        self.states = []
        for window in policy['disabled']:
            if window.get('mode') != 'drain':
                continue
            wid = f"drain:{window['side']}:{window['port']}:{window['start']}-{window['end']}"
            self.states.append({
                'window': window,
                'wid': wid,
                'activated': False,
                'closed': False,
                'member': None,
                'pins': {},
                'new_flows': [],
                'events': [],
                'break_tick': None,
                'prev_continuous': None,
                'excluded': {'west': set(), 'east': set()},
                'valid_pins': {},
                'rerouted': {},
                'ready_at': None,
                'ready_basis': None,
            })

    def observe(self, assignments):
        """记录最近一帧的实际分流，供台账展示新流/旧流当刻出口。"""
        self._current_assignments = {item['id']: item for item in assignments}

    def update(self, tick, aggregate, evidence):
        self.tick = tick
        evidence_by_key = {(entry['side'], entry['port']): entry for entry in evidence}
        selected = aggregate['selected']['members'] if aggregate['status'] == 'up' else []
        for state in self.states:
            self._update_window(state, tick, aggregate, selected, evidence_by_key)

    def _update_window(self, st, tick, aggregate, selected, evidence_by_key):
        w = st['window']
        w0, w1 = w['start'], w['end']
        side = w['side']
        selected_match = next((m for m in selected if m[side] == w['port']), None)

        if tick == w0 and not st['activated']:
            st['activated'] = True
            st['new_flows'] = [fid for fid, flow in self.flows.items() if w0 <= flow['start'] < w1]
            st['events'].append({
                'tick': w0, 'kind': 'start',
                'text': f"第 {w0} 秒进入排空：{SIDE_TEXT[side]} {w['port']} 所属双端成员进入排空窗口 [{w0}, {w1})，"
                        f"成员不被判隔离，旧占用按钉住规则延续。",
            })
            if selected_match is not None:
                st['member'] = {
                    'west': selected_match['west'], 'east': selected_match['east'],
                    'speed': selected_match['speed'], 'group': aggregate['selected']['id'],
                }
                entry, _loads = distribute(list(self.flows.values()), tick, aggregate, self.hash_modes)
                cohort = [
                    item for item in entry
                    if item['status'] == 'forwarded'
                    and item['port'] in (selected_match['west'], selected_match['east'])
                    and self.flows[item['id']]['start'] < w0
                ]
                for item in cohort:
                    st['pins'][item['id']] = {
                        'id': item['id'], 'side': item['side'], 'rate': item['rate'],
                        'egress': item['port'], 'peer': item['peer'], 'since': w0,
                        'outcome': 'keeping', 'release_tick': None, 'reason': None,
                    }
                ids = '、'.join(pin['id'] for pin in cohort) or '（无）'
                st['events'].append({
                    'tick': w0, 'kind': 'pin',
                    'text': f"入口钉住 {len(cohort)} 条已在该成员上的旧流：{ids}；"
                            f"起点等于 {w0} 或更晚开始的流一律按新流处理，不钉住、不分配给该成员。",
                })
                st['prev_continuous'] = True
            else:
                status = evidence_by_key.get((side, w['port']), {}).get('status', 'unseen')
                st['events'].append({
                    'tick': w0, 'kind': 'no-member',
                    'text': f"进入排空时目标端口不在获选组中（{REASON_TEXT.get(status, status)}），"
                            f"没有可钉住的旧流；窗口内该成员仍不承接任何新流。",
                })
                st['prev_continuous'] = False

        if tick >= w1:
            if not st['closed']:
                st['closed'] = True
                for pin in st['pins'].values():
                    if pin['outcome'] == 'keeping':
                        pin['outcome'] = 'window_end'
                        pin['release_tick'] = w1
                        pin['reason'] = '排空窗口结束'
                st['events'].append({
                    'tick': w1, 'kind': 'close',
                    'text': f"第 {w1} 秒排空窗口结束，区间外恢复基线候选与普通哈希。",
                })
            st['excluded'] = {'west': set(), 'east': set()}
            st['valid_pins'] = {}
            st['rerouted'] = {}
            self._recompute_ready(st)
            return

        # 窗口进行中：当前刻的排除集合跟随该成员在获选组中的实际身份。
        if selected_match is not None:
            st['excluded'] = {'west': {selected_match['west']}, 'east': {selected_match['east']}}
        else:
            st['excluded'] = {'west': set(), 'east': set()}
        continuous = selected_match is not None
        break_text = None
        if not continuous:
            status = evidence_by_key.get((side, w['port']), {}).get('status', 'unseen')
            if status == 'ready':
                reason_text = REASON_TEXT['group']
            else:
                reason_text = REASON_TEXT.get(status, status)
            break_text = reason_text

        breaking = []
        for pin in st['pins'].values():
            if pin['outcome'] != 'keeping':
                continue
            flow = self.flows.get(pin['id'])
            if flow is not None and tick >= flow['end']:
                pin['outcome'] = 'ended'
                pin['release_tick'] = flow['end']
                st['events'].append({
                    'tick': flow['end'], 'kind': 'end',
                    'text': f"原流 {pin['id']} 于第 {flow['end']} 秒活动区间结束，"
                            f"自然离开排空出口 {pin['egress']}（真正退出时点）。",
                })
                continue
            if not continuous:
                pin['outcome'] = 'rerouted'
                pin['release_tick'] = tick
                pin['reason'] = break_text
                breaking.append(pin)

        if breaking:
            st['break_tick'] = tick
            ids = '、'.join(pin['id'] for pin in breaking)
            st['events'].append({
                'tick': tick, 'kind': 'break',
                'text': f"第 {tick} 秒排空成员不再满足「实际合格且留在获选组」（{break_text}）；"
                        f"钉住旧流 {ids} 必须立即改道到其余获选成员（或显示受阻），钉住永久释放。",
            })

        if st['prev_continuous'] is False and continuous and st['break_tick'] is not None:
            st['events'].append({
                'tick': tick, 'kind': 'recover',
                'text': f"第 {tick} 秒链路恢复、成员重新合格并回到获选组；但旧占用是一次性钉住，"
                        f"已改道的流不回迁，系统不把恢复后的成员认回旧占用。",
            })
        st['prev_continuous'] = continuous

        st['valid_pins'] = {}
        st['rerouted'] = {}
        for pin in st['pins'].values():
            if pin['outcome'] == 'keeping':
                st['valid_pins'][pin['id']] = {
                    'port': pin['egress'], 'peer': pin['peer'], 'window': st['wid'],
                }
            elif pin['outcome'] == 'rerouted':
                st['rerouted'][pin['id']] = {'window': st['wid'], 'reason': pin['reason']}
        self._recompute_ready(st)

    @staticmethod
    def _recompute_ready(st):
        if not st['pins']:
            st['ready_at'] = st['window']['start'] if st['activated'] else None
            st['ready_basis'] = 'empty' if st['activated'] else None
            return
        unresolved = [pin for pin in st['pins'].values() if pin['outcome'] == 'keeping']
        if unresolved:
            st['ready_at'] = None
            st['ready_basis'] = None
            return
        releases = [(pin['release_tick'], pin['outcome']) for pin in st['pins'].values()]
        last_tick = max(tick for tick, _ in releases)
        last_outcomes = {outcome for tick, outcome in releases if tick == last_tick}
        st['ready_at'] = last_tick
        if 'rerouted' in last_outcomes:
            st['ready_basis'] = 'reroute'
        elif 'window_end' in last_outcomes:
            st['ready_basis'] = 'window_end'
        else:
            st['ready_basis'] = 'flow_end'

    def context(self):
        """交给 distribute 的当刻上下文（集合已排序，保证摘要稳定）。"""
        excluded = {'west': set(), 'east': set()}
        pins = {}
        rerouted = {}
        for st in self.states:
            w = st['window']
            if w['start'] <= self.tick < w['end']:
                for direction in ('west', 'east'):
                    excluded[direction] |= st['excluded'][direction]
                pins.update(st['valid_pins'])
                rerouted.update(st['rerouted'])
        return {
            'excluded': {direction: sorted(ports) for direction, ports in excluded.items()},
            'pins': pins,
            'rerouted': rerouted,
        }

    def snapshot(self, tick):
        return {'tick': tick, 'windows': [self._window_snapshot(st, tick) for st in self.states]}

    def _card_state(self, st, tick):
        w = st['window']
        if tick < w['start']:
            return 'before'
        if tick >= w['end']:
            return 'closed'
        if st['ready_at'] is not None and tick >= st['ready_at']:
            return 'ready'
        if st['break_tick'] is not None and tick >= st['break_tick']:
            return 'interrupted'
        return 'draining'

    def _window_snapshot(self, st, tick):
        w = st['window']
        pins = []
        for pin in st['pins'].values():
            current = self._current_assignments.get(pin['id'])
            pins.append({
                'id': pin['id'], 'side': pin['side'], 'rate': pin['rate'],
                'egress': pin['egress'], 'peer': pin['peer'], 'since': pin['since'],
                'outcome': pin['outcome'], 'outcome_text': OUTCOME_TEXT.get(pin['outcome'], pin['outcome']),
                'release_tick': pin['release_tick'], 'reason': pin['reason'],
                'current_port': current['port'] if current is not None else (
                    pin['egress'] if pin['outcome'] == 'keeping' else None),
                'current_status': current['status'] if current is not None else None,
            })
        new_flows = []
        for fid in st['new_flows']:
            flow = self.flows[fid]
            current = self._current_assignments.get(fid)
            new_flows.append({
                'id': fid, 'side': flow['side'], 'rate': flow['rate'],
                'start': flow['start'], 'end': flow['end'],
                'port': current['port'] if current is not None else None,
                'status': current['status'] if current is not None else None,
                'drain': current.get('drain') if current is not None else None,
            })
        return {
            'id': st['wid'], 'mode': 'drain',
            'side': w['side'], 'port': w['port'],
            'side_text': SIDE_TEXT[w['side']],
            'start': w['start'], 'end': w['end'],
            'active': w['start'] <= tick < w['end'],
            'state': self._card_state(st, tick),
            'member': st['member'],
            'ready_at': st['ready_at'],
            'ready_basis': st['ready_basis'],
            'ready_basis_text': READY_BASIS_TEXT.get(st['ready_basis']) if st['ready_basis'] else None,
            'break_tick': st['break_tick'],
            'pins': pins, 'new_flows': new_flows,
            'events': list(st['events']),
        }
