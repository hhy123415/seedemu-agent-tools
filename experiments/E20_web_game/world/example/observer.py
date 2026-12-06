"""Read-only HTTP views for a running multiplayer game."""

import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path


class Handler(BaseHTTPRequestHandler):
    def respond(self, body, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def respond_json(self, data):
        self.respond(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), "application/json")


def observer_handler(game):
    page = Path(__file__).with_name("observer.html").read_bytes()

    class Observer(Handler):
        def do_GET(self):
            if self.path == "/":
                self.respond(page, "text/html")
            elif self.path == "/api/state":
                self.respond_json(game.snapshot())
            else:
                self.send_error(404)

    return Observer
