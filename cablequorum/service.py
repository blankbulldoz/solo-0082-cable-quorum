import json
from pathlib import Path

from . import approval, capture, policy, receipts
from .canonical import identifier
from .comparison import compare
from .load_export import render
from .replay import frames
from .timeline import summarize
from .values import InputError, number, obj

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / 'examples'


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

    # -- 检修审批（供电域 × 接线记录 × 断电组合） ---------------------------

    def approval_demo(self):
        path = EXAMPLES_DIR / 'approval-case.json'
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as exc:
            raise InputError('审批演示件缺失或无法解析') from exc

    def _approval_document(self, raw):
        document = obj(raw, '检修审批请求')
        if document.get('capture') is not None:
            record = capture.normalize(document['capture'])
        elif isinstance(document.get('id'), str):
            record = self.store.fetch('capture', document['id'])
        elif isinstance(document.get('capture_id'), str):
            record = self.store.fetch('capture', document['capture_id'])
        else:
            raise InputError('审批请求需要内联 capture、已保存录制的 id 或 capture_id')
        application_raw = document.get('application', document)
        application = approval.normalize_application(application_raw, record)
        result = approval.evaluate(record, application, document.get('observed_tag'))
        return document, record, application, result

    def approval(self, raw):
        return self._approval_document(raw)[3]

    def approval_seal(self, raw):
        document, record, application, result = self._approval_document(raw)
        body = {
            'format': 1, 'model': approval.APPROVAL_MODEL,
            'capture_id': identifier(record),
            'application': application,
            'result_id': identifier(result),
            'result': result,
        }
        receipt = {**body, 'id': identifier(body)}
        self.store.put(('approval', receipt['id'], application['title'], receipt))
        return {'id': receipt['id'], 'title': application['title'],
                'summary': result['summary'], 'batch': result['batch']}
