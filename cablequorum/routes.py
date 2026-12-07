from urllib.parse import parse_qs, urlsplit

from .values import InputError

LIST_KINDS = {'captures': 'capture', 'receipts': 'receipt', 'reconciliations': 'reconcile'}
FETCH_KINDS = set(LIST_KINDS)
VIEW_ACTIONS = ('timeline', 'pairs', 'frame', 'loads', 'counters', 'export', 'reconcile')


class RouteError(LookupError):
    pass


def get(workbench, target):
    url = urlsplit(target)
    parts = url.path.split('/')[2:]
    if len(parts) == 1 and parts[0] in LIST_KINDS:
        return workbench.store.list(LIST_KINDS[parts[0]])
    if len(parts) == 2 and parts[0] in FETCH_KINDS:
        return workbench.store.fetch(LIST_KINDS[parts[0]], parts[1])
    if len(parts) == 1 and parts[0] in VIEW_ACTIONS:
        query = parse_qs(url.query, keep_blank_values=True)
        key = query.get('id', [''])[0]
        if not key:
            raise InputError('请输入录制标识')
        return workbench.view(parts[0], key, query)
    raise RouteError(url.path)


def post(workbench, target, document):
    path = urlsplit(target).path
    handlers = {'/api/captures': workbench.import_capture, '/api/compare': workbench.trial,
                '/api/seal': lambda raw: workbench.trial(raw, save=True), '/api/verify': workbench.verify,
                '/api/reconcile': workbench.reconcile, '/api/reconcile-sign': workbench.sign_reconcile}
    if path not in handlers:
        raise RouteError(path)
    return handlers[path](document)
