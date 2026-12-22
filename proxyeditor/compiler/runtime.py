"""Standard multimodal LLM runtime backends for the Edit-Local Proxy Compiler.

Supports OpenAI-compatible Chat Completions (e.g., Kimi K3.1 Pro, OpenAI, OpenRouter,
SGLang/vLLM), Anthropic Messages (e.g., Claude Opus 5.5), and Google Gemini REST APIs
strictly via standard environment variables.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from decimal import Decimal
import json
import os
from pathlib import Path
import time
import uuid

import requests

RETRYABLE_HTTP = {408, 409, 425, 429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = (20, 300)
MAX_RETRIES = 4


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


class _BaseMultimodalRuntime:
    """Base multi-turn stateful runtime with local session persistence and usage metering."""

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
        new_id = session_id or uuid.uuid4().hex[:16]
        return new_id, []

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
            input_tokens,
            cached_input_tokens,
            cache_write_input_tokens,
            output_tokens,
            self.pricing,
        )
        row = {
            "request_id": request_id,
            "stage": stage,
            "model": self.model,
            "input_tokens": int(input_tokens),
            "cached_input_tokens": int(cached_input_tokens),
            "cache_write_input_tokens": int(cache_write_input_tokens),
            "output_tokens": int(output_tokens),
            "usd": str(usd),
        }
        usage_path = self.case_dir / "usage.jsonl"
        with usage_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _post_with_retry(self, url: str, headers: dict, payload: dict) -> dict:
        last_error = None
        for attempt in range(MAX_RETRIES):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in RETRYABLE_HTTP and attempt + 1 < MAX_RETRIES:
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if (retry_after and retry_after.isdigit()) else 2.0 ** (attempt + 1)
                    time.sleep(min(delay, 60.0))
                    continue
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:400]}")
            except requests.RequestException as exc:
                last_error = exc
                if attempt + 1 < MAX_RETRIES:
                    time.sleep(2.0 ** (attempt + 1))
                    continue
                raise RuntimeError(f"Request failed: {exc}") from exc
        raise RuntimeError(f"Exhausted retries: {last_error}")

    def invoke(
        self,
        prompt: str,
        *,
        stage: str,
        images: list[Path] | tuple[Path, ...] = (),
        resume: str | None = None,
        read_only: bool = False,
    ) -> RuntimeResult:
        raise NotImplementedError


class OpenAICompatibleRuntime(_BaseMultimodalRuntime):
    """OpenAI-compatible `/chat/completions` runtime (Kimi K3.1 Pro, OpenAI, vLLM/SGLang, OpenRouter)."""

    def invoke(self, prompt, *, stage, images=(), resume=None, read_only=False) -> RuntimeResult:
        session_id, history = self._load_history(resume)
        content: list[dict] = [{"type": "text", "text": prompt}]
        for img in images:
            mime, b64 = _encode_image_b64(Path(img))
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        messages = [*history, {"role": "user", "content": content}]
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            data = self._post_with_retry(f"{self.base_url}/chat/completions", headers, payload)
        except Exception as exc:
            return RuntimeResult(session_id=session_id, text="", stop_reason=str(exc))
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = message.get("content") or ""
        if isinstance(text, list):
            text = "\n".join(part.get("text", "") for part in text if isinstance(part, dict))
        usage = data.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        self._record_usage(
            stage=stage,
            request_id=data.get("id") or f"{stage}-{uuid.uuid4().hex[:10]}",
            input_tokens=int(usage.get("prompt_tokens") or 0),
            cached_input_tokens=int(details.get("cached_tokens") or usage.get("cached_tokens") or 0),
            cache_write_input_tokens=0,
            output_tokens=int(usage.get("completion_tokens") or 0),
        )
        updated = [*messages, {"role": "assistant", "content": text}]
        self._save_history(session_id, updated)
        return RuntimeResult(session_id=session_id, text=text)


class AnthropicRuntime(_BaseMultimodalRuntime):
    """Anthropic `/v1/messages` runtime (e.g., Claude Opus 5.5)."""

    def invoke(self, prompt, *, stage, images=(), resume=None, read_only=False) -> RuntimeResult:
        session_id, history = self._load_history(resume)
        content: list[dict] = [{"type": "text", "text": prompt}]
        for img in images:
            mime, b64 = _encode_image_b64(Path(img))
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": b64},
                }
            )
        messages = [*history, {"role": "user", "content": content}]
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        endpoint = f"{self.base_url}/messages" if self.base_url.endswith("/v1") else f"{self.base_url}/v1/messages"
        try:
            data = self._post_with_retry(endpoint, headers, payload)
        except Exception as exc:
            return RuntimeResult(session_id=session_id, text="", stop_reason=str(exc))
        blocks = data.get("content") or []
        text = "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        usage = data.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        cache_read = int(usage.get("cache_read_input_tokens") or 0)
        cache_write = int(usage.get("cache_creation_input_tokens") or 0)
        self._record_usage(
            stage=stage,
            request_id=data.get("id") or f"{stage}-{uuid.uuid4().hex[:10]}",
            input_tokens=in_tok + cache_read + cache_write,
            cached_input_tokens=cache_read,
            cache_write_input_tokens=cache_write,
            output_tokens=int(usage.get("output_tokens") or 0),
        )
        updated = [*messages, {"role": "assistant", "content": [{"type": "text", "text": text}]}]
        self._save_history(session_id, updated)
        return RuntimeResult(session_id=session_id, text=text)


class GeminiRuntime(_BaseMultimodalRuntime):
    """Google Gemini `generateContent` REST API runtime."""

    def invoke(self, prompt, *, stage, images=(), resume=None, read_only=False) -> RuntimeResult:
        session_id, history = self._load_history(resume)
        parts: list[dict] = [{"text": prompt}]
        for img in images:
            mime, b64 = _encode_image_b64(Path(img))
            parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        contents = [*history, {"role": "user", "parts": parts}]
        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_tokens,
            },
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
        updated = [*contents, {"role": "model", "parts": [{"text": text}]}]
        self._save_history(session_id, updated)
        return RuntimeResult(session_id=session_id, text=text)


def make_runtime_factory(
    *,
    provider: str = "openai",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 16384,
):
    """Return a `(case_dir, scene_dir) -> Runtime` factory compatible with `CaseRunner`."""
    provider = provider.lower().strip()
    if provider in ("openai", "kimi", "openai_compatible"):
        resolved_key = api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("MOONSHOT_API_KEY") or ""
        resolved_url = base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "kimi-k3.1-pro"
        cls = OpenAICompatibleRuntime
    elif provider in ("anthropic", "claude"):
        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY") or ""
        resolved_url = base_url or os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "claude-opus-5-5"
        cls = AnthropicRuntime
    elif provider == "gemini":
        resolved_key = api_key or os.environ.get("GEMINI_API_KEY") or ""
        resolved_url = base_url or os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com"
        resolved_model = model or os.environ.get("PROXYEDITOR_STAGE1_MODEL") or "gemini-3.1-pro-preview"
        cls = GeminiRuntime
    else:
        raise ValueError(f"Unsupported provider: {provider!r} (expected openai, anthropic, or gemini)")

    if not resolved_key:
        raise ValueError(
            f"Missing API key for provider={provider!r}. Set OPENAI_API_KEY, ANTHROPIC_API_KEY, or GEMINI_API_KEY."
        )

    def factory(case_dir: Path, scene_dir: Path):
        return cls(
            case_dir,
            scene_dir,
            model=resolved_model,
            api_key=resolved_key,
            base_url=resolved_url,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    return factory
