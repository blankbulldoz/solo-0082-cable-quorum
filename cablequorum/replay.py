from .aggregation import elect
from .clock import boundaries, observation_index
from .counters import measurement, sample_index
from .distribution import distribute
from .drain import DrainTracker
from .pairing import resolve
from .policy import disabled, drain_windows
from .ports import port_key


def frames(capture, policy, ticks=None):
    samples = sample_index(capture['counters'])
    observations = observation_index(capture['observations'])
    requested = set(boundaries(capture, policy) if ticks is None else ticks)
    # 状态推进覆盖请求刻与完整边界（含候选自己的区间边界）；但产出序列严格等于请求刻，
    # 这样 compare 把同一份并集刻表传给基线与候选时，两侧帧逐刻对齐、不会错位。
    progress = sorted(requested | set(boundaries(capture, policy)) | set(observations))
    drain = DrainTracker(capture, policy) if drain_windows(policy) else None
    latest = {}
    for tick in progress:
        latest.update(observations.get(tick, {}))
        hard_disabled = disabled(policy, tick)
        candidates, evidence = resolve(capture['ports'], latest, capture['systems'], hard_disabled)
        aggregate = elect(candidates, policy['min_links'])
        if drain is not None:
            drain.update(tick, aggregate, evidence)
        if tick not in requested:
            continue
        drain_context = drain.context() if drain is not None else None
        assignments, loads = distribute(capture['flows'], tick, aggregate, policy['hash'], drain_context)
        if drain is not None:
            drain.observe(assignments)
        counts = samples.get(tick, {})
        yield {
            'tick': tick, 'aggregate': aggregate, 'pairs': evidence, 'flows': assignments, 'loads': loads,
            'drain': drain.snapshot(tick) if drain is not None else None,
            'counters': [{**port, **measurement(counts.get(port_key(port)))} for port in capture['ports']],
        }
