from .clock import boundaries
from .replay import frames, recoveries
from .timeline import summarize


def compare(capture, original, candidate):
    ticks = set(boundaries(capture, original, candidate))
    for policy in (original, candidate):
        ticks.update(recoveries(capture, policy))
    ordered = sorted(ticks)
    result = []
    for left, right in zip(frames(capture, original, ordered), frames(capture, candidate, ordered)):
        changes = []
        for old, new in zip(left['flows'], right['flows']):
            if (old['port'], old['peer'], old['status']) != (new['port'], new['peer'], new['status']):
                changes.append(dict(id=old['id'], side=old['side'], rate=old['rate'], old=old, new=new))
        result.append(dict(tick=left['tick'], base=summarize(left), candidate=summarize(right), flows=changes))
    return result
