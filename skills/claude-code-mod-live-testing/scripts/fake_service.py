#!/usr/bin/env python3
"""A local stand-in for an HTTP service, for testing a mod.

  fake_service.py [PORT]      default 8799; exits if the port is taken

  POST /_reply/<path>         body = JSON to answer on <path> from now on
  GET  /_requests             every request so far, as JSON lines
  anything else               the reply set for that path, or 404

Tokens are never recorded: only whether an Authorization header was sent.
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

replies, seen, lock = {}, [], threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, text):
        data = text.encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0))).decode()
        url = urlsplit(self.path)
        path = url.path.strip("/")
        with lock:
            if path == "_requests":
                return self.send(200, "".join(json.dumps(r) + "\n" for r in seen))
            if path.startswith("_reply/"):
                replies[path[len("_reply/"):]] = json.dumps(json.loads(body))
                return self.send(200, "{}")
            seen.append({"at": round(time.time(), 3), "method": self.command, "path": path,
                         "query": url.query, "body": body, "auth": "authorization" in self.headers})
            if path in replies:
                return self.send(200, replies[path])
        return self.send(404, '{"error": "no reply set"}')

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
try:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
except OSError as error:
    sys.exit(f"port {port}: {error}. An old fake may still be running.")
print(f"fake service on 127.0.0.1:{port}", flush=True)
server.serve_forever()
