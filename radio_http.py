import argparse
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class BusinessError(Exception):
    def __init__(self, reason, status=422):
        super().__init__(reason)
        self.reason = reason
        self.status = status


class TransportUnavailable(Exception):
    pass


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise BusinessError('invalid_fields', 400)
    return value


def text(value, reason, *, blank=False, limit=128):
    if not isinstance(value, str) or len(value) > limit or (not blank and not value.strip()):
        raise BusinessError(reason)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise BusinessError(reason) from error
    return value


def integer(value, reason, minimum=1):
    if type(value) is not int or not minimum <= value <= 2147483647:
        raise BusinessError(reason)
    return value


@contextmanager
def transaction(path, *, write=False):
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db


def target_path(path, **query):
    return f'{path}?{urlencode(query)}' if query else path


def request_json(base, method, path, body=None):
    data = None if body is None else pack(body).encode('utf-8')
    headers = {'Content-Type': 'application/json'} if data is not None else {}
    request = Request(base + path, data=data, headers=headers, method=method)
    opener = build_opener(ProxyHandler({}))
    try:
        try:
            response = opener.open(request, timeout=3)
        except HTTPError as error:
            response = error
        with response:
            value = json.loads(response.read())
            if not isinstance(value, dict):
                raise ValueError('expected JSON object')
            return response.code, value
    except (OSError, URLError, ValueError) as error:
        raise TransportUnavailable() from error


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.handle_json()

    def do_POST(self):
        self.handle_json()

    def read_body(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1048576:
                raise ValueError('body length')
            return json.loads(self.rfile.read(size))
        except (ValueError, RecursionError) as error:
            raise BusinessError('invalid_json', 400) from error

    def handle_json(self):
        try:
            url = urlsplit(self.path)
            values = parse_qs(url.query, keep_blank_values=True)
            if any(len(items) != 1 for items in values.values()):
                raise BusinessError('repeated_query_parameter', 400)
            query = {key: items[0] for key, items in values.items()}
            body = self.read_body() if self.command == 'POST' else None
            result = self.route(self.command, url.path, query, body)
        except BusinessError as error:
            result = error.status, {
                'status': 'unknown' if error.status == 404 else 'rejected',
                'reason': error.reason,
                'receipt': None,
            }
        except TransportUnavailable:
            result = 503, {'status': 'unavailable', 'reason': 'peer_unavailable', 'receipt': None}
        if result is None:
            return
        code, payload = result if isinstance(result, tuple) else (200, result)
        data = pack(payload).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


def endpoint(handler, db, port, peer):
    server = ThreadingHTTPServer(('127.0.0.1', port), handler)
    server.db = db
    server.peer = peer
    return server


def server_url(server):
    return f'http://127.0.0.1:{server.server_port}'


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
    thread.start()
    try:
        yield server_url(server)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def serve_main(initialize, serve, default_port, peer_port):
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=default_port)
    parser.add_argument('--peer', default=f'http://127.0.0.1:{peer_port}')
    parser.add_argument('--init-only', action='store_true')
    args = parser.parse_args()
    if args.init_only:
        initialize(args.db)
        return
    peer = urlsplit(args.peer)
    if peer.scheme != 'http' or peer.hostname not in ('127.0.0.1', 'localhost') or not peer.port or peer.path not in ('', '/') or peer.query or peer.fragment or peer.username is not None:
        parser.error('--peer must be a loopback HTTP origin with a port')
    with serve(args.db, args.port, args.peer.rstrip('/')) as server:
        print(server_url(server), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
