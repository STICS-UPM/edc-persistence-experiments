"""Data source and sink of the transfer control (plan D56), one small HTTP server.

  GET  /files/<bytes>   streams <bytes> bytes of a fixed pattern (the transfer's source;
                        the provider's data plane reads it)
  POST /sink/<id>       receives a pushed file (the transfer's destination, i.e. what the
                        consumer side holds) and records how many bytes arrived and when
  PUT  /sink/<id>       same as POST
  GET  /sink/<id>       {"bytes": n, "first_ts": epoch s, "done_ts": epoch s} or 404

The content is generated on the fly, so no file is stored and every size is available. The
timestamps are the server's clock (time.time()); in Docker on Linux it is the host clock.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHUNK = bytes(range(256)) * 256          # 64 KiB pattern
RECEIVED: dict[str, dict] = {}
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):           # quiet: the server must not add work while measuring
        pass

    def _json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parts = self.path.split("?")[0].strip("/").split("/")
        if len(parts) == 2 and parts[0] == "files" and parts[1].isdigit():
            size = int(parts[1])
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            left = size
            while left > 0:
                piece = CHUNK[:min(left, len(CHUNK))]
                self.wfile.write(piece)
                left -= len(piece)
            return
        if len(parts) == 2 and parts[0] == "sink":
            with LOCK:
                rec = RECEIVED.get(parts[1])
            return self._json(200, rec) if rec else self._json(404, {})
        self._json(404, {})

    def _receive(self):
        parts = self.path.split("?")[0].strip("/").split("/")
        if len(parts) < 2 or parts[0] != "sink":
            return self._json(404, {})
        sink_id = parts[1]
        first = time.time()
        n = 0
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            while True:
                line = self.rfile.readline().strip()
                size = int(line.split(b";")[0], 16)
                if size == 0:
                    self.rfile.readline()
                    break
                n += len(self.rfile.read(size))
                self.rfile.readline()
        else:
            left = int(self.headers.get("Content-Length", "0"))
            while left > 0:
                got = len(self.rfile.read(min(left, 1 << 20)))
                if not got:
                    break
                n += got
                left -= got
        done = time.time()
        with LOCK:
            prev = RECEIVED.get(sink_id)
            RECEIVED[sink_id] = {"bytes": n + (prev["bytes"] if prev else 0),
                                 "first_ts": prev["first_ts"] if prev else first,
                                 "done_ts": done, "requests": (prev["requests"] if prev else 0) + 1}
        self._json(200, {})

    do_POST = _receive
    do_PUT = _receive


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
