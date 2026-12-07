from urllib.parse import parse_qs, urlsplit

from .values import InputError


class RouteError(LookupError):
    pass


def get(workbench, target):
    url = urlsplit(target)
    parts = url.path.split('/')[2:]
    if parts in (['captures'], ['receipts'], ['approvals']):
        return workbench.store.list(parts[0][:-1])
    if len(parts) == 2 and parts[0] in ('captures', 'receipts', 'approvals'):
        return workbench.store.fetch(parts[0][:-1], parts[1])
    if parts == ['approval', 'demo']:
        return workbench.approval_demo()
    if len(parts) == 1 and parts[0] in ('timeline', 'pairs', 'frame', 'loads', 'counters', 'export'):
        query = parse_qs(url.query, keep_blank_values=True)
        key = query.get('id', [''])[0]
        if not key:
            raise InputError('请输入录制标识')
        return workbench.view(parts[0], key, query)
    raise RouteError(url.path)


def post(workbench, target, document):
    path = urlsplit(target).path
    handlers = {
        '/api/captures': workbench.import_capture,
        '/api/compare': workbench.trial,
        '/api/seal': lambda raw: workbench.trial(raw, save=True),
        '/api/verify': workbench.verify,
        '/api/approval': workbench.approval,
        '/api/approval/evaluate': workbench.approval,
        '/api/approval/seal': workbench.approval_seal,
        '/api/approvals/evaluate': workbench.approval,
        '/api/approvals/seal': workbench.approval_seal,
    }
    if path not in handlers:
        raise RouteError(path)
    return handlers[path](document)
