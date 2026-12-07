from collections import defaultdict

from .ports import port_key


def observation_index(observations):
    batches = defaultdict(dict)
    for event in observations:
        batches[event['tick']][port_key(event)] = event
    return batches


def boundaries(capture, *policies):
    ticks = {0, capture['horizon']}
    ticks.update(r['tick'] for r in capture['observations'])
    ticks.update(r['tick'] for r in capture['counters'])
    for entry in capture['flows']:
        ticks.update((entry['start'], entry['end']))
    for policy in policies:
        for entry in policy['disabled']:
            ticks.update((entry['start'], entry['end']))
    return sorted(ticks)
