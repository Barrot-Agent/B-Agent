#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

env_file = ROOT / ".env"
if not os.getenv("GROQ_API_KEY") and env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("GROQ_API_KEY="):
            os.environ["GROQ_API_KEY"] = line.split("=", 1)[1].strip().strip('"').strip("'")

from barrot_agent.barrot_brain import BarrotBrain
from barrot_agent.orchestration.brain_context import build_brain_context

HOST = "127.0.0.1"
PORT = int(os.getenv("BARROT_BRAIN_PORT", "8787"))
BRAIN = BarrotBrain(allow_external_inference=True)

class BrainHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, {"status": "online", "model": BRAIN.GROQ_MODEL, "port": PORT})
        else:
            self._send(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path != "/think":
            self._send(404, {"error": "Not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        question = str(data.get("question", "")).strip()
        if not question:
            self._send(400, {"error": "Missing 'question'"})
            return
        ctx = build_brain_context(question, ROOT)
        prompt = f"{ctx}\n\nUSER QUESTION:\n{question}" if ctx else question
        reply = BRAIN.think(prompt)
        self._send(200, {"response": reply, "context_injected": bool(ctx)})

    def log_message(self, format: str, *args) -> None:
        return

if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), BrainHandler)
    print(f"BarrotBrain daemon listening on http://{HOST}:{PORT}", flush=True)
    server.serve_forever()
