from .aggregation import elect, settle
from .clock import boundaries, observation_index
from .counters import measurement, sample_index
from .distribution import distribute
from .pairing import resolve
from .policy import disabled
from .ports import port_key


def frames(capture, policy, ticks=None):
    samples = sample_index(capture['counters'])
    observations = observation_index(capture['observations'])
    requested = set(boundaries(capture, policy) if ticks is None else ticks)
    wait = policy['recover_wait']
    horizon = capture['horizon']
    events = sorted(requested | set(observations))
    latest = {}
    carrier = None
    pending = None
    pos = 0
    while True:
        expiry = pending[1] + wait if pending is not None and pending[1] + wait <= horizon else None
        if pos < len(events) and (expiry is None or events[pos] < expiry):
            tick, pos, extra = events[pos], pos + 1, False
        elif expiry is not None:
            # 等待到期即使无新观测也在时间轴生效；同刻观测与限用先应用再求值
            tick, extra = expiry, True
            if pos < len(events) and events[pos] == tick:
                pos += 1
        else:
            return
        latest.update(observations.get(tick, {}))
        candidates, evidence = resolve(capture['ports'], latest, capture['systems'], disabled(policy, tick))
        aggregate, carrier, pending = settle(elect(candidates, policy['min_links']), carrier, pending, tick, wait)
        if tick in requested or extra:
            assignments, loads = distribute(capture['flows'], tick, aggregate, policy['hash'])
            counts = samples.get(tick, {})
            yield {
                'tick': tick, 'aggregate': aggregate, 'pairs': evidence, 'flows': assignments, 'loads': loads,
                'counters': [{**port, **measurement(counts.get(port_key(port)))} for port in capture['ports']],
            }


def recoveries(capture, policy):
    known = set(boundaries(capture, policy))
    return [frame['tick'] for frame in frames(capture, policy) if frame['tick'] not in known]
