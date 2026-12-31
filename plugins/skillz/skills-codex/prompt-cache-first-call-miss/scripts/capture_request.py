"""Print the request body litellm actually sends to Anthropic, without a key or
the network: a local stub answers as the Messages API and records the POST.

Use it to see where cache_control lands for a given message shape and set of
cache_control_injection_points before trusting a cache fix. Edit MESSAGES and
POINTS to match your application.

    python -I capture_request.py
"""
import http.server
import json
import threading

import litellm

MESSAGES = [
    {"role": "system", "content": "STABLE: identity, rules, tool guidance"},
    {"role": "system", "content": "TURN: date, asker, thread history"},
    {"role": "user", "content": "hi"},
]
POINTS = [
    {"location": "message", "index": 0},    # the stable system message only
    {"location": "message", "index": -1},   # the last message: next step's prefix
]
TOOLS = [{"type": "function", "function": {
    "name": "f", "description": "d", "parameters": {"type": "object", "properties": {}}}}]

seen = []


class _Stub(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
        body = json.dumps({
            "id": "m", "type": "message", "role": "assistant", "model": "stub",
            "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A002 -- base signature
        pass


def main():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    litellm.completion(
        model="anthropic/claude-sonnet-4-5", messages=MESSAGES, tools=TOOLS, api_key="stub",
        api_base=f"http://127.0.0.1:{srv.server_port}",
        cache_control_injection_points=POINTS)
    req = seen[-1]
    print("system:  ", json.dumps(req.get("system"), indent=1))
    print("messages:", json.dumps(req.get("messages"), indent=1))
    print("tools marked:", sum("cache_control" in t for t in req.get("tools") or []))


if __name__ == "__main__":
    main()
