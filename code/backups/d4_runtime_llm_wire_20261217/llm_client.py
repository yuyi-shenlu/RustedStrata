"""Thin HTTP wrapper for DeepSeek flash function-calling pipeline.

Primary backend: requests library (pip install requests).
Fallback: stdlib http.client — guaranteed to work on bare Python.

Public API:
    call(messages, tools, user_id=None, timeout=15) → list[ToolCall]
    ToolCall = {"name": str, "args": dict, "raw_id": str | None}

Exception hierarchy:
    LLMError
        ├─ LLMTimeout
        ├─ LLMHTTPError(status, body)
        └─ LLMTransportError

DeepSeek-specific payload extras:
    thinking: {"type": "disabled"} — critical for 2-4s latency on flash
    user_id: per-daemon isolation via scheduling hint
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.parse

import config


# ---------------------------------------------------------------------------
# Exception types
# ---------------------------------------------------------------------------

class LLMError(Exception):
    """Base for every failure the LLM backend may raise."""


class LLMTimeout(LLMError):
    """The request exceeded the configured timeout."""


class LLMHTTPError(LLMError):
    """Backend responded with a non-2xx status."""

    def __init__(self, status: int, body: str = ""):
        super().__init__(f"llm_http_{status}")
        self.status = status
        self.body = body


class LLMTransportError(LLMError):
    """Lower-level network failure (DNS, connection refused, TLS handshake, etc.)."""


# ---------------------------------------------------------------------------
# Public call()
# ---------------------------------------------------------------------------

def call(
    messages: list[dict],
    tools: list[dict],
    user_id: str | None = None,
    timeout: int | None = None,
) -> list[dict]:
    """Send a chat-completions request and return parsed tool_calls.

    Args:
        messages: list of {"role": str, "content": str}
        tools:    list of OpenAI function-call tool specs (same shape as TOOLS)
        user_id:  per-daemon user-id hint for scheduling isolation
        timeout:  override config.LLM_TIMEOUT_SEC

    Returns:
        list of ToolCall dicts:
            [{"name": "build", "args": {...}, "raw_id": "call_abc123"}, ...]
        May be empty when the model returns no tool_calls.

    Raises:
        LLMTimeout, LLMHTTPError, LLMTransportError, LLMError
    """
    timeout = timeout if timeout is not None else config.LLM_TIMEOUT_SEC

    url = config.DEEPSEEK_BASE_URL
    if not url:
        raise LLMError("no_deepseek_base_url_configured")

    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": list(messages),
        "tools": list(tools),
        "tool_choice": "auto",
    }

    # DeepSeek-specific extras
    if config.LLM_THINKING_DISABLED:
        payload["thinking"] = {"type": "disabled"}
    if user_id:
        payload["user_id"] = user_id

    # Try requests first (faster, handles HTTPS cleanly), fall back to stdlib
    try:
        try:
            import requests  # type: ignore
        except ImportError:
            requests = None

        if requests is not None:
            return _call_via_requests(url, payload, timeout)
        return _call_via_http_client(url, payload, timeout)

    except (LLMTimeout, LLMHTTPError, LLMTransportError, LLMError):
        raise  # already our exceptions

    except Exception as exc:
        # Wrapper for any unexpected transport-level failure
        raise LLMTransportError(f"unexpected_transport:{type(exc).__name__}:{exc}") from exc


# ---------------------------------------------------------------------------
# requests path (preferred)
# ---------------------------------------------------------------------------

def _call_via_requests(url: str, payload: dict, timeout: int) -> list[dict]:
    import requests  # type: ignore

    headers = {
        "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    began = time.monotonic()
    try:
        resp = requests.post(
            url + "/chat/completions",
            headers=headers,
            json=payload,
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise LLMTimeout(str(exc)) from exc
    except requests.exceptions.ConnectionError as exc:
        raise LLMTransportError(str(exc)) from exc
    except requests.exceptions.RequestException as exc:
        raise LLMTransportError(str(exc)) from exc

    elapsed = time.monotonic() - began
    if elapsed >= timeout:
        raise LLMTimeout(f"elapsed_{elapsed:.2f}s_exceeded_timeout_{timeout}s")

    status = resp.status_code
    if not (200 <= status < 300):
        body_text = resp.text[:500] if resp.text else ""
        raise LLMHTTPError(status, body_text)

    try:
        data = resp.json()
    except Exception as exc:
        raise LLMError(f"bad_json_response:{exc}") from exc

    return _extract_tool_calls(data)


# ---------------------------------------------------------------------------
# http.client path (stdlib fallback)
# ---------------------------------------------------------------------------

def _call_via_http_client(url: str, payload: dict, timeout: int) -> list[dict]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise LLMError(f"invalid_base_url:{url}")

    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = (parsed.path or "") + "/chat/completions"
    if parsed.query:
        path += "?" + parsed.query

    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    if parsed.scheme == "https":
        import ssl
        ctx = ssl.create_default_context()
        conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)

    began = time.monotonic()
    try:
        conn.request("POST", path, body=body_bytes, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(2 * 1024 * 1024 + 1)
    except http.client.HTTPException as exc:
        raise LLMTransportError(str(exc)) from exc
    except OSError as exc:
        msg = str(exc).lower()
        if "timed out" in msg:
            raise LLMTimeout(str(exc)) from exc
        raise LLMTransportError(str(exc)) from exc
    finally:
        try:
            conn.close()
        except Exception:
            pass

    elapsed = time.monotonic() - began
    if elapsed >= timeout:
        raise LLMTimeout(f"elapsed_{elapsed:.2f}s_exceeded_timeout_{timeout}s")

    status = resp.status
    if not (200 <= status < 300):
        body_text = raw.decode("utf-8", errors="replace")[:500]
        raise LLMHTTPError(status, body_text)

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise LLMError(f"bad_json_response:{exc}") from exc

    return _extract_tool_calls(data)


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

def _extract_tool_calls(data: dict) -> list[dict]:
    """Pull tool_calls out of OpenAI-style response, tolerant of null content."""
    try:
        choices = data["choices"]
        msg = choices[0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        # DeepSeek sometimes returns empty choices — that's fine, return []
        if isinstance(exc, (IndexError, TypeError)):
            return []
        raise LLMError(f"malformed_response:{exc}") from exc

    tool_calls = msg.get("tool_calls")
    if not tool_calls:
        return []

    result: list[dict] = []
    for tc in tool_calls:
        fn = tc.get("function", {})
        name = fn.get("name", "")
        raw_args = fn.get("arguments", "{}")
        raw_id = tc.get("id")

        if not name:
            continue
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except json.JSONDecodeError:
            args = {}

        if not isinstance(args, dict):
            args = {}

        result.append({
            "name": name,
            "args": args,
            "raw_id": raw_id,
        })

    return result
