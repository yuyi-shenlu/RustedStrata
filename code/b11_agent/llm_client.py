"""Thin HTTP wrapper for the OpenAI-compatible function-calling pipeline.

Primary backend: requests library (pip install requests).
Fallback: stdlib http.client — guaranteed to work on bare Python.

Public API:
    call(messages, tools, user_id=None, timeout=15) → list[ToolCall]
    ToolCall = {"name": str, "args": dict, "raw_id": str | None}

Two wire protocols are supported, selected by config.LLM_WIRE (env
B11_LLM_WIRE, default "chat_completions"):

  chat_completions — POST {base}/chat/completions
      body    {model, messages, tools, tool_choice:"auto"}
      reply   choices[0].message.tool_calls[]
      extras  thinking={"type":"disabled"} — critical for 2-4s latency on flash

  responses — POST {base}/responses (OpenAI Responses API)
      body    {model, instructions, input, tools, tool_choice, reasoning}
      reply   output[] items of type "function_call"
      transport  JSON body or SSE stream ("stream": true)

Both paths return the same ToolCall shape and raise the same exception family.

Exception hierarchy:
    LLMError
        ├─ LLMTimeout
        ├─ LLMHTTPError(status, body)
        └─ LLMTransportError
"""
from __future__ import annotations

import http.client
import json
import threading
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
# Thread-local token usage telemetry
# ---------------------------------------------------------------------------
# Dual LLM daemons run as threads in the same agent process, so the "last
# call" usage snapshot must be thread-local. call() resets the accumulator on
# entry, every successful HTTP response records its usage, and the finished
# snapshot is exposed through get_last_usage() for the caller's audit/summary.

_USAGE_TLS = threading.local()
_USAGE_COUNTER_KEYS = (
    "requests",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cached_prompt_tokens",
    "reasoning_tokens",
)


def _new_usage() -> dict:
    return {k: 0 for k in _USAGE_COUNTER_KEYS}


def _begin_usage() -> None:
    _USAGE_TLS.current = _new_usage()
    _USAGE_TLS.last = None


def _finish_usage() -> None:
    cur = getattr(_USAGE_TLS, "current", None)
    if isinstance(cur, dict) and cur.get("requests", 0) > 0:
        _USAGE_TLS.last = dict(cur)
    else:
        _USAGE_TLS.last = None


def _to_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _record_usage(usage) -> None:
    """Accumulate one successful HTTP response's token usage."""
    cur = getattr(_USAGE_TLS, "current", None)
    if not isinstance(cur, dict):
        cur = _new_usage()
        _USAGE_TLS.current = cur
    cur["requests"] += 1
    if not isinstance(usage, dict):
        return
    prompt = usage.get("prompt_tokens")
    if prompt is None:
        prompt = usage.get("input_tokens")
    completion = usage.get("completion_tokens")
    if completion is None:
        completion = usage.get("output_tokens")
    prompt_i = _to_int(prompt)
    completion_i = _to_int(completion)
    total_i = usage.get("total_tokens")
    if total_i is None:
        total_i = prompt_i + completion_i
    pdetails = usage.get("prompt_tokens_details") or {}
    idetails = usage.get("input_tokens_details") or {}
    cdetails = usage.get("completion_tokens_details") or {}
    cached = usage.get("prompt_cache_hit_tokens")
    if cached is None and isinstance(pdetails, dict):
        cached = pdetails.get("cached_tokens")
    if cached is None and isinstance(idetails, dict):
        cached = idetails.get("cached_tokens")
    reasoning = cdetails.get("reasoning_tokens") if isinstance(cdetails, dict) else 0
    cur["prompt_tokens"] += prompt_i
    cur["completion_tokens"] += completion_i
    cur["total_tokens"] += _to_int(total_i)
    cur["cached_prompt_tokens"] += _to_int(cached)
    cur["reasoning_tokens"] += _to_int(reasoning)


