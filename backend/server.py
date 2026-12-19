"""Two tiny APIs with deterministic success, missing product and stock failure cases."""

import json
from argparse import ArgumentParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


RESPONSES = {
    "catalog": {
        "/products/42": (200, {"id": 42, "name": "Notebook", "price_yen": 480}),
        "/products/43": (200, {"id": 43, "name": "Pencil", "price_yen": 120}),
    },
    "inventory": {
        "/stock/42": (200, {"quantity": 7}),
        "/stock/43": (503, {"error": "inventory unavailable"}),
    },
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        status, data = self.server.routes.get(path, (404, {"error": "not found"}))
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("service", choices=RESPONSES)
    args = parser.parse_args()
    with ThreadingHTTPServer(("0.0.0.0", 8000), Handler) as server:
        server.routes = RESPONSES[args.service]
        server.serve_forever()
