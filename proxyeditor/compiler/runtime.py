"""Stage 1 multimodal coding-agent runtimes for the Edit-Local Proxy Compiler.

Matches the paper's Stage 1 harness runtimes:
  - ``codex`` (default): Codex CLI (``codex exec`` / ``codex exec resume``) with Kimi K3.1 Pro
    or any OpenAI-compatible Responses endpoint (``OPENAI_API_KEY`` + ``OPENAI_BASE_URL``).
  - ``claude-code``: Claude Code CLI (``claude -p``) with Claude Opus 5.5 (zero-retraining swap,
    via ``ANTHROPIC_API_KEY`` or an authenticated Claude Code session).
  - ``openai`` / ``anthropic`` / ``gemini``: optional direct HTTP API runtimes without CLI deps.
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
from threading import Timer
import time
import uuid

import requests

RETRYABLE_HTTP = {408, 409, 425, 429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = (20, 300)
MAX_RETRIES = 4
STAGE_TIMEOUT_SECONDS = 900

AUTHOR_SYSTEM_PROMPT = (
    "You design procedural white-model video scenes. Use the supplied images in order and follow "
    "the current stage's response format. Return the requested plan, full JavaScript, or repair edits "
    "in your response. The controller applies the artifact and renders the scene."
)
REVIEWER_SYSTEM_PROMPT = (
    "You are the visual reviewer in a staged white-model video workflow. Review only the "
    "supplied instructions and images. Follow the requested response format."
)

FENCE_OPEN = re.compile(r"\A\s*\x60{3}(js|javascript|mjs|json)?[ \t]*\r?\n", re.IGNORECASE)
FENCE_CLOSE = re.compile(r"\r?\n\x60{3}[ \t]*\s*\Z")
MIN_CONTINUATION_OVERLAP = 32
JS_FENCE_LANGUAGES = {"js", "javascript", "mjs"}
CLAUDE_FINAL_STOPS = {"end_turn", "tool_use", "max_tokens", "stop_sequence", "pause_turn", "refusal"}


@dataclass(frozen=True)
class RuntimeResult:
    session_id: str | None
    text: str
    stop_reason: str | None = None


def _image_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    return "image/png"


def _encode_image_b64(path: Path) -> tuple[str, str]:
    raw = Path(path).read_bytes()
    return _image_mime(Path(path)), base64.b64encode(raw).decode("ascii")


def _compute_usd(
    input_tokens: int,
    cached_input_tokens: int,
    cache_write_input_tokens: int,
    output_tokens: int,
    pricing: dict[str, Decimal] | None,
) -> Decimal:
    if not pricing:
        return Decimal("0")
    uncached = max(0, input_tokens - cached_input_tokens - cache_write_input_tokens)
    million = Decimal("1000000")
    total = (
        Decimal(uncached) * pricing.get("input", Decimal("0"))
        + Decimal(cached_input_tokens) * pricing.get("cached_input", pricing.get("input", Decimal("0")))
        + Decimal(cache_write_input_tokens) * pricing.get("cache_write", pricing.get("input", Decimal("0")))
        + Decimal(output_tokens) * pricing.get("output", Decimal("0"))
    ) / million
    return total.quantize(Decimal("0.000001"))


def _append_usage(
    case_dir: Path,
    *,
    stage: str,
    request_id: str,
    input_tokens: int,
    cached_input_tokens: int,
    cache_write_input_tokens: int,
    output_tokens: int,
    usd: Decimal = Decimal("0"),
) -> None:
    row = {
        "request_id": request_id,
        "stage": stage,
        "input_tokens": max(0, int(input_tokens)),
        "cached_input_tokens": max(0, int(cached_input_tokens)),
        "cache_write_input_tokens": max(0, int(cache_write_input_tokens)),
        "output_tokens": max(0, int(output_tokens)),
        "usd": str(usd),
    }
    with (case_dir / "usage.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, separators=(",", ":")) + "\n")


def _signal_group(process: subprocess.Popen, signum: int) -> None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signum)
        except ProcessLookupError:
            pass


def _terminate_group(process: subprocess.Popen) -> None:
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        _signal_group(process, signal.SIGKILL)
        process.wait()


def _redact_bytes(line: bytes, secret_values: list[bytes]) -> bytes:
    for secret in secret_values:
        line = line.replace(secret, b"[REDACTED]")
    return line


def _env_secrets(env: dict[str, str]) -> list[bytes]:
    return sorted(
        {
            val.encode("utf-8")
            for key, val in env.items()
            if len(val) >= 8 and any(tag in key.upper() for tag in ("API_KEY", "AUTH_TOKEN", "SECRET"))
        },
        key=len,
        reverse=True,
    )


# ---------------------------------------------------------------------------
# 1. Native Codex CLI Runtime (Paper Default: Kimi K3.1 Pro via `codex exec`)
# ---------------------------------------------------------------------------

def _codex_binary() -> str:
    candidate = os.environ.get("PROXYEDITOR_CODEX_BIN") or shutil.which("codex")
    if not candidate:
        raise RuntimeError(
            "Codex CLI ('codex') not found on PATH. Install @openai/codex or set PROXYEDITOR_CODEX_BIN."
        )
    return candidate


def _extract_codex_thread_id(events_path: Path) -> str | None:
    if not events_path.is_file():
        return None
    with events_path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("type") == "thread.started":
                return row.get("thread_id")
    return None


def _record_codex_usage(events_path: Path, case_dir: Path, stage: str) -> None:
    if not events_path.is_file():
        return
    with events_path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("type") == "turn.completed" and isinstance(row.get("usage"), dict):
                usage = row["usage"]
                total_in = int(usage.get("input_tokens") or 0)
                cached = int(usage.get("cached_input_tokens") or 0)
                out = int(usage.get("output_tokens") or 0)
                _append_usage(
                    case_dir,
                    stage=stage,
                    request_id=f"{stage}-{uuid.uuid4().hex[:10]}",
                    input_tokens=max(0, total_in - cached),
                    cached_input_tokens=cached,
                    cache_write_input_tokens=0,
                    output_tokens=out,
                )


class CodexRuntime:
    """Native Codex CLI runtime matching the paper's Stage 1 Kimi K3.1 Pro harness.

    Runs ``codex exec`` (and ``codex exec resume`` for multi-turn author sessions) in
    read-only, tool-free mode with ``--image=<path>`` visual inputs and ``--json`` logs.
    """

    def __init__(
        self,
        case_dir: Path,
        workspace: Path,
        *,
        model: str = "kimi-k3.1-pro",
        api_key: str | None = None,
        base_url: str | None = None,
        reasoning_effort: str = "high",
        codex_bin: str | None = None,
        timeout_seconds: int = STAGE_TIMEOUT_SECONDS,
    ):
        self.case_dir = Path(case_dir).resolve()
        self.workspace = Path(workspace).resolve()
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("MOONSHOT_API_KEY") or ""
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL") or "").rstrip("/")
        self.reasoning_effort = reasoning_effort
        self.codex_bin = codex_bin or _codex_binary()
        self.timeout_seconds = timeout_seconds

        self.profile = self.case_dir / "codex-profile"
        self.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._prepare_profile()

    def _prepare_profile(self) -> None:
        config_path = self.profile / "config.toml"
        if config_path.exists():
            return
        if self.base_url:
            toml = (
                f'model = {json.dumps(self.model)}\n'
                'model_provider = "proxyeditor_provider"\n'
                f'model_reasoning_effort = {json.dumps(self.reasoning_effort)}\n'
                'web_search = "disabled"\n\n'
                '[model_providers.proxyeditor_provider]\n'
                'name = "ProxyEditor OpenAI-Compatible Responses Provider"\n'
                f'base_url = {json.dumps(self.base_url)}\n'
                'wire_api = "responses"\n'
                'env_key = "OPENAI_API_KEY"\n'
                'requires_openai_auth = false\n\n'
                '[analytics]\n'
                'enabled = false\n'
            )
            config_path.write_text(toml, encoding="utf-8")
            config_path.chmod(0o600)
            return

        user_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
        for fname in ("config.toml", "auth.json"):
            src = user_home / fname
            if src.is_file():
                dst = self.profile / fname
                shutil.copyfile(src, dst)
                dst.chmod(0o600)

    def invoke(
        self,
        prompt: str,
        *,
        stage: str,
        images=(),
        resume: str | None = None,
        read_only: bool = False,
    ) -> RuntimeResult:
        records = self.case_dir / "codex-invocations"
        records.mkdir(mode=0o700, exist_ok=True)
        record = records / f"{stage}-{secrets.token_hex(4)}"
        record.mkdir(mode=0o700)
        events = record / "events.jsonl"
        final = record / "final.txt"

        config = [
            f'model={json.dumps(self.model)}',
            f'model_reasoning_effort={json.dumps(self.reasoning_effort)}',
            'approval_policy="never"',
            "allow_login_shell=false",
            'sandbox_mode="read-only"',
            "features.shell_tool=false",
            "features.goals=false",
            "features.multi_agent=false",
            "features.view_image=false",
        ]
        launch = [self.codex_bin, "exec"]
        if resume:
            launch.append("resume")
        for setting in config:
            launch.extend(("-c", setting))
        launch.extend(("--skip-git-repo-check", "--json", "-o", str(final)))
        launch.extend(f"--image={Path(path).resolve(strict=True)}" for path in images)
        launch.append("--")
        if resume:
            launch.append(resume)
        launch.append("-")

        env = dict(os.environ, CODEX_HOME=str(self.profile))
        if self.api_key:
            env["OPENAI_API_KEY"] = self.api_key
        stop = None
        with events.open("wb") as stdout, (record / "stderr.log").open("wb") as stderr:
            with subprocess.Popen(
                launch,
                cwd=self.workspace,
                env=env,
                stdin=subprocess.PIPE,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            ) as proc:
                try:
                    proc.communicate(prompt.encode("utf-8"), timeout=self.timeout_seconds)
                    stop = None if proc.returncode == 0 else f"codex_exit_{proc.returncode}"
                except subprocess.TimeoutExpired:
                    _terminate_group(proc)
                    stop = "timeout"

        sid = _extract_codex_thread_id(events)
        answer = final.read_text(encoding="utf-8").strip() if final.is_file() else ""
        _record_codex_usage(events, self.case_dir, stage)
        if stop is None and (not sid or (resume and sid != resume) or not answer):
            stop = "incomplete_codex_receipt"
        return RuntimeResult(sid or resume, answer, stop)


# ---------------------------------------------------------------------------
# 2. Native Claude Code CLI Runtime (Paper Zero-Retraining Swap: Claude Opus 5.5)
# ---------------------------------------------------------------------------

def _claude_binary() -> str:
    candidate = os.environ.get("PROXYEDITOR_CLAUDE_BIN") or shutil.which("claude")
    if not candidate:
        raise RuntimeError(
            "Claude Code CLI ('claude') not found on PATH. Install @anthropic-ai/claude-code "
            "or set PROXYEDITOR_CLAUDE_BIN."
        )
    return candidate


def _json_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


def _continues_js_at_line_boundary(first_code: str, tail: str) -> bool:
    preceding = re.search(r"(?:\A|\n)([ \t]+)\S[^\r\n]*;[ \t]*\r?\n\Z", first_code)
    next_line = tail.splitlines()[0] if tail else ""
    following = re.match(
        r"([ \t]+)(?:(?:const|let|if|for|return)\b|[A-Za-z_$][\w.$]*(?:\(|\[|\.))",
        next_line,
    )
    return (
        preceding is not None
        and following is not None
        and preceding[1] == following[1]
        and next_line not in first_code.splitlines()
        and "\x60" * 3 not in FENCE_CLOSE.sub("", tail)
        and not any(first_code.endswith(tail[:length]) for length in range(1, MIN_CONTINUATION_OVERLAP))
    )


def _reassemble_capped_reply(completed: dict, final: str, *, allow_line_boundary: bool = False):
    """Recover a closed artifact candidate from two max_tokens-continued Claude Code replies."""
    if len(completed) != 2 or any(part is None for part in completed.values()):
        return None
    (_, (first_stop, first)), (_, (last_stop, last)) = completed.items()
    if first_stop != "max_tokens" or last_stop != "end_turn" or last.strip() != final.strip():
        return None

    first_open = FENCE_OPEN.match(first)
    last_open = FENCE_OPEN.match(last)
    if first_open:
        if "\x60" * 3 in first[first_open.end():] or not FENCE_CLOSE.search(last):
            return None
        language = (first_open[1] or "").lower()
        if last_open and ((last_open[1] or "").lower() == "json") != (language == "json"):
            return None
        first_code = first[first_open.end():]
        tail = last[last_open.end():] if last_open else last
    elif first.lstrip().startswith("{") and not last_open and last.rstrip().endswith("}"):
        if _json_object(first) or _json_object(last):
            return None
        language = "json"
        first_code, tail = first, last
    else:
        return None

    if language == "json":
        last_body = FENCE_CLOSE.sub("", tail) if first_open else tail
        if _json_object(last_body):
            return None
    elif tail.lstrip().startswith(("import ", "export ")):
        return None

    overlaps = [
        length
        for length in range(MIN_CONTINUATION_OVERLAP, min(len(first_code), len(tail)) + 1)
        if first_code.endswith(tail[:length])
    ]
    if len(overlaps) == 1:
        (overlap,) = overlaps
    elif (
        allow_line_boundary
        and not overlaps
        and first_open
        and last_open
        and language in JS_FENCE_LANGUAGES
        and (last_open[1] or "").lower() == language
        and _continues_js_at_line_boundary(first_code, tail)
    ):
        overlap = 0
    else:
        return None

    combined = first + tail[overlap:]
    if language == "json":
        payload = FENCE_CLOSE.sub("", combined[first_open.end():]) if first_open else combined
        if not _json_object(payload):
            return None
    return combined


def _claude_image_message(prompt: str, images, sid: str) -> bytes:
    blocks: list[dict] = [{"type": "text", "text": prompt}]
    for img in images:
        path = Path(img)
        data = path.read_bytes()
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        else:
            mime = _image_mime(path)
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": mime,
                    "data": base64.b64encode(data).decode("ascii"),
                },
            }
        )
    msg = {
        "type": "user",
        "message": {"role": "user", "content": blocks},
        "session_id": sid,
        "parent_tool_use_id": None,
    }
    return (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")


class ClaudeCodeRuntime:
    """Native Claude Code CLI runtime matching the paper's Stage 1 Claude Opus 5.5 harness.

    Runs ``claude -p`` in tool-free stream-json mode with isolated builder/reviewer sessions.
    """

    def __init__(
        self,
        case_dir: Path,
        workspace: Path,
        *,
        model: str = "claude-opus-5-5",
        api_key: str | None = None,
        base_url: str | None = None,
        effort: str = "medium",
        claude_bin: str | None = None,
        timeout_seconds: int = 600,
    ):
        self.case_dir = Path(case_dir).resolve()
        self.workspace = Path(workspace).resolve()
        self.model = model
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY") or ""
        self.base_url = (base_url or os.environ.get("ANTHROPIC_BASE_URL") or "").rstrip("/")
        self.effort = effort
        self.claude_bin = claude_bin or _claude_binary()
        self.timeout_seconds = timeout_seconds
        self.logs = self.case_dir / "claude"
        self.logs.mkdir(parents=True, exist_ok=True)

    def invoke(
        self,
        prompt: str,
        *,
        stage: str,
        images=(),
        resume: str | None = None,
        read_only: bool = False,
    ) -> RuntimeResult:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", stage):
            raise ValueError("Invalid Claude stage name")
        sid = str(uuid.UUID(resume)) if resume else str(uuid.uuid4())
        role = "reviewer" if read_only else "builder"
        config_dir = self.logs / f"{role}-config"
        config_dir.mkdir(parents=True, exist_ok=True)
        cwd = self.workspace
        if read_only:
            cwd = self.logs / "review-workspace"
            cwd.mkdir(exist_ok=True)

        order = sum(1 for p in self.logs.iterdir() if p.name[:3].isdigit())
        invocation = self.logs / f"{order:03d}-{stage}"
        invocation.mkdir(parents=True, exist_ok=True)

        max_output_tokens = 4096 if read_only else 8192
        argv = [
            self.claude_bin,
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--input-format", "stream-json",
            "--model", self.model,
            "--effort", self.effort,
            "--tools", "",
            "--strict-mcp-config",
            "--mcp-config", json.dumps({"mcpServers": {}}),
            "--disable-slash-commands",
            "--system-prompt", REVIEWER_SYSTEM_PROMPT if read_only else AUTHOR_SYSTEM_PROMPT,
            "--max-turns", "2",
            "--resume" if resume else "--session-id", sid,
        ]
        env = dict(
            os.environ,
            DISABLE_AUTO_COMPACT="1",
            CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(max_output_tokens),
        )
        env.pop("MAX_THINKING_TOKENS", None)
        if self.api_key:
            env["CLAUDE_CONFIG_DIR"] = str(config_dir)
            env["ANTHROPIC_API_KEY"] = self.api_key
        if self.base_url:
            env["ANTHROPIC_BASE_URL"] = self.base_url

        secret_bytes = _env_secrets(env)
        message = _claude_image_message(prompt, images, sid)
        completed_text: dict[str, tuple[str, str] | None] = {}
        seen_ids: set[str] = set()
        result: dict = {}
        reason: str | None = None

        def _write_stdin(proc):
            try:
                assert proc.stdin is not None
                with proc.stdin as stdin:
                    stdin.write(message)
            except BrokenPipeError:
                pass

        def _copy_stderr(proc):
            assert proc.stderr is not None
            with (invocation / "stderr.log").open("wb") as out:
                for raw in proc.stderr:
                    out.write(_redact_bytes(raw, secret_bytes))

        with subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        ) as proc, ThreadPoolExecutor(max_workers=2) as helpers:
            writer = helpers.submit(_write_stdin, proc)
            errlog = helpers.submit(_copy_stderr, proc)
            deadline = Timer(self.timeout_seconds, _terminate_group, (proc,))
            deadline.daemon = True
            deadline.start()
            try:
                assert proc.stdout is not None
                with (invocation / "stream.jsonl").open("wb") as log:
                    for raw in proc.stdout:
                        clean = _redact_bytes(raw, secret_bytes)
                        log.write(clean)
                        log.flush()
                        if not clean.strip():
                            continue
                        event = json.loads(clean)
                        kind = event.get("type")
                        if kind == "assistant":
                            msg = event.get("message") or {}
                            stop_r = msg.get("stop_reason")
                            req_id = msg.get("id")
                            if stop_r in CLAUDE_FINAL_STOPS and req_id and req_id not in seen_ids:
                                seen_ids.add(req_id)
                                usage = msg.get("usage") or {}
                                _append_usage(
                                    self.case_dir,
                                    stage=stage,
                                    request_id=req_id,
                                    input_tokens=int(usage.get("input_tokens") or 0),
                                    cached_input_tokens=int(usage.get("cache_read_input_tokens") or 0),
                                    cache_write_input_tokens=int(usage.get("cache_creation_input_tokens") or 0),
                                    output_tokens=int(usage.get("output_tokens") or 0),
                                )
                                txt = "".join(
                                    b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text"
                                )
                                completed_text[req_id] = (stop_r, txt)
                        elif kind == "result":
                            result = event
                returncode = proc.wait(timeout=5)
                writer.result()
                errlog.result()
            except Exception as exc:
                reason = reason or f"claude_runtime: {type(exc).__name__}: {exc}"
                _terminate_group(proc)
                returncode = proc.returncode
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    _terminate_group(proc)

        if not reason and (
            returncode != 0 or result.get("is_error") is not False or result.get("subtype") != "success"
        ):
            reason = "claude_" + str(result.get("subtype") or f"exit_{returncode}")
        text = result.get("result") or ""
        if reason is None:
            recovered = _reassemble_capped_reply(
                completed_text,
                text,
                allow_line_boundary=not read_only and stage.startswith(("build", "repair")),
            )
            if recovered:
                text = recovered
        return RuntimeResult(sid, text, reason)


# ---------------------------------------------------------------------------
# 3. Optional Direct HTTP API Runtimes (OpenAI-Compatible / Anthropic / Gemini)
# ---------------------------------------------------------------------------

class _BaseMultimodalRuntime:
    """Base multi-turn HTTP runtime with local session persistence and usage metering."""

    def __init__(
        self,
        case_dir: Path,
        scene_dir: Path,
        *,
        model: str,
        api_key: str,
        base_url: str,
        temperature: float = 0.2,
        max_tokens: int = 16384,
        timeout: tuple[int, int] = DEFAULT_TIMEOUT,
        pricing: dict[str, Decimal] | None = None,
    ):
        self.case_dir = Path(case_dir)
        self.scene_dir = Path(scene_dir)
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.pricing = pricing
        self.sessions_dir = self.case_dir / "sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def _session_path(self, session_id: str) -> Path:
        return self.sessions_dir / f"{session_id}.json"

    def _load_history(self, session_id: str | None) -> tuple[str, list[dict]]:
        if session_id and self._session_path(session_id).is_file():
            return session_id, json.loads(self._session_path(session_id).read_text(encoding="utf-8"))
        return session_id or uuid.uuid4().hex[:16], []

    def _save_history(self, session_id: str, history: list[dict]) -> None:
        path = self._session_path(session_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def _record_usage(
        self,
        *,
        stage: str,
        request_id: str,
        input_tokens: int,
        cached_input_tokens: int,
        cache_write_input_tokens: int,
        output_tokens: int,
    ) -> None:
        usd = _compute_usd(
            input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens, self.pricing
        )
        _append_usage(
            self.case_dir,
            stage=stage,
            request_id=request_id,
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            cache_write_input_tokens=cache_write_input_tokens,
            output_tokens=output_tokens,
            usd=usd,
        )

    def _post_with_retry(self, url: str, headers: dict[str, str], payload: dict) -> dict:
        last_err: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                if resp.status_code in RETRYABLE_HTTP and attempt < MAX_RETRIES:
                    retry_after = float(resp.headers.get("Retry-After") or (2**attempt))
                    time.sleep(min(retry_after, 60.0))
                    continue
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_err = exc
                if attempt < MAX_RETRIES:
                    time.sleep(min(2**attempt, 30.0))
                    continue
                raise
        raise RuntimeError(f"API request failed after {MAX_RETRIES} attempts: {last_err}")


class OpenAICompatibleRuntime(_BaseMultimodalRuntime):
    """Direct OpenAI-compatible Chat Completions runtime (Kimi K3.1 Pro, OpenAI, vLLM, etc.)."""

    def invoke(self, prompt: str, *, stage: str, images=(), resume: str | None = None, read_only: bool = False) -> RuntimeResult:
        session_id, history = self._load_history(resume)
        content: list[dict] = [{"type": "text", "text": prompt}]
        for img in images:
            mime, b64 = _encode_image_b64(Path(img))
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "high"}})
        messages = [*history, {"role": "user", "content": content}]
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        url = self.base_url if self.base_url.endswith("/chat/completions") else f"{self.base_url}/chat/completions"
        try:
            data = self._post_with_retry(url, headers, payload)
        except Exception as exc:
            return RuntimeResult(session_id=session_id, text="", stop_reason=str(exc))

        choice = (data.get("choices") or [{}])[0]
        text = ((choice.get("message") or {}).get("content")) or ""
        if isinstance(text, list):
            text = "\n".join(part.get("text", "") for part in text if isinstance(part, dict))
        usage = data.get("usage") or {}
        prompt_details = usage.get("prompt_tokens_details") or {}
        self._record_usage(
            stage=stage,
            request_id=str(data.get("id") or f"{stage}-{uuid.uuid4().hex[:10]}"),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            cached_input_tokens=int(prompt_details.get("cached_tokens") or 0),
            cache_write_input_tokens=int(prompt_details.get("cache_write_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )
        self._save_history(session_id, [*messages, {"role": "assistant", "content": text}])
        return RuntimeResult(session_id=session_id, text=text)


class AnthropicRuntime(_BaseMultimodalRuntime):
    """Direct Anthropic Messages API runtime."""

    def invoke(self, prompt: str, *, stage: str, images=(), resume: str | None = None, read_only: bool = False) -> RuntimeResult:
        session_id, history = self._load_history(resume)
        content: list[dict] = [{"type": "text", "text": prompt}]
        for img in images:
            mime, b64 = _encode_image_b64(Path(img))
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        messages = [*history, {"role": "user", "content": content}]
        payload = {
            "model": self.model,
            "system": REVIEWER_SYSTEM_PROMPT if read_only else AUTHOR_SYSTEM_PROMPT,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": min(self.max_tokens, 8192),
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        url = self.base_url if self.base_url.endswith("/messages") else f"{self.base_url}/v1/messages"
        try:
            data = self._post_with_retry(url, headers, payload)
        except Exception as exc:
            return RuntimeResult(session_id=session_id, text="", stop_reason=str(exc))

        blocks = data.get("content") or []
        text = "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        usage = data.get("usage") or {}
        self._record_usage(
            stage=stage,
            request_id=str(data.get("id") or f"{stage}-{uuid.uuid4().hex[:10]}"),
            input_tokens=int(usage.get("input_tokens") or 0),
            cached_input_tokens=int(usage.get("cache_read_input_tokens") or 0),
            cache_write_input_tokens=int(usage.get("cache_creation_input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
        )
        self._save_history(session_id, [*messages, {"role": "assistant", "content": text}])
        return RuntimeResult(session_id=session_id, text=text)


class GeminiRuntime(_BaseMultimodalRuntime):
    """Direct Google Gemini REST API runtime."""

    def invoke(self, prompt: str, *, stage: str, images=(), resume: str | None = None, read_only: bool = False) -> RuntimeResult:
        session_id, history = self._load_history(resume)
        parts: list[dict] = [{"text": prompt}]
        for img in images:
            mime, b64 = _encode_image_b64(Path(img))
            parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        contents = [*history, {"role": "user", "parts": parts}]
        payload = {
            "contents": contents,
            "generationConfig": {"temperature": self.temperature, "maxOutputTokens": self.max_tokens},
        }
        headers = {"Content-Type": "application/json", "x-goog-api-key": self.api_key}
        url = f"{self.base_url}/v1beta/models/{self.model}:generateContent"
        try:
            data = self._post_with_retry(url, headers, payload)
        except Exception as exc:
            return RuntimeResult(session_id=session_id, text="", stop_reason=str(exc))
        candidates = data.get("candidates") or []
        resp_parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "\n".join(p.get("text", "") for p in resp_parts if isinstance(p, dict) and "text" in p)
        usage = data.get("usageMetadata") or {}
        self._record_usage(
            stage=stage,
            request_id=f"{stage}-{uuid.uuid4().hex[:10]}",
            input_tokens=int(usage.get("promptTokenCount") or 0),
            cached_input_tokens=int(usage.get("cachedContentTokenCount") or 0),
            cache_write_input_tokens=0,
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
        )
        self._save_history(session_id, [*contents, {"role": "model", "parts": [{"text": text}]}])
        return RuntimeResult(session_id=session_id, text=text)


def make_runtime_factory(
    *,
    runtime: str = "codex",
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    reasoning_effort: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 16384,
):
    """Return a ``(case_dir, scene_dir) -> Runtime`` factory compatible with ``CaseRunner``."""
    selected = (provider or runtime).lower().strip()
    if selected in ("codex", "kimi"):
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "kimi-k3.1-pro"
        effort = reasoning_effort or "high"
        return lambda case_dir, scene_dir: CodexRuntime(
            case_dir,
            scene_dir,
            model=resolved_model,
            api_key=api_key,
            base_url=base_url,
            reasoning_effort=effort,
        )
    if selected in ("claude-code", "claude_code", "claude"):
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "claude-opus-5-5"
        effort = reasoning_effort or "medium"
        return lambda case_dir, scene_dir: ClaudeCodeRuntime(
            case_dir,
            scene_dir,
            model=resolved_model,
            api_key=api_key,
            base_url=base_url,
            effort=effort,
        )
    if selected in ("openai", "openai_compatible"):
        resolved_key = api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("MOONSHOT_API_KEY") or ""
        resolved_url = base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "kimi-k3.1-pro"
        cls = OpenAICompatibleRuntime
    elif selected == "anthropic":
        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY") or ""
        resolved_url = base_url or os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "claude-opus-5-5"
        cls = AnthropicRuntime
    elif selected == "gemini":
        resolved_key = api_key or os.environ.get("GEMINI_API_KEY") or ""
        resolved_url = base_url or os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com"
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "gemini-3.1-pro-preview"
        cls = GeminiRuntime
    else:
        raise ValueError(
            f"Unsupported runtime: {selected!r} (expected codex, claude-code, openai, anthropic, or gemini)"
        )

    if not resolved_key:
        raise ValueError(
            f"Missing API key for runtime={selected!r}. Set OPENAI_API_KEY, ANTHROPIC_API_KEY, or GEMINI_API_KEY."
        )

    return lambda case_dir, scene_dir: cls(
        case_dir,
        scene_dir,
        model=resolved_model,
        api_key=resolved_key,
        base_url=resolved_url,
        temperature=temperature,
        max_tokens=max_tokens,
    )
