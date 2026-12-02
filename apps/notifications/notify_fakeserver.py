"""A loopback stand-in for Notify, for tests only. It speaks just enough of the
consumer API to exercise the client over real HTTP (timeouts, redirects, sizes)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def message(id="ntf_1", channel="email", to="a@example.com", subject="Hi", status="queued",
            sandbox=True, attempts=0):
    return {"id": id, "channel": channel, "to": to, "subject": subject, "status": status,
            "sandbox": sandbox, "created_at": 1_700_000_000, "attempts": attempts}


def accepted(msg=None, replayed=False):
    return (200 if replayed else 202, {}, json.dumps({"data": msg or message(), "replayed": replayed}))


def error(status, code, text="", headers=None):
    return (status, headers or {}, json.dumps({"error": {"code": code, "message": text}}))


class FakeNotify:
    """``script`` is a callable(request) -> (status, headers, body[, delay_seconds])."""

    def __init__(self, script=None):
        self.requests = []
        self.script = script or (lambda request: accepted())
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # keep test output quiet
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                request = {"method": self.command, "path": self.path,
                           "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                outer.requests.append(request)
                result = outer.script(request)
                status, headers, payload = result[:3]
                if len(result) > 3:
                    time.sleep(result[3])
                data = payload.encode() if isinstance(payload, str) else payload
                try:
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = do_POST = _serve

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._server.handle_error = lambda *args: None  # clients that time out reset the socket
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=lambda: self._server.serve_forever(poll_interval=0.01), daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
