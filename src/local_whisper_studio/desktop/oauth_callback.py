"""One-use OAuth replies for both loopback and hosted redirects."""
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Lock
from urllib.parse import parse_qs, urlsplit


class OAuthCallback:
    def __init__(self, origin: str | None = None):
        self.origin = origin
        self.lock = Lock()
        self.pending = {}

    def accept(self, url: str) -> bool:
        parts = urlsplit(url)
        fields = parse_qs(parts.query, max_num_fields=32)
        state = fields.get("state", [""])[0]
        with self.lock:
            reply = self.pending.pop((parts.path, state), None)
            if not reply:
                return False
            result, ready = reply
            result.update({key: fields[key][0] for key in ("code", "error") if key in fields})
            ready.set()
            return True

    def listen(self, path: str, state: str):
        return Reply(self, path, state)


class Reply:
    def __init__(self, receiver, path: str, state: str):
        self.receiver = receiver
        self.result = {}
        self.ready = Event()
        self.server = None
        if receiver.origin is None:
            class Callback(BaseHTTPRequestHandler):
                timeout = 3

                def log_message(self, *_args):
                    pass

                def do_GET(self):
                    valid = receiver.accept(self.path)
                    self.send_response(200 if valid else 400)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if valid:
                        self.wfile.write(b"Return to studio-mtng to see the result.")

            self.server = HTTPServer(("127.0.0.1", 0), Callback)
            self.server.timeout = 0.25
            self.url = f"http://127.0.0.1:{self.server.server_port}{path}"
        else:
            if not receiver.origin:
                raise ValueError("Configure the public OAuth origin.")
            self.url = receiver.origin + path
        self.key = urlsplit(self.url).path, state
        with receiver.lock:
            receiver.pending[self.key] = self.result, self.ready

    def close(self):
        with self.receiver.lock:
            self.receiver.pending.pop(self.key, None)
        if self.server:
            self.server.server_close()

    def wait(self, cancelled: Event):
        try:
            deadline = time.monotonic() + 180
            while not (self.ready.is_set() or cancelled.is_set() or time.monotonic() >= deadline):
                if self.server:
                    self.server.handle_request()
                else:
                    self.ready.wait(0.25)
            return self.result
        finally:
            self.close()
