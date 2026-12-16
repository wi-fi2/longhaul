"""The launch manifest: settings, server version and model digests, checked against a fake Ollama server."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from longhaul import manifest
from longhaul.runs import RunSpec

WEIGHTS = "60e05f2100071479f596b964f89f510f057ce397ea22f2833a0cfe029bfc2463"


class FakeOllama(BaseHTTPRequestHandler):
    def do_GET(self):
        body = {
            "/api/version": {"version": "0.5.7"},
            "/api/tags": {
                "models": [
                    {
                        "name": "longhaul-qwen2.5-coder-7b:latest",
                        "digest": "b3c6b2f9f36a" + "0" * 52,
                        "details": {"quantization_level": "Q4_K_M", "parameter_size": "7.6B"},
                    }
                ]
            },
        }.get(self.path)
        self._send(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._send(
            {"modelfile": f"# comment\nFROM /somewhere/blobs/sha256-{WEIGHTS}\nPARAMETER num_ctx 8192\n"}
            if self.path == "/api/show"
            else None
        )

    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200 if body is not None else 404)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()


def llm_spec(base_url: str, model: str = "longhaul-qwen2.5-coder-7b") -> dict:
    return RunSpec(task="", agent="llm", llm={"base_url": base_url, "model": model, "temperature": 0.7}).__dict__


def test_the_manifest_records_the_server_and_both_digests(server, tmp_path):
    m = manifest.launch("bench", llm_spec(server), {"k": 3}, tmp_path / "study.jsonl", expect_digest=WEIGHTS[:12])
    assert m["server"]["ollama_version"] == "0.5.7"
    assert m["server"]["weights_digest"] == WEIGHTS and m["server"]["model_digest"].startswith("b3c6b2f9f36a")
    assert m["digest_verified"] == WEIGHTS[:12]
    assert m["llm"]["top_p"] == 0.8 and m["settings"]["max_turns"] == 16 and m["settings"]["normalize_test_output"]
    [line] = (tmp_path / "study.manifest.jsonl").read_text().splitlines()
    assert json.loads(line)["run"] == {"k": 3}
    assert "/somewhere" not in line  # only the digest is taken from the modelfile, never its paths


def test_a_launch_against_another_model_digest_stops(server, tmp_path):
    with pytest.raises(SystemExit, match="expected model digest"):
        manifest.launch("bench", llm_spec(server), {}, tmp_path / "study.jsonl", expect_digest="deadbeef")
    with pytest.raises(SystemExit, match="not on the Ollama server"):
        manifest.launch("bench", llm_spec(server, "other-model"), {}, tmp_path / "study.jsonl")
    assert not (tmp_path / "study.manifest.jsonl").exists()


def test_a_scripted_run_records_settings_without_a_server(tmp_path):
    m = manifest.build("crash", RunSpec(task="", settings={"max_turns": 40}).__dict__, {})
    assert m["server"] is None and m["settings"]["max_turns"] == 40