def get_last_usage() -> dict | None:
    """Return a copy of token usage for the latest call() in this thread."""
    last = getattr(_USAGE_TLS, "last", None)
    return dict(last) if isinstance(last, dict) else None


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
    _begin_usage()
    try:
        # --- Wire protocol dispatch (env-gated, B11_LLM_WIRE) ---
        # "responses" -> OpenAI Responses API transport (see the backend section at
        # the bottom of this file). The legacy chat/completions path below is
        # untouched and remains the default.
        if getattr(config, "LLM_WIRE", "chat_completions") == "responses":
            result = _call_responses(messages, tools, user_id, timeout)
        else:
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
                import requests  # type: ignore
            except ImportError:
                requests = None

            if requests is not None:
                result = _call_via_requests(url, payload, timeout)
            else:
                result = _call_via_http_client(url, payload, timeout)
        _finish_usage()
        return result

    except (LLMTimeout, LLMHTTPError, LLMTransportError, LLMError):
        _finish_usage()
        raise  # already our exceptions

    except Exception as exc:
        _finish_usage()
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

    _record_usage(data.get("usage"))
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

    _record_usage(data.get("usage"))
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


# ---------------------------------------------------------------------------
# OpenAI Responses API backend (B11_LLM_WIRE=responses)
# ---------------------------------------------------------------------------
#
# Some gateways (e.g. Codex-oriented relays) expose ONLY the Responses API and
# may additionally require stream=true. All wire differences are absorbed here
# so the rest of B11 (agent.py / strategy.py / prompt.py) stays protocol-blind:
#
#   request  : {model, messages, tools[].function.*}
#              -> {model, instructions, input[], tools[].{name,parameters}}
#   response : choices[0].message.tool_calls[]
#              -> output[] items with type == "function_call"
#   transport: single JSON body or SSE stream ("data:" lines)
#
# The public contract of call() is unchanged: it still returns a list of
# {"name", "args", "raw_id"} dicts and raises the same exception family.


def _responses_tools(tools: list[dict]) -> list[dict]:
    """Chat Completions tool specs -> Responses API flat function tool specs."""
    out: list[dict] = []
    for t in tools or []:
        fn = t.get("function") if isinstance(t, dict) else None
        if not isinstance(fn, dict):
            continue
        out.append({
            "type": "function",
            "name": fn.get("name", ""),
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
        })
    return out


def _responses_payload(messages: list[dict], tools: list[dict],
                       user_id: str | None) -> dict:
    """B11 messages/tools -> Responses API request payload."""
    instructions: list[str] = []
    inputs: list[dict] = []
    for m in messages or []:
        role = (m or {}).get("role")
        content = (m or {}).get("content")
        if not isinstance(content, str):
            content = "" if content is None else json.dumps(content, ensure_ascii=False)
        if role == "system":
            instructions.append(content)
        elif role == "assistant":
            inputs.append({"role": "assistant",
                           "content": [{"type": "output_text", "text": content}]})
        elif role == "tool":
            inputs.append({"type": "function_call_output",
                           "call_id": (m or {}).get("tool_call_id", ""),
                           "output": content})
        else:
            inputs.append({"role": "user",
                           "content": [{"type": "input_text", "text": content}]})
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "instructions": "\n\n".join(instructions),
        "input": inputs,
        "tools": _responses_tools(tools),
        "tool_choice": "auto",
    }
    # NOTE: the "stream" flag must travel in the request BODY — some gateways
    # (Codex-oriented relays) reject non-streaming requests with HTTP 400
    # {"code":"stream_required"} even when the HTTP transfer is chunked.
    if getattr(config, "LLM_RESPONSES_STREAM", True):
        payload["stream"] = True
    effort = getattr(config, "LLM_RESPONSES_EFFORT", "")
    if effort:
        payload["reasoning"] = {"effort": effort}
    if user_id:
        payload["user_id"] = user_id
    return payload


def _tool_calls_from_responses(items) -> list[dict]:
    """Responses output[] function_call items -> B11 ToolCall dicts."""
    result: list[dict] = []
    for it in items or []:
        if not isinstance(it, dict) or it.get("type") != "function_call":
            continue
        name = it.get("name") or ""
        if not name:
            continue
        raw_args = it.get("arguments", "{}")
        if isinstance(raw_args, str):
            args = _json_loads_relaxed(raw_args)
            if not isinstance(args, dict):
                args = {}
        else:
            args = raw_args if isinstance(raw_args, dict) else {}
        if not isinstance(args, dict):
            args = {}
        result.append({
            "name": name,
            "args": args,
            "raw_id": it.get("call_id") or it.get("id"),
        })
    return result


