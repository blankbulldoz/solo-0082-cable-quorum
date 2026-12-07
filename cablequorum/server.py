import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
from urllib.parse import urlsplit

from .canonical import encode
from .routes import RouteError, get, post
from .service import Workbench
from .storage import MissingRecord, Store
from .values import InputError

ROOT = Path(__file__).resolve().parents[1]
BODY_LIMIT = 1_500_000


def reject_constant(value):
    raise InputError(f'JSON 数值 {value} 无效')


class Handler(BaseHTTPRequestHandler):
    def send_body(self, status, media_type, body):
        self.send_response(status)
        self.send_header('Content-Type', media_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send_body(status, 'application/json; charset=utf-8', encode(data).encode('utf-8'))

    def respond(self, operation):
        try:
            result = operation()
            if isinstance(result, str):
                self.send_body(200, 'text/csv; charset=utf-8', result.encode('utf-8'))
            else:
                self.send_json(200, result)
        except (InputError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            self.send_json(400, {'error': str(exc) if isinstance(exc, InputError) else 'JSON 内容无效'})
        except (RouteError, MissingRecord):
            self.send_json(404, {'error': '找不到指定记录或页面'})

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith('/api/'):
            self.respond(lambda: get(self.server.workbench, self.path))
            return
        file = ROOT / 'web' / 'index.html' if path == '/' else ROOT.joinpath(path.lstrip('/'))
        file = file.resolve()
        if (file.parent not in (ROOT / 'web', ROOT / 'examples') or not file.is_file()
                or not path.startswith(('/web/', '/examples/')) and path != '/'):
            self.send_json(404, {'error': '找不到指定页面'})
            return
        kind = mimetypes.guess_type(file)[0] or 'application/octet-stream'
        charset = '; charset=utf-8' if kind.startswith('text/') or kind.endswith(('/json', '/javascript')) else ''
        self.send_body(200, kind + charset, file.read_bytes())

    def do_POST(self):
        def run():
            if self.headers.get_content_type() != 'application/json':
                raise InputError('请求应使用 application/json')
            try:
                size = int(self.headers.get('Content-Length', '0'))
            except ValueError as exc:
                raise InputError('内容长度无效') from exc
            if not 1 <= size <= BODY_LIMIT:
                raise InputError('JSON 内容为空或超过体积上限')
            raw = json.loads(self.rfile.read(size).decode('utf-8'), parse_constant=reject_constant)
            return post(self.server.workbench, self.path, raw)
        self.respond(run)

    def log_message(self, template, *args):
        if self.server.log_requests:
            super().log_message(template, *args)


def create_server(port, directory, log_requests=True):
    workbench = Workbench(Store(directory))
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.log_requests = log_requests
    server.workbench = workbench
    return server


def main():
    parser = argparse.ArgumentParser(description='合缆链路聚合检修工作台')
    parser.add_argument('--port', type=int, default=8732)
    parser.add_argument('--data', default='.cable-quorum-data')
    args = parser.parse_args()
    with create_server(args.port, args.data) as server:
        print(f'合缆工作台 http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
