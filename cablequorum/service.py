from . import attribution, capture, policy, receipts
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

    def verify(self, raw):
        receipt = receipts.verify(raw)
        record = receipt['capture']
        self.store.put(('capture', receipt['capture_id'], record['title'], record),
                       ('receipt', receipt['id'], record['title'], receipt))
        return {'id': receipt['id'], 'capture_id': receipt['capture_id']}

    def attribution(self, raw):
        """离线哈希核验与两探针交接规划；可引用已存录制、携带任务包或直接提交录制。"""
        request = obj(raw, '核验请求')
        if isinstance(request.get('id'), str) and request['id']:
            record = self.store.fetch('capture', request['id'])
        elif isinstance(request.get('capture'), dict):
            record = capture.normalize(request['capture'])
            key = identifier(record)
            self.store.put(('capture', key, record['title'], record))
        elif isinstance(request.get('ports'), list) and isinstance(request.get('flows'), list):
            # 直接提交一份同结构录制：没有附带记录与菜单时返回全候选基线。
            record = capture.normalize(request)
            key = identifier(record)
            self.store.put(('capture', key, record['title'], record))
        else:
            raise InputError('请选择已保存录制，或在请求中携带完整录制/任务包')
        return attribution.analyze(record, request.get('evidence'), request.get('menu'),
                                   request.get('campaign'))
