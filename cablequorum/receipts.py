from . import capture, policy
from .canonical import identifier
from .comparison import compare
from .values import InputError, number, obj

MODEL = 'cq-1'


def seal(record, candidate):
    result = compare(record, policy.normalize({}, record), candidate)
    body = {'format': 1, 'model': MODEL, 'capture': record, 'capture_id': identifier(record),
            'plan': candidate, 'result_id': identifier(result)}
    return {**body, 'id': identifier(body)}


def verify(raw):
    raw = obj(raw, '交接件')
    number(raw.get('format'), '交接版本', low=1, high=1)
    if raw.get('model') != MODEL:
        raise InputError('交接件模型版本不兼容')
    record = capture.normalize(raw.get('capture'))
    candidate = policy.normalize(raw.get('plan'), record)
    expected = seal(record, candidate)
    if raw != expected:
        raise InputError('交接件的录制、策略或复算摘要不一致')
    return expected
