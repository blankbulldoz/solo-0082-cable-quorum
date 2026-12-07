from . import capture, commitment, policy, receipts
from .canonical import identifier
from .comparison import compare
from .load_export import render
from .replay import frames
from .timeline import summarize
from .values import InputError, number, obj


class Workbench:
    def __init__(self, store):
        self.store = store

    def import_capture(self, raw):
        normalized = capture.normalize(raw)
        key = identifier(normalized)
        self.store.put(('capture', key, normalized['title'], normalized))
        return {'id': key, 'title': normalized['title']}

    def view(self, action, key, query):
        record = self.store.fetch('capture', key)
        baseline = policy.normalize({}, record)
        if action == 'timeline':
            return [summarize(frame) for frame in frames(record, baseline)]
        if action == 'export':
            return render(frames(record, baseline))
        try:
            tick = int(query.get('tick', ['0'])[0])
        except ValueError as exc:
            raise InputError('观测时刻应为整数') from exc
        number(tick, '观测时刻', high=record['horizon'])
        frame = next(frames(record, baseline, [tick]))
        if action == 'frame':
            return frame
        if action == 'loads':
            return {key: frame[key] for key in ('tick', 'flows', 'loads')}
        return frame[action]

    def trial(self, raw, save=False):
        request = obj(raw, '试算请求')
        key = request.get('id')
        if not isinstance(key, str):
            raise InputError('请输入录制标识')
        record = self.store.fetch('capture', key)
        candidate = policy.normalize(request.get('plan'), record)
        if not save:
            return compare(record, policy.normalize({}, record), candidate)
        receipt = receipts.seal(record, candidate)
        self.store.put(('receipt', receipt['id'], record['title'], receipt))
        return receipt

    def commitment(self, raw):
        request = obj(raw, '关键流选组请求')
        key = request.get('id')
        if not isinstance(key, str):
            raise InputError('请输入录制标识')
        record = self.store.fetch('capture', key)
        result = commitment.analyze(record, raw)
        result['capture_id'] = key
        return result

    def commitment_csv(self, raw):
        return commitment.render_csv(self.commitment(raw))

    def verify(self, raw):
        receipt = receipts.verify(raw)
        record = receipt['capture']
        self.store.put(('capture', receipt['capture_id'], record['title'], record),
                       ('receipt', receipt['id'], record['title'], receipt))
        return {'id': receipt['id'], 'capture_id': receipt['capture_id']}