def _escape_newlines_in_strings(text: str) -> str:
    """Escape bare newlines that appear *inside* JSON string literals.

    Some gateways (the openminds.one relay) emit the JSON payload of a single
    SSE ``data:`` field with raw newlines inside string values instead of the
    ``\\n`` escape.  Such a payload is invalid JSON and breaks strict
    parsing.  This helper rewrites only the newlines that sit inside a string
    literal; structural whitespace is left untouched (JSON allows newlines
    between tokens).
    """
    out: list[str] = []
    in_str = False
    esc = False
    for ch in text:
        if not in_str:
            out.append(ch)
            if ch == '"':
                in_str = True
            continue
        if esc:
            esc = False
            out.append(ch)
            continue
        if ch == "\\":
            esc = True
            out.append(ch)
            continue
        if ch == '"':
            in_str = False
            out.append(ch)
            continue
        if ch == "\n":
            out.append("\\n")
            continue
        out.append(ch)
    return "".join(out)


def _json_loads_relaxed(text: str):
    """json.loads with one relaxation pass for in-string bare newlines."""
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    try:
        return json.loads(_escape_newlines_in_strings(text))
    except (ValueError, TypeError):
        return None


def _sse_event_blocks(lines) -> list[tuple[str | None, bytes]]:
    """Group SSE lines into (event_name, data_bytes) blocks.

    Standard SSE framing is ``event:`` / ``data:`` / comment (``:``) / blank
    lines; everything else is ignored.  The openminds.one relay however
    writes the JSON payload of a ``data:`` field with raw newlines inside
    string values, which splits one logical field into ``data: <partial>``
    followed by bare continuation lines.  Re-joining those bare lines with
    the ``data:`` part restores the original payload.

    The join happens on **bytes**: the relay also splits chunks at arbitrary
    byte offsets, so a multi-byte UTF-8 character can straddle a line
    boundary.  Decoding each line separately (as iter_lines(decode_unicode)
    does) corrupts such characters; decoding only after the byte-level join
    keeps them intact.

    Multiple ``data:`` fields of the same event are joined with b"\\n" (SSE
    semantics); bare continuation lines are joined the same way, preserving
    the original byte offsets of the payload.
    """
    blocks: list[tuple[str | None, bytes]] = []
    cur_event: str | None = None
    cur_parts: list[bytes] = []

    def _flush():
        if cur_parts:
            blocks.append((cur_event, b"\n".join(cur_parts)))
            cur_parts.clear()

    for raw in lines:
        if raw is None:
            continue
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "replace")
        elif not isinstance(raw, (bytes, bytearray)):
            continue
        line = bytes(raw).rstrip(b"\r")
        if not line.strip():
            continue
        if line.startswith(b":"):
            continue
        if line.startswith(b"event:"):
            _flush()
            cur_event = line[len(b"event:"):].decode("utf-8", "replace").strip()
            continue
        if line.startswith(b"data:"):
            # Every `data:` line starts its own payload.  Bare continuation
            # lines that follow extend it (see the docstring).  Keeping one
            # payload per data line (instead of merging consecutive data
            # fields) is what makes a trailing `data: [DONE]` harmless.
            _flush()
            cur_parts = [line[len(b"data:"):].lstrip()]
            continue
        # Bare continuation line -> belongs to the current data field.
        if cur_parts:
            cur_parts.append(line)
    _flush()
    return blocks


