"""Optional Claude layer: model-written rationales, creative copy drafts and a visual check.

The deterministic planner decides every allocation. This layer only rewrites
text and looks at creatives, and every model answer is checked before use:

* numbers lock: each number the model writes must already appear in the
  evidence handed to it, and every funded ad must still be named; otherwise
  the deterministic text is kept;
* answers are cached on disk by a hash of the request, so reruns are
  reproducible and cost nothing;
* any API error, refusal or invalid answer falls back to the deterministic
  output, so the run never fails because of the model.

It switches on only when the `anthropic` package is installed and credentials
are present (ANTHROPIC_API_KEY, SPENDGUARD_ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN), or when forced with
`--llm on`. Without them the agent runs exactly as before, with zero calls.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

DEFAULT_MODEL = os.environ.get("SPENDGUARD_MODEL", "claude-opus-5-5")
DEFAULT_EFFORT = os.environ.get("SPENDGUARD_EFFORT", "medium")

# USD per million tokens: input, output, cache write (5 min), cache read.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}

NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
AD_RE = re.compile(r"\bad_\d+\b")


def _norm_num(tok: str) -> str:
    tok = tok.replace(",", "")
    if "." in tok:
        tok = tok.rstrip("0").rstrip(".")
    return tok


def numbers_in(text: str) -> set[str]:
    return {_norm_num(t) for t in NUM_RE.findall(text or "")}


def numbers_locked(candidate: str, evidence: str) -> tuple[bool, list[str]]:
    """True when every number in `candidate` already appears in `evidence`."""
    allowed = numbers_in(evidence)
    extra = sorted(n for n in numbers_in(candidate) if n not in allowed)
    return (not extra), extra


class LLM:
    """Thin wrapper over the Anthropic Messages API with usage accounting and a disk cache."""

    def __init__(self, mode: str = "auto", model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
                 cache_dir: str | os.PathLike | None = None, client: Any = None):
        self.model = model
        self.effort = effort
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.lock = threading.Lock()
        self.usage = {"calls": 0, "cached_answers": 0, "errors": 0, "refusals": 0, "rejected": 0,
                      "input_tokens": 0, "output_tokens": 0,
                      "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        self.by_task: dict[str, dict[str, int]] = {}
        self.client = client
        self.reason = ""
        if mode == "off":
            self.enabled, self.reason = False, "disabled with --llm off"
            return
        if self.client is None:
            try:
                import anthropic  # noqa: F401
            except ImportError:
                self.enabled, self.reason = False, "anthropic package not installed"
                return
            # SPENDGUARD_ANTHROPIC_API_KEY is an alias for hosts (such as Claude Code
            # cloud sessions) that strip ANTHROPIC_API_KEY from the process environment.
            alias_key = os.environ.get("SPENDGUARD_ANTHROPIC_API_KEY")
            has_creds = bool(alias_key or os.environ.get("ANTHROPIC_API_KEY")
                             or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
            if not has_creds and mode != "on":
                self.enabled, self.reason = False, "no ANTHROPIC_API_KEY in the environment"
                return
            import anthropic
            self.client = anthropic.Anthropic(api_key=alias_key) if alias_key else anthropic.Anthropic()
        self.enabled = True
        self.reason = f"enabled ({self.model}, effort {self.effort})"

    # ------------------------------------------------------------------
    def _count(self, task: str, key: str, n: int = 1) -> None:
        with self.lock:
            self.usage[key] = self.usage.get(key, 0) + n
            self.by_task.setdefault(task, {}).setdefault(key, 0)
            self.by_task[task][key] += n

    def cost_usd(self, usage: dict | None = None) -> float:
        u = usage or self.usage
        pin, pout, pcw, pcr = PRICES.get(self.model, PRICES["claude-opus-5-5"])
        return round((u.get("input_tokens", 0) * pin + u.get("output_tokens", 0) * pout
                      + u.get("cache_creation_input_tokens", 0) * pcw
                      + u.get("cache_read_input_tokens", 0) * pcr) / 1e6, 4)

    def _cache_path(self, key: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / key[:2] / f"{key}.json"

    def json_call(self, task: str, system: str, content: list[dict], schema: dict,
                  max_tokens: int = 4000) -> dict | None:
        """One structured-output request. Returns the parsed JSON object or None."""
        if not self.enabled:
            return None
        key = hashlib.sha256(json.dumps([self.model, self.effort, system, content, schema],
                                        sort_keys=True).encode()).hexdigest()
        cp = self._cache_path(key)
        if cp and cp.exists():
            self._count(task, "cached_answers")
            return json.loads(cp.read_text())
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}],
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort,
                               "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except Exception as exc:  # network, auth, rate limit: keep the deterministic text
            self._count(task, "errors")
            self.last_error = f"{type(exc).__name__}: {exc}"
            return None
        self._count(task, "calls")
        u = getattr(resp, "usage", None)
        for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            self._count(task, k, int(getattr(u, k, 0) or 0))
        if getattr(resp, "stop_reason", None) in ("refusal", "max_tokens"):
            self._count(task, "refusals")
            return None
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            self._count(task, "errors")
            return None
        if cp:
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps(data, ensure_ascii=False))
        return data

    def reject(self, task: str) -> None:
        self._count(task, "rejected")


# ----------------------------------------------------------------------
# media frames for the visual check

def media_frames(path: Path, n: int = 3, width: int = 512) -> list[tuple[str, str]]:
    """Return [(media_type, base64)] frames: the image itself, or n frames spread over a video."""
    if not path.exists():
        return []
    suf = path.suffix.lower()
    if suf in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        mt = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
              ".webp": "image/webp", ".gif": "image/gif"}[suf]
        return [(mt, base64.standard_b64encode(path.read_bytes()).decode())]
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "default=nw=1:nk=1", str(path)], capture_output=True, text=True,
                                   timeout=30).stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    out = []
    with tempfile.TemporaryDirectory() as td:
        for i in range(n):
            t = dur * (i + 0.5) / n
            fp = Path(td) / f"f{i}.jpg"
            try:
                subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                                "-vf", f"scale={width}:-2", str(fp)], capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                continue
            if fp.exists():
                out.append(("image/jpeg", base64.standard_b64encode(fp.read_bytes()).decode()))
    return out
