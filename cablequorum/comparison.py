from .clock import boundaries
from .replay import frames
from .timeline import summarize


def compare(capture, original, candidate):
    ticks = boundaries(capture, original, candidate)
    result = []
    for left, right in zip(frames(capture, original, ticks), frames(capture, candidate, ticks)):
        changes = []
        for old, new in zip(left['flows'], right['flows']):
            if (old['port'], old['peer'], old['status']) != (new['port'], new['peer'], new['status']):
                changes.append(dict(id=old['id'], side=old['side'], rate=old['rate'], old=old, new=new))
        result.append(dict(tick=left['tick'], base=summarize(left), candidate=summarize(right),
                           flows=changes, drain=right.get('drain')))
    return result
