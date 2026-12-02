"""DSP counterparty that accepts a contract request and never answers further.

Used only to prepare negotiations for the measured "terminate" (scripts/run_block.py): a
consumer negotiation sent here reaches REQUESTED and waits there without a lease, as with a
provider that has not answered yet, so the termination command can be measured. A
negotiation sent to an unreachable address stays REQUESTING under the state machine's lease
and the command is refused with 409 (checked 2026-12-02 on PostgreSQL and Fuseki).

POST .../negotiations/request      -> 201 ContractNegotiation (REQUESTED) echoing consumerPid
any other POST (e.g. termination)   -> 200
"""
import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.endswith("/negotiations/request"):
            msg = json.loads(body or b"{}")
            reply = {"@context": ["https://w3id.org/dspace/2025/1/context.jsonld"],
                     "@type": "ContractNegotiation", "providerPid": f"stub-{uuid.uuid4()}",
                     "consumerPid": msg.get("consumerPid"), "state": "REQUESTED"}
            data = json.dumps(reply).encode()
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