def _responses_stream_events(lines) -> tuple[list[dict], dict | None]:
    """Parse SSE lines -> (function_call items, completed response object).

    Tolerances (see _sse_event_blocks / _json_loads_relaxed):
      * bare continuation lines after a ``data:`` field are re-joined;
      * a payload broken by in-string bare newlines is re-parsed;
      * when ``response.output_item.done`` is missing, the function_call is
        rebuilt from ``response.output_item.added`` +
        ``response.function_call_arguments.done`` (or the accumulated deltas).
    """
    calls: list[dict] = []
    completed = None
    added_items: dict[str, dict] = {}
    args_done: dict[str, str] = {}
    args_deltas: dict[str, list[str]] = {}

    for event_name, data_bytes in _sse_event_blocks(lines):
        if not data_bytes or data_bytes.strip() == b"[DONE]":
            continue
        text = data_bytes.decode("utf-8", "replace")
        if not text.strip() or text.strip() == "[DONE]":
            continue
        ev = _json_loads_relaxed(text)
        if not isinstance(ev, dict):
            continue
        et = ev.get("type") or event_name or ""
        if et == "response.output_item.done":
            item = ev.get("item")
            if isinstance(item, dict) and item.get("type") == "function_call":
                calls.append(item)
        elif et == "response.completed":
            resp_obj = ev.get("response")
            completed = resp_obj if isinstance(resp_obj, dict) else ev
        elif et in ("response.failed", "response.incomplete", "error"):
            err = ev.get("error") if isinstance(ev.get("error"), dict) else {}
            msg = err.get("message") or json.dumps(ev, ensure_ascii=False)[:300]
            raise LLMError(f"responses_{et}:{msg}")
        elif et == "response.output_item.added":
            item = ev.get("item")
            if isinstance(item, dict) and item.get("type") == "function_call":
                key = str(item.get("id") or item.get("call_id") or "")
                if key:
                    added_items[key] = item
        elif et == "response.function_call_arguments.done":
            key = str(ev.get("item_id") or "")
            args = ev.get("arguments")
            if key and isinstance(args, str):
                args_done[key] = args
        elif et == "response.function_call_arguments.delta":
            key = str(ev.get("item_id") or "")
            delta = ev.get("delta")
            if key and isinstance(delta, str):
                args_deltas.setdefault(key, []).append(delta)

    # Fallback: rebuild the function_call item when output_item.done is absent.
    if not calls and added_items:
        for key, item in added_items.items():
            merged = dict(item)
            if key in args_done:
                merged["arguments"] = args_done[key]
            elif args_deltas.get(key):
                merged["arguments"] = "".join(args_deltas[key])
            if merged.get("arguments"):
                calls.append(merged)

    return calls, completed


