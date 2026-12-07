from .aggregation import elect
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
    event_ticks = sorted(requested | set(observations))
    latest = {}
    for tick in event_ticks:
        latest.update(observations.get(tick, {}))
        if tick not in requested:
            continue
        candidates, evidence = resolve(capture['ports'], latest, capture['systems'], disabled(policy, tick))
        aggregate = elect(candidates, policy['min_links'])
        assignments, loads = distribute(capture['flows'], tick, aggregate, policy['hash'])
        counts = samples.get(tick, {})
        yield {
            'tick': tick, 'aggregate': aggregate, 'pairs': evidence, 'flows': assignments, 'loads': loads,
            'counters': [{**port, **measurement(counts.get(port_key(port)))} for port in capture['ports']],
        }
