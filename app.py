"""Local chat server. Start with `python app.py`."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
from http import HTTPStatus
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from threading import Lock
from time import monotonic

from agent import Agent, Session
from knowledge import Knowledge
from model import Model
from store import Shop


ROOT = Path(__file__).resolve().parent
LOCAL_HOST = '127.0.0.1'
ASSETS = {'/': ('index.html', 'text/html'), '/app.css': ('app.css', 'text/css'),
          '/chat.js': ('chat.js', 'text/javascript')}


@dataclass
class BrowserSession:
    data: Session = field(default_factory=Session)
    lock: Lock = field(default_factory=Lock)
    seen: float = field(default_factory=monotonic)


class ChatServer(ThreadingHTTPServer):
    def __init__(self, address, agent, tracefile):
        super().__init__(address, Handler)
        self.agent = agent
        self.sessions = {}
        self.sessions_lock = Lock()
        self.tracefile = tracefile
        self.trace_lock = Lock()
        self.origin = f'http://{address[0]}:{self.server_port}'

    @contextmanager
    def session(self, key):
        with self.sessions_lock:
            now = monotonic()
            for name, entry in tuple(self.sessions.items()):
                if now - entry.seen > 3600 and not entry.lock.locked():
                    del self.sessions[name]
            fresh = key not in self.sessions
            if fresh:
                key = secrets.token_urlsafe(24)
                self.sessions[key] = BrowserSession()
            entry = self.sessions[key]
            entry.seen = now
        with entry.lock:
            yield entry, key if fresh else None

    def trace(self, result):
        if self.tracefile:
            with self.trace_lock, self.tracefile.open('a', encoding='utf-8') as file:
                file.write(json.dumps(result['trace'], ensure_ascii=False) + '\n')


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, body, content_type, session_key=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if session_key:
            self.send_header('Set-Cookie', f'shop_session={session_key}; Path=/; HttpOnly; SameSite=Strict')
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, payload, session_key=None):
        self.send_content(status, json.dumps(payload, ensure_ascii=False).encode(), 'application/json', session_key)

    def do_GET(self):
        if self.path not in ASSETS:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        file, content_type = ASSETS[self.path]
        self.send_content(HTTPStatus.OK, (ROOT / 'web' / file).read_bytes(), content_type)

    def do_POST(self):
        if self.path not in {'/api/ask', '/api/decision', '/api/reset'}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if (self.headers.get('Host') != self.server.origin.removeprefix('http://')
                or self.headers.get('Origin') not in (None, self.server.origin)
                or self.headers.get_content_type() != 'application/json'):
            self.send_json(HTTPStatus.FORBIDDEN, {'text': 'Запрос должен исходить из этого чата.'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length < 10000:
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
            cookies = SimpleCookie(self.headers.get('Cookie', ''))
        except (ValueError, CookieError):
            self.send_json(HTTPStatus.BAD_REQUEST, {'text': 'Некорректный запрос.'})
            return
        cookie = cookies.get('shop_session')
        with self.server.session(cookie.value if cookie else None) as (entry, fresh_key):
            if self.path == '/api/ask':
                result = self.server.agent.ask(entry.data, body.get('question'))
            elif self.path == '/api/reset':
                entry.data = Session()
                result = {'code': 'reset'}
            elif type(body.get('approve')) is bool and isinstance(body.get('token'), str):
                result = self.server.agent.decide(entry.data, body['token'], body['approve'])
            else:
                self.send_json(HTTPStatus.BAD_REQUEST, {'text': 'Ожидается явное подтверждение.'}, fresh_key)
                return
            if 'trace' in result:
                self.server.trace(result)
            self.send_json(HTTPStatus.OK, result, fresh_key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--db', type=Path, default=ROOT / 'runs' / 'shop.db')
    parser.add_argument('--data', type=Path, default=ROOT / 'data')
    parser.add_argument('--trace', type=Path, default=ROOT / 'runs' / 'chat-traces.jsonl')
    args = parser.parse_args()
    args.trace.parent.mkdir(parents=True, exist_ok=True)
    agent = Agent(Shop(args.db, args.data / 'shop.sql'), Knowledge(args.data), Model.from_env())
    with ChatServer((LOCAL_HOST, args.port), agent, args.trace) as server:
        print(f'Чат магазина: {server.origin}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