def _responses_post(url: str, payload: dict, timeout: int) -> list[dict]:
    """One Responses-API request -> raw ``output[]`` items (function_call dicts).

    Raises the LLM* family on transport / status / parse failures.  The raw
    items (not the parsed ToolCall dicts) are returned because the tool-call
    continuation needs ``call_id`` / ``name`` / ``arguments`` verbatim.
    """
    import requests  # type: ignore

    headers = {
        "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    endpoint = url.rstrip("/") + "/responses"
    began = time.monotonic()
    calls: list = []
    completed = None
    try:
        if getattr(config, "LLM_RESPONSES_STREAM", True):
            headers["Accept"] = "text/event-stream"
            with requests.post(endpoint, headers=headers, json=payload,
                               timeout=timeout, stream=True) as resp:
                if not (200 <= resp.status_code < 300):
                    body_text = resp.text[:500] if resp.text else ""
                    raise LLMHTTPError(resp.status_code, body_text)
                calls, completed = _responses_stream_events(
                    resp.iter_lines(decode_unicode=False))
        else:
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
            if not (200 <= resp.status_code < 300):
                body_text = resp.text[:500] if resp.text else ""
                raise LLMHTTPError(resp.status_code, body_text)
            try:
                data = resp.json()
            except Exception as exc:
                raise LLMError(f"bad_json_response:{exc}") from exc
            calls = data.get("output") or []
            completed = data
    except LLMError:
        raise
    except requests.exceptions.Timeout as exc:
        raise LLMTimeout(str(exc)) from exc
    except requests.exceptions.ConnectionError as exc:
        raise LLMTransportError(str(exc)) from exc
    except requests.exceptions.RequestException as exc:
        raise LLMTransportError(str(exc)) from exc

    elapsed = time.monotonic() - began
    if elapsed >= timeout:
        raise LLMTimeout(f"elapsed_{elapsed:.2f}s_exceeded_timeout_{timeout}s")

    if not calls and completed:
        calls = completed.get("output") or []
    if isinstance(completed, dict):
        _record_usage(completed.get("usage"))
    return calls


def _call_responses_via_requests(url: str, payload: dict, timeout: int) -> list[dict]:
    """Single-shot Responses request (kept for compatibility / probes)."""
    return _tool_calls_from_responses(_responses_post(url, payload, timeout))


def _responses_post_http(url: str, payload: dict, timeout: int) -> list[dict]:
    """stdlib http.client fallback -> raw ``output[]`` items."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise LLMError(f"invalid_base_url:{url}")

    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = (parsed.path or "") + "/responses"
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
    raw_lines = []
    try:
        conn.request("POST", path, body=body_bytes, headers=headers)
        resp = conn.getresponse()
        if not (200 <= resp.status < 300):
            body = resp.read(2048).decode("utf-8", errors="replace")
            raise LLMHTTPError(resp.status, body[:500])
        raw = resp.read()
    except LLMError:
        raise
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

    text = raw.decode("utf-8", errors="replace")
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except (ValueError, TypeError) as exc:
            raise LLMError(f"bad_json_response:{exc}") from exc
        calls = data.get("output") or []
        completed = data
    else:
        # Byte-level split: the relay may break a JSON payload at arbitrary
        # byte offsets (even mid-UTF-8-character), so the lines are joined
        # again as bytes before decoding — see _sse_event_blocks.
        raw_lines = raw.split(b"\n")
        calls, completed = _responses_stream_events(raw_lines)
    if not calls and completed:
        calls = completed.get("output") or []
    if isinstance(completed, dict):
        _record_usage(completed.get("usage"))
    return calls


def _call_responses_via_http_client(url: str, payload: dict, timeout: int) -> list[dict]:
    """Single-shot stdlib Responses request (kept for compatibility)."""
    return _tool_calls_from_responses(_responses_post_http(url, payload, timeout))


# ---------------------------------------------------------------------------
# Tool-call continuation (Codex-style single-call relays)
# ---------------------------------------------------------------------------

# Tool calls that are bookkeeping only — they do not change the battlefield.
# The continuation loop keeps going while the model produced only those.
_META_ONLY_TOOLS = frozenset({"select_skill", "note", "query", "expand"})


def _tool_loop_rounds() -> int:
    try:
        return max(1, int(getattr(config, "LLM_TOOL_LOOP_ROUNDS", 5)))
    except (TypeError, ValueError):
        return 5


def _max_actions_per_cycle() -> int:
    """本周期最多接受的动作调用数（select_skill/note/query/expand 不计入）。"""
    try:
        return max(1, int(getattr(config, "LLM_MAX_ACTIONS_PER_CYCLE", 4)))
    except (TypeError, ValueError):
        return 4


def _continuation_mode() -> str:
    """续轮模式：``two_step``（默认）或 ``serial``（串行 function_call_output 回灌）。"""
    mode = str(getattr(config, "LLM_CONTINUATION_MODE", "two_step") or "two_step").lower()
    return "serial" if mode in ("serial", "0", "false", "no") else "two_step"


def _continuation_payload(base: dict, items: list[dict], skill_id: str = "") -> dict:
    """Build the next request of the CLASSIC tool-call continuation.

    Used only by the ``serial`` rollback mode: every round feeds the previous
    function_calls back with ``function_call_output`` acknowledgements, exactly
    like an agent harness would, and the model continues with the next call.
    The tool list is left untouched and every call (including ``select_skill``)
    is replayed — that is what makes it a *continuation*, which the relay
    answers with a single call per response.

    (The two-step default mode deliberately does NOT use this function: a
    request without ``select_skill`` in its tool list and without replayed
    tool outputs is a *fresh* request, and the relay then answers with several
    calls at once — measured 3 calls in 6/6 samples.)
    """
    follow: list[dict] = []
    for it in items or []:
        if not isinstance(it, dict) or it.get("type") != "function_call":
            continue
        call_id = it.get("call_id") or it.get("id") or ""
        if not call_id:
            continue
        args = it.get("arguments")
        if not isinstance(args, str):
            args = json.dumps(args if isinstance(args, dict) else {}, ensure_ascii=False)
        follow.append({
            "type": "function_call",
            "call_id": call_id,
            "name": it.get("name") or "",
            "arguments": args,
        })
        follow.append({
            "type": "function_call_output",
            "call_id": call_id,
            "output": json.dumps(
                {"accepted": True, "tool": it.get("name") or ""}, ensure_ascii=False),
        })
    note = ("（协议提示：本周期技能已选定%s；请直接给出动作调用，不要再次选择技能；"
            "若本周期没有更多动作则停止。）" % (f"为 {skill_id}" if skill_id else ""))
    inputs = list(base.get("input") or []) + follow
    inputs.append({"role": "user",
                   "content": [{"type": "input_text", "text": note}]})
    payload = {
        "model": base.get("model"),
        "instructions": base.get("instructions", ""),
        "input": inputs,
        "tools": list(base.get("tools") or []),
        "tool_choice": "auto",
    }
    if base.get("stream"):
        payload["stream"] = True
    if base.get("reasoning"):
        payload["reasoning"] = base["reasoning"]
    if base.get("user_id"):
        payload["user_id"] = base["user_id"]
    return payload


def _action_instructions(base_instructions: str) -> str:
    """Round-2 instructions: the action-request variant of the system prompt.

    Measured on the real relay with the real menus (B1-M0‴ V0/V1/V2 variant
    experiment, 4 snapshots x 2 reps x 3 variants, 24 samples):

      V0  production wording (full system prompt)            -> 1,1,1,1,1,1,1,1
      V1  two select_skill sentences reworded                 -> 4,4,1,1,1,1,1,1
      V2  round-2 protocol section + "one per object" hint   -> 4,4,4,1,1,1,1,4

    ⇒ the "select_skill first" wording in the Skill protocol makes the model
    spend its single call slot on the meta tool and answer with exactly ONE
    action; a round-2 protocol that states the skill is already chosen and
    asks for one call per distinct object lifts the >=3-actions rate from
    0/8 to 4/8.

    This is transport-layer only (how the actions are asked for).  The
    strategic content of the actions still comes from the Skills.
    """
    if base_instructions:
        # Keep the original "## 硬边界" section verbatim when present: it is
        # the single source of the structural boundaries and must not drift.
        # Its trailing "## 输出格式" section is dropped: it tells the model to
        # emit select_skill first, which is exactly what round 2 must not do.
        marker = "## 硬边界"
        idx = base_instructions.find(marker)
        if idx >= 0:
            boundary = base_instructions[idx:]
            cut = boundary.find("## 输出格式")
            if cut >= 0:
                boundary = boundary[:cut].rstrip()
        else:
            boundary = ""
    else:
        boundary = ""
    head = (
        "## 本轮协议\n"
        "1. 技能已选定，不要调用 select_skill。\n"
        "2. 只输出动作 tool_calls，不要自然语言。\n"
        "3. 本轮请给出多个互不相同的动作调用；针对尽可能多的**不同对象**各给一条"
        "（不同的建筑 / 不同的工厂 / 不同的目标），不要只给一条就停。\n"
        "4. 动作内容按所选 Skill 的规则决定（Skill 规则已在上下文里）。\n"
    )
    tail = "\n## 输出格式\n只返回 tool_calls。"
    return head + ("\n" + boundary if boundary else "") + tail


def _action_payload(base: dict, skill_id: str, want: int,
                    done: list[tuple[str, str]]) -> dict:
    """Build the request that asks for the ACTION calls of this cycle.

    Measured relay behaviour (B1-M0‴ probes v3/v4/v9, all on the real relay):

    * a request whose tool list CONTAINS ``select_skill`` gets exactly ONE
      function_call back — the Codex-style relay spends its single call slot
      on the meta tool (X1: 6/6 samples → 1 call, always ``select_skill``);
    * a request whose tool list does NOT contain ``select_skill`` gets SEVERAL
      function_calls back in one response (X2: 6/6 → 3 calls; X3: 4/4 → 3);
    * a request that replays ``function_call_output`` history is a
      *continuation* and again yields exactly ONE call (X4: 4/4 → 1).

    ⇒ The skill choice and the action calls must be asked for in two separate
    requests, and the action request must NOT replay tool outputs.  The
    already-produced actions are handed back as plain text instead, which
    keeps the request "fresh" (X3) while still letting the model avoid
    repeating itself.

    This is transport-layer only: the strategic content of the actions still
    comes from the Skills (the skill id is passed in as context).

    Round-2 wording (measured, B1-M0‴ V0/V1/V2, 24 samples on the real relay
    with the real menus):

      V0  full system prompt as instructions                 -> 1,1,1,1,1,1,1,1
      V1  two select_skill sentences reworded                -> 4,4,1,1,1,1,1,1
      V2  round-2 protocol + "one call per object" hint      -> 4,4,4,1,1,1,1,4

    ⇒ the "优先先发 select_skill" wording of the Skill protocol makes the
    model spend its single call slot on the meta tool.  Round 2 therefore
    uses ``_action_instructions()`` (protocol section + the verbatim 硬边界
    section) instead of the full system prompt.
    """
    done_text = ("\n".join("- %s %s" % (n, (a or "")[:120]) for n, a in done)
                 or "（无）")
    note = (
        "【协议提示 · 本周期技能已选定为 %s】\n"
        "【本周期已提交的动作（请避开，不要重复）】\n%s\n"
        "【现在请给出 %d 个互不相同的动作调用】\n"
        "- 必须是 %d 个**不同**的动作调用（例如：不同的单位类型 / 不同的建筑 / 不同的目标）；\n"
        "- 不要调用 select_skill（技能已选定）；\n"
        "- 针对尽可能多的**不同对象**各给一条"
        "（不同的建筑 / 不同的工厂 / 不同的目标），不要只给一条就停；\n"
        "- 若确实没有更多可执行的动作，就只给出一个动作调用即可。"
        % (skill_id or "?", done_text, want, want))
    inputs = list(base.get("input") or [])
    inputs.append({"role": "user",
                   "content": [{"type": "input_text", "text": note}]})
    payload = {
        "model": base.get("model"),
        "instructions": _action_instructions(base.get("instructions", "")),
        "input": inputs,
        "tools": [t for t in (base.get("tools") or [])
                  if not (isinstance(t, dict) and t.get("name") == "select_skill")],
        "tool_choice": "auto",
    }
    if base.get("stream"):
        payload["stream"] = True
    if base.get("reasoning"):
        payload["reasoning"] = base["reasoning"]
    if base.get("user_id"):
        payload["user_id"] = base["user_id"]
    return payload


def _call_responses(messages: list[dict], tools: list[dict],
                    user_id: str | None, timeout: int) -> list[dict]:
    """Responses API transport entry point (same contract as call()).

    The relay is Codex-style: it answers with AT MOST ONE function_call per
    response as long as ``select_skill`` is among the offered tools, and a
    request that replays ``function_call_output`` history is treated as a
    continuation (also one call).  Measured on the real relay (B1-M0‴ v9):
    X1 (tool list contains select_skill) → 1 call, 6/6;
    X2 (tool list without select_skill) → 3 calls, 6/6;
    X4 (replays function_call_output) → 1 call, 4/4.

    So one game cycle is served in TWO requests:

    1. the normal request (with ``select_skill``) picks the skill;
    2. a second request WITHOUT ``select_skill`` asks for several distinct
       action calls at once, with the already-produced actions handed back as
       plain text (a fresh request ⇒ several calls are allowed).

    ``serial`` (the classic function_call_output continuation) is kept as a
    rollback mode.  Duplicates (same name + arguments) are removed.
    """
    url = config.DEEPSEEK_BASE_URL
    if not url:
        raise LLMError("no_deepseek_base_url_configured")
    payload = _responses_payload(messages, tools, user_id)
    try:
        import requests  # type: ignore
    except ImportError:
        requests = None
    post = _responses_post if requests is not None else _responses_post_http

    rounds = _tool_loop_rounds()
    max_actions = _max_actions_per_cycle()
    mode = _continuation_mode()
    deadline = time.monotonic() + timeout
    collected: list[dict] = []
    history_items: list[dict] = []
    skill_id = ""

    # ---- Round 1: skill selection (+ possibly an action already) ----
    remaining = deadline - time.monotonic()
    if remaining <= 3:
        return []
    items = post(url, payload, int(remaining))
    tcs = _tool_calls_from_responses(items)
    if not tcs:
        return []
    collected.extend(tcs)
    history_items.extend([it for it in items
                          if isinstance(it, dict) and it.get("type") == "function_call"])
    for tc in collected:
        if tc.get("name") == "select_skill":
            skill_id = str((tc.get("args") or {}).get("skill_id") or "")
            if skill_id:
                break

    n_actions = sum(1 for tc in collected
                    if tc.get("name") not in _META_ONLY_TOOLS)
    if mode == "serial":
        _serial_continue(collected, payload, post, url, history_items,
                         skill_id, rounds, max_actions, deadline)
        return _dedupe_responses(collected)
    if n_actions >= max_actions:
        return _dedupe_responses(collected)

    # ---- Round 2+: ask for the remaining action calls in ONE request ----
    done: list[tuple[str, str]] = []
    for tc in collected:
        if tc.get("name") not in _META_ONLY_TOOLS:
            done.append((tc.get("name") or "", json.dumps(tc.get("args") or {},
                                                           ensure_ascii=False)))
    want = max_actions - n_actions
    for rnd in range(2, rounds + 1):
        if n_actions >= max_actions:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 3:
            break
        req = _action_payload(payload, skill_id, want, done)
        try:
            items2 = post(url, req, int(remaining))
        except Exception:
            break
        tcs2 = _tool_calls_from_responses(items2)
        if not tcs2:
            break
        new = 0
        for tc in tcs2:
            if tc.get("name") in _META_ONLY_TOOLS:
                continue
            if n_actions + new >= max_actions:
                break          # 预算已满 → 不再收
            collected.append(tc)
            done.append((tc.get("name") or "", json.dumps(tc.get("args") or {},
                                                         ensure_ascii=False)))
            new += 1
        if new == 0:
            break
        n_actions += new
        want = max_actions - n_actions
        if want <= 0:
            break

    return _dedupe_responses(collected)


def _serial_continue(collected: list[dict], base: dict, post, url: str,
                     history_items: list[dict], skill_id: str, rounds: int,
                     max_actions: int, deadline: float) -> None:
    """Serial tool-call continuation (rollback path).  Extends ``collected``."""
    n_actions_prev = sum(1 for tc in collected
                          if tc.get("name") not in _META_ONLY_TOOLS)
    for rnd in range(2, rounds + 1):
        n_actions = sum(1 for tc in collected
                        if tc.get("name") not in _META_ONLY_TOOLS)
        if n_actions >= max_actions:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 3:
            return
        req = _continuation_payload(base, history_items, skill_id)
        try:
            items = post(url, req, int(remaining))
        except Exception:
            return
        tcs = _tool_calls_from_responses(items)
        if not tcs:
            return
        # 技能已定 → 后续轮不再收 select_skill（否则它会反复重选，白费一轮）
        tcs = [tc for tc in tcs
               if not (tc.get("name") == "select_skill" and skill_id)]
        if not tcs:
            return
        collected.extend(tcs)
        history_items.extend([it for it in items
                              if isinstance(it, dict) and it.get("type") == "function_call"])
        sig = [(tc.get("name"), json.dumps(tc.get("args"), sort_keys=True,
                                           ensure_ascii=False)) for tc in collected]
        if len(sig) != len(set(sig)):
            return
        n_actions = sum(1 for tc in collected
                        if tc.get("name") not in _META_ONLY_TOOLS)
        if n_actions > 0 and n_actions == n_actions_prev:
            return   # 本轮没有新动作 → 模型没有更多计划
        n_actions_prev = n_actions


def _dedupe_responses(collected: list[dict]) -> list[dict]:
    """Deduplicate the collected tool calls (name + arguments)."""
    out: list[dict] = []
    seen: set[tuple] = set()
    for tc in collected:
        key = (tc.get("name"), json.dumps(tc.get("args"), sort_keys=True,
                                             ensure_ascii=False))
        if key in seen:
            continue
        seen.add(key)
        out.append(tc)
    return out
