"""Summarizer: both endpoint styles, error surfacing, truncation."""

import json
import threading

import pytest
from http.server import BaseHTTPRequestHandler

from summarizer import ClaudeSummarizer

REPLY = json.dumps({
    "summary": "Short summary.",
    "key_findings": ["finding one", "finding two"],
    "limitations": ["limitation one"],
    "possible_improvements": ["improvement one"],
    "methodology_quality": "strong",
    "evidence_level": "moderate",
    "confidence_score": 0.82,
})


class _Server:
    """Tiny single-purpose HTTP server for one test."""

    def __init__(self, handler):
        from http.server import ThreadingHTTPServer

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _serve(handler_cls):
    server = _Server(handler_cls)
    return server


def test_openai_style_endpoint(write_config):
    write_config()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            json.loads(self.rfile.read(length))
            assert self.path == "/chat/completions"
            assert self.headers.get("api-key") == "test-key"
            body = json.dumps({"choices": [{"message": {"content": REPLY}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _serve(Handler)
    try:
        summarizer = ClaudeSummarizer(
            api_key="test-key",
            base_url=f"http://127.0.0.1:{server.port}/chat/completions",
        )
        assert summarizer.mode == "openai"
        analysis = summarizer.analyze_paper("Title", "Body text")
        assert analysis is not None
        assert analysis.key_findings == ["finding one", "finding two"]
        assert analysis.confidence_score == pytest.approx(0.82)
    finally:
        server.close()


def test_anthropic_style_endpoint(write_config):
    write_config()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            json.loads(self.rfile.read(length))
            assert self.path == "/v1/messages"
            assert self.headers.get("x-api-key") == "test-key"
            body = json.dumps({"content": [{"type": "text", "text": REPLY}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _serve(Handler)
    try:
        summarizer = ClaudeSummarizer(
            api_key="test-key",
            base_url=f"http://127.0.0.1:{server.port}",
        )
        assert summarizer.mode == "anthropic"
        assert summarizer.analyze_paper("Title", "Body").summary == "Short summary."
    finally:
        server.close()


def test_http_error_is_surfaced(write_config):
    write_config()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = b'{"message": "Insufficient token."}'
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _serve(Handler)
    try:
        summarizer = ClaudeSummarizer(
            api_key="test-key",
            base_url=f"http://127.0.0.1:{server.port}/chat/completions",
        )
        result = summarizer.analyze_paper("Title", "Body")
        assert result is None
        assert "400" in summarizer.last_error
        assert "Insufficient token" in summarizer.last_error
    finally:
        server.close()


def test_invalid_json_reply_is_surfaced(write_config):
    write_config()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": "not json"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _serve(Handler)
    try:
        summarizer = ClaudeSummarizer(
            api_key="test-key",
            base_url=f"http://127.0.0.1:{server.port}/chat/completions",
        )
        assert summarizer.analyze_paper("Title", "Body") is None
        assert "JSON" in summarizer.last_error
    finally:
        server.close()


def test_markdown_fenced_json_is_accepted(write_config):
    write_config()
    fenced = "```json\n" + REPLY + "\n```"

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": fenced}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _serve(Handler)
    try:
        summarizer = ClaudeSummarizer(
            api_key="test-key",
            base_url=f"http://127.0.0.1:{server.port}/chat/completions",
        )
        assert summarizer.analyze_paper("Title", "Body").summary == "Short summary."
    finally:
        server.close()


def test_content_is_truncated_from_config(write_config, monkeypatch):
    monkeypatch.setattr(
        "summarizer._analysis_config",
        lambda: type("C", (), {
            "max_content_chars": 50,
            "model": "test-model",
            "max_tokens": 10,
            "timeout": 5.0,
        })(),
    )

    captured = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            captured["prompt"] = payload["messages"][0]["content"]
            body = json.dumps({"choices": [{"message": {"content": REPLY}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = _serve(Handler)
    try:
        summarizer = ClaudeSummarizer(
            api_key="test-key",
            base_url=f"http://127.0.0.1:{server.port}/chat/completions",
            model="test-model",
        )
        summarizer.analyze_paper("Title", "x" * 500)
        # The prompt embeds the truncated content, not the full 500 characters.
        assert "x" * 51 not in captured["prompt"]
    finally:
        server.close()
