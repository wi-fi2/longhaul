"""A record of what a study ran against, written when it launches.

One JSON line per launch is appended to `<results>.manifest.jsonl`, so a study that was stopped
and restarted keeps a line for each start. It holds the harness and model-client settings, the
endpoint, and, for an Ollama server, its version and the model's digests: the manifest digest
(what `ollama list` shows) and the digest of the weights blob the model is built from. With
`expect_digest` the launch stops unless one of them starts with it, so a re-pulled or rebuilt
model cannot slip into a run unnoticed. API keys are never read or recorded; only the name of
the variable that holds one.
"""

from __future__ import annotations

import dataclasses
import json
import platform
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__

_BLOB = re.compile(r"sha256[-:]([0-9a-f]{64})")


class ManifestError(Exception):
    pass


def _get(url: str, body: dict | None = None, timeout: float = 10) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        return json.load(resp)


def ollama_info(base_url: str, model: str) -> dict | None:
    """Server version and model digests from Ollama's native API, or None if the endpoint is not Ollama."""
    root = re.sub(r"/v1/?$", "", base_url.rstrip("/"))
    try:
        version = _get(f"{root}/api/version").get("version")
        tags = _get(f"{root}/api/tags").get("models", [])
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError):
        return None
    names = {model, model if ":" in model else f"{model}:latest"}
    entry = next((m for m in tags if m.get("name") in names or m.get("model") in names), None)
    if entry is None:
        raise ManifestError(f"model {model!r} is not on the Ollama server at {root}")
    weights = None
    try:
        show = _get(f"{root}/api/show", {"model": entry["name"]})
        from_line = next((line for line in show.get("modelfile", "").splitlines() if line.startswith("FROM ")), "")
        match = _BLOB.search(from_line)
        weights = match.group(1) if match else None
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError):
        pass
    details = entry.get("details", {})
    return {
        "ollama_version": version,
        "model_name": entry["name"],
        "model_digest": entry.get("digest"),
        "weights_digest": weights,
        "quantization": details.get("quantization_level"),
        "parameter_size": details.get("parameter_size"),
        "family": details.get("family"),
    }


def build(command: str, spec: dict, run: dict, expect_digest: str | None = None) -> dict:
    """The manifest for one launch. `spec` is a RunSpec as a dict, `run` the study's own options."""
    from .runs import RunSpec, settings_of

    settings = dataclasses.asdict(settings_of(RunSpec(**spec)))
    manifest: dict[str, Any] = {
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "command": command,
        "longhaul": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(terse=True),
        "agent": spec["agent"],
        "llm": spec.get("llm", {}),
        "settings": settings,
        "run": run,
    }
    server = None
    if spec["agent"] == "llm":
        llm = spec.get("llm", {})
        server = ollama_info(llm["base_url"], llm["model"])
        manifest["llm"] = {**_client_defaults(), **llm}
    manifest["server"] = server
    if expect_digest:
        found = [d for d in ((server or {}).get("model_digest"), (server or {}).get("weights_digest")) if d]
        if not any(d.startswith(expect_digest.removeprefix("sha256:")) for d in found):
            raise ManifestError(f"expected model digest {expect_digest}, the server reports {found or 'none'}")
        manifest["digest_verified"] = expect_digest
    return manifest


def _client_defaults() -> dict:
    from .llm import ChatClient

    return {f.name: f.default for f in dataclasses.fields(ChatClient) if f.default is not dataclasses.MISSING}


def record(results: Path, manifest: dict) -> Path:
    path = results.with_name(results.name.removesuffix(".jsonl") + ".manifest.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as fh:
        fh.write(json.dumps(manifest, sort_keys=True) + "\n")
    return path


def launch(command: str, spec: dict, run: dict, results: Path, expect_digest: str | None = None) -> dict:
    try:
        manifest = build(command, spec, run, expect_digest)
    except ManifestError as exc:
        sys.exit(f"longhaul {command}: {exc}")
    record(results, manifest)
    return manifest
