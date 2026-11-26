"""A tiny in-process stand-in for the catalogue part of EDC's Management API v3.

Only for testing the scripts without a connector: create (409 on duplicates), read (404),
update, delete, and list with "=" / "in" filters, sort, limit and offset, for assets, policy
definitions and contract definitions. It also refuses to delete a policy that a contract
definition references, like EDC. It does not implement negotiations or transfers.

``broken=True`` imitates two triplestore defects: list ignores filters and sorting (FN-2)
and reads never find anything (FN-1).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KINDS = ("assets", "policydefinitions", "contractdefinitions")


def make_server(broken: bool = False):
    stores = {k: {} for k in KINDS}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body=None):
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _parts(self):
            parts = self.path.split("/")
            # /management/v3/<kind>[/<id or request>]
            kind = parts[3] if len(parts) > 3 else None
            rest = parts[4] if len(parts) > 4 else None
            return kind, rest

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n)) if n else None

        def do_POST(self):
            kind, rest = self._parts()
            if kind not in KINDS:
                return self._send(404)
            body = self._body()
            with lock:
                store = stores[kind]
                if rest == "request":
                    items = list(store.values())
                    if not broken:
                        for f in body.get("filterExpression", []):
                            right = f["operandRight"]
                            if f["operator"] == "=":
                                items = [i for i in items if i["@id"] == right]
                            elif f["operator"] == "in":
                                items = [i for i in items if i["@id"] in right]
                        if body.get("sortField") == "id":
                            items.sort(key=lambda i: i["@id"],
                                       reverse=body.get("sortOrder") == "DESC")
                    off, lim = body.get("offset", 0), body.get("limit", 50)
                    return self._send(200, items[off:off + lim])
                if body["@id"] in store:
                    return self._send(409, [{"message": "exists"}])
                store[body["@id"]] = body
                return self._send(200, {"@id": body["@id"]})

        def do_GET(self):
            kind, rest = self._parts()
            with lock:
                item = None if broken else stores.get(kind, {}).get(rest)
            return self._send(200, item) if item else self._send(404, [{"message": "not found"}])

        def do_PUT(self):
            kind, rest = self._parts()
            body = self._body()
            with lock:
                store = stores.get(kind, {})
                if body["@id"] not in store:
                    return self._send(404)
                store[body["@id"]] = body
            return self._send(204)

        def do_DELETE(self):
            kind, rest = self._parts()
            with lock:
                store = stores.get(kind, {})
                if rest not in store:
                    return self._send(404)
                if kind == "policydefinitions" and any(
                        cd["accessPolicyId"] == rest or cd["contractPolicyId"] == rest
                        for cd in stores["contractdefinitions"].values()):
                    return self._send(409)
                del store[rest]
            return self._send(204)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, stores
