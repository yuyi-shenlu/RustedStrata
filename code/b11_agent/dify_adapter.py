"""Dify decision adapter for the B11 *hybrid* branch (rule + LLM orchestration).

This is a NEW file that lives only in /root/rw/b11_hybrid_dify/code/b11_agent/.
It is NOT part of the pure-llm-skill mainline (b09_probe/sdk/b11_agent/).

Responsibilities (ARCH-20261214-001 §4/§5):
  * DecisionRequestBuilder : normalize daemon context -> DecisionRequest JSON
  * DecisionResponseAdapter: parse Dify / MCP result -> llm_client.call() shape
                             with strict 4-state status classification.

Hard rules derived from IMP-20261214-001 P3 (verified on 2026-12-14):
  1. NEVER trust MCP `isError` — it is false for success, empty decision AND
     upstream errors (the workflow swallows invalid input).
  2. ALWAYS parse the text content as JSON and schema-check it.
  3. `{}` / missing tool_calls / bad JSON must NOT be reported as success.
  4. Keep a Workflow API back-channel: when the MCP result is empty/invalid,
     re-check via POST /v1/workflows/run to distinguish `empty_decision`
     (HTTP 200, empty tool_calls) from `upstream_error` (HTTP 400/500 with a
     structured `code`/`message`).

No credential is stored here. The Workflow API key is read from the
environment at call time (DIFY_WORKFLOW_API_KEY) and never logged.

Public API:
    build_request(**fields) -> dict                # DecisionRequest
    classify_mcp_result(result, *, api_probe=None) -> dict  # DecisionResponse
    classify_workflow_api(http_status, body) -> dict        # DecisionResponse
    to_tool_calls(response) -> list[dict]          # [{name,args,raw_id}] or raise
    call_workflow_api(request, api_key, base_url, timeout=30) -> dict

Exception types mirror llm_client so agent.py's existing try/except keeps
working: LLMError / LLMTimeout / LLMHTTPError / LLMTransportError.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

SCHEMA_VERSION = "1.0"

VALID_STATUS = ("ok", "empty_decision", "invalid_output", "upstream_error")


# ---------------------------------------------------------------------------
# Exceptions (kept import-compatible with llm_client)
# ---------------------------------------------------------------------------
class LLMError(Exception):
    """Base failure; agent.py catches this last."""


class LLMTimeout(LLMError):
    pass


class LLMHTTPError(LLMError):
    def __init__(self, status: int, body: str = ""):
        super().__init__(f"llm_http_{status}")
        self.status = status
        self.body = body


class LLMTransportError(LLMError):
    pass


# ---------------------------------------------------------------------------
# DecisionRequestBuilder
# ---------------------------------------------------------------------------
def build_request(
    *,
    request_id: str,
    mode: str,
    frame: int,
    game_time_ms: int,
    player_id: str,
    world_epoch: str,
    profile: dict,
    candidates: list,
    current_skill: str,
    skill_bundle: dict,
    battlefield_facts: str,
    tool_specs: list,
    scope_table: dict,
    rejections_summary: Optional[list] = None,
    state_version: str = "",
) -> dict:
    """Normalize daemon context into a DecisionRequest (ARCH §5.1).

    Enforces the conservative shape limits from the research report:
      - object nesting <= 3 (caller must keep profile/scope_table shallow)
      - arrays <= 500 items, strings <= 400000 chars
    Raises ValueError on violation so the caller can log a rejection instead
    of silently truncating.
    """

    def _check_leaf(value: Any, path: str, depth: int = 1) -> None:
        if depth > 3:
            raise ValueError(f"nesting_too_deep:{path}")
        if isinstance(value, str) and len(value) > 400_000:
            raise ValueError(f"string_too_long:{path}")
        if isinstance(value, list):
            if len(value) > 500:
                raise ValueError(f"array_too_long:{path}")
            for i, item in enumerate(value):
                _check_leaf(item, f"{path}[{i}]", depth + 1)
        if isinstance(value, dict):
            for k, v in value.items():
                _check_leaf(v, f"{path}.{k}", depth + 1)

    req = {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "mode": mode if mode in ("duel", "melee") else "duel",
        "state_version": state_version,
        "frame": int(frame),
        "game_time_ms": int(game_time_ms),
        "player_id": player_id,
        "world_epoch": world_epoch,
        "profile": profile or {},
        "candidates": candidates or [],
        "current_skill": current_skill,
        "skill_bundle": skill_bundle or {},
        "battlefield_facts": battlefield_facts,
        "tool_specs": tool_specs or [],
        "scope_table": scope_table or {},
        "rejections_summary": rejections_summary or [],
    }

    _check_leaf(req["candidates"], "candidates")
    _check_leaf(req["tool_specs"], "tool_specs")
    _check_leaf(req["scope_table"], "scope_table")
    _check_leaf(req["rejections_summary"], "rejections_summary")
    if len(req["battlefield_facts"]) > 400_000:
        raise ValueError("string_too_long:battlefield_facts")
    return req


# ---------------------------------------------------------------------------
# Response classification (the core of P3)
# ---------------------------------------------------------------------------
def _unwrap_text(result: Any) -> str:
    """Pull the JSON text out of an MCP tools/call result.

    MCP result shape (verified):
      {"content": [{"type":"text","text":"{...}"}], "isError": false}
    Also tolerate a bare dict with `tool_calls` and a raw JSON string.
    """
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    if not isinstance(result, dict):
        return ""

    content = result.get("content")
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                return part["text"]
        return ""
    if isinstance(content, str):
        return content
    # Already a structured dict with tool_calls
    if "tool_calls" in result:
        return json.dumps(result, ensure_ascii=False)
    return ""


def _response(
    *,
    status: str,
    request_id: str = "",
    tool_calls: Optional[list] = None,
    chosen_skill: str = "",
    validation_events: Optional[list] = None,
    trace: Optional[dict] = None,
    raw: str = "",
) -> dict:
    if status not in VALID_STATUS:
        raise ValueError(f"bad_status:{status}")
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "status": status,
        "tool_calls": tool_calls or [],
        "chosen_skill": chosen_skill,
        "validation_events": validation_events or [],
        "trace": trace or {},
        "raw": raw[:4000],  # keep a bounded snippet for audit, never full secrets
    }


def _extract_calls(obj: dict) -> list:
    """Return validated tool_calls list, or [] if absent/malformed."""
    calls = obj.get("tool_calls")
    if not isinstance(calls, list):
        return []
    clean = []
    for tc in calls:
        if not isinstance(tc, dict):
            continue
        name = tc.get("name")
        args = tc.get("args", {})
        if not isinstance(name, str) or not name:
            continue
        if not isinstance(args, dict):
            args = {}
        clean.append({"name": name, "args": args})
    return clean


def classify_mcp_result(
    result: Any,
    *,
    request_id: str = "",
    api_probe: Optional[Callable[[], dict]] = None,
) -> dict:
    """Classify an MCP tools/call result into a DecisionResponse.

    `api_probe` is an optional zero-arg callable that calls the Workflow API
    back-channel and returns a classify_workflow_api() result. It is invoked
    ONLY when the MCP result is empty or invalid — exactly the case where
    MCP's swallowed errors need disambiguation (P3).
    """
    text = _unwrap_text(result)
    if not text.strip():
        # No content at all — probe via API if available, else invalid_output
        if api_probe is not None:
            return api_probe()
        return _response(status="invalid_output", request_id=request_id,
                         raw=text, trace={"reason": "empty_content"})

    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        if api_probe is not None:
            return api_probe()
        return _response(status="invalid_output", request_id=request_id,
                         raw=text, trace={"reason": "bad_json"})

    if not isinstance(obj, dict):
        if api_probe is not None:
            return api_probe()
        return _response(status="invalid_output", request_id=request_id,
                         raw=text, trace={"reason": "not_object"})

    calls = _extract_calls(obj)
    req_id = obj.get("request_id") or request_id
    chosen = obj.get("chosen_skill") or ""
    events = obj.get("validation_events") or []
    if not isinstance(events, list):
        events = []
    trace = obj.get("trace") or {}
    if not isinstance(trace, dict):
        trace = {}

    if calls:
        return _response(status="ok", request_id=req_id, tool_calls=calls,
                         chosen_skill=chosen, validation_events=events,
                         trace=trace, raw=text)

    # MCP returned a well-formed object but no actions.
    # This is the "伪成功" case from P3: isError=false + empty tool_calls.
    # Disambiguate against the Workflow API before deciding.
    if api_probe is not None:
        probed = api_probe()
        if probed.get("status") == "upstream_error":
            return probed
        # Workflow API confirms a clean run with no actions -> real empty decision
        if probed.get("status") == "ok" and probed.get("tool_calls"):
            return probed
        if probed.get("status") in ("empty_decision", "ok"):
            return _response(status="empty_decision", request_id=req_id,
                             chosen_skill=chosen, validation_events=events,
                             trace={**trace, "api_confirmed": True}, raw=text)
        return probed

    return _response(status="empty_decision", request_id=req_id,
                     chosen_skill=chosen, validation_events=events,
                     trace={**trace, "api_confirmed": False}, raw=text)


def classify_workflow_api(http_status: int, body: Any) -> dict:
    """Classify a direct POST /v1/workflows/run response (back-channel).

    Verified shapes (P3):
      HTTP 200 -> {"data":{"status":"succeeded","outputs":{"tool_calls":[...]},
                            "error":null}}
      HTTP 400 -> {"code":"invalid_param","message":"..."}
    """
    if not (200 <= http_status < 300):
        code = ""
        message = ""
        if isinstance(body, dict):
            code = str(body.get("code", ""))
            message = str(body.get("message", ""))[:500]
        return _response(status="upstream_error",
                         trace={"http_status": http_status, "code": code,
                                "message": message})

    if not isinstance(body, dict):
        return _response(status="invalid_output",
                         trace={"reason": "api_body_not_object"})

    data = body.get("data")
    if not isinstance(data, dict):
        return _response(status="invalid_output",
                         trace={"reason": "api_no_data"})

    run_status = data.get("status")
    if run_status not in ("succeeded", "completed"):
        err = data.get("error")
        return _response(status="upstream_error",
                         trace={"http_status": http_status,
                                "run_status": run_status,
                                "error": str(err)[:500] if err else ""})

    outputs = data.get("outputs")
    obj = outputs if isinstance(outputs, dict) else {}
    calls = _extract_calls(obj)
    req_id = obj.get("request_id", "")
    chosen = obj.get("chosen_skill", "") if isinstance(obj.get("chosen_skill"), str) else ""
    events = obj.get("validation_events") or []
    if not isinstance(events, list):
        events = []

    trace = {
        "workflow_run_id": data.get("id", ""),
        "elapsed_time": data.get("elapsed_time"),
    }
    if calls:
        return _response(status="ok", request_id=req_id, tool_calls=calls,
                         chosen_skill=chosen, validation_events=events, trace=trace)
    return _response(status="empty_decision", request_id=req_id,
                     chosen_skill=chosen, validation_events=events, trace=trace)


def to_tool_calls(response: dict) -> list:
    """Map DecisionResponse -> llm_client.call() shape, or raise LLMError.

    This is the drop-in seam for agent.py: replace `llm_client.call(...)`
    with `dify_adapter.to_tool_calls(classify_mcp_result(...))` in the hybrid
    branch only. The existing try/except in agent.py keeps working because
    the exception hierarchy matches.
    """
    status = response.get("status")
    if status == "ok":
        raw = response.get("tool_calls") or []
        out = []
        for tc in raw:
            out.append({
                "name": tc.get("name", ""),
                "args": tc.get("args", {}) if isinstance(tc.get("args"), dict) else {},
                "raw_id": tc.get("raw_id"),
            })
        return out
    if status == "empty_decision":
        # Match llm_client.call() empty result; agent.py falls back on `if not tool_calls`.
        return []
    if status == "invalid_output":
        raise LLMError(f"invalid_output:{response.get('trace', {})}")
    if status == "upstream_error":
        tr = response.get("trace", {})
        code = tr.get("code", "")
        if tr.get("elapsed_time") and "timeout" in str(tr).lower():
            raise LLMTimeout(str(tr))
        if "transport" in str(code).lower():
            raise LLMTransportError(str(tr))
        raise LLMHTTPError(int(tr.get("http_status", 502) or 502),
                           f"{code}:{tr.get('message', '')}")
    raise LLMError(f"unknown_status:{status}")


# ---------------------------------------------------------------------------
# Workflow API back-channel (no key stored; env only)
# ---------------------------------------------------------------------------
def call_workflow_api(
    request: dict,
    api_key: str,
    base_url: str,
    *,
    timeout: int = 30,
    user: str = "b11-hybrid",
) -> dict:
    """POST /v1/workflows/run blocking and classify. Never logs the key."""
    if not api_key:
        return _response(status="upstream_error",
                         trace={"code": "no_api_key"})
    url = base_url.rstrip("/") + "/v1/workflows/run"
    payload = {
        "inputs": {
            "system_prompt": json.dumps(request, ensure_ascii=False),
            "battlefield_context": request.get("battlefield_facts", ""),
            "tools_json": json.dumps(request.get("tool_specs", []), ensure_ascii=False),
        },
        "response_mode": "blocking",
        "user": user,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    began = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            http_status = resp.status
            raw = resp.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raw = exc.read(65536)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"code": "http_error", "message": str(exc.code)}
        return classify_workflow_api(exc.code, parsed)
    except urllib.error.URLError as exc:
        return _response(status="upstream_error",
                         trace={"code": "transport", "message": str(exc.reason)[:300]})
    except Exception as exc:
        return _response(status="upstream_error",
                         trace={"code": "transport", "message": f"{type(exc).__name__}"})

    elapsed = time.monotonic() - began
    if elapsed >= timeout:
        return _response(status="upstream_error",
                         trace={"code": "timeout", "elapsed_time": round(elapsed, 2)})
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        return _response(status="invalid_output", trace={"reason": "api_bad_json"})
    resp = classify_workflow_api(http_status, parsed)
    if isinstance(resp.get("trace"), dict):
        resp["trace"]["elapsed_time"] = round(elapsed, 3)
    return resp


# ---------------------------------------------------------------------------
# Self-test (offline, no network, no secrets) — python3 dify_adapter.py
# ---------------------------------------------------------------------------
def _selftest() -> None:
    def mcp(text, is_error=False):
        return {"content": [{"type": "text", "text": text}], "isError": is_error}

    cases = []

    # 1. normal success
    r = classify_mcp_result(mcp('{"tool_calls":[{"name":"note","args":{"message":"ok"}}]}'))
    cases.append(("ok", r["status"] == "ok" and len(r["tool_calls"]) == 1))

    # 2. empty decision (well-formed, no calls) WITHOUT probe
    r = classify_mcp_result(mcp('{"tool_calls":[]}'))
    cases.append(("empty", r["status"] == "empty_decision"))

    # 3. isError=false but bad json -> invalid_output (NOT success)
    r = classify_mcp_result(mcp('not json', is_error=False))
    cases.append(("badjson", r["status"] == "invalid_output"))

    # 4. api_probe reports upstream_error on empty MCP -> upstream_error wins
    probe = lambda: classify_workflow_api(400, {"code": "invalid_param", "message": "bad"})
    r = classify_mcp_result(mcp('{"tool_calls":[]}'), api_probe=probe)
    cases.append(("upstream_via_probe", r["status"] == "upstream_error"))

    # 5. workflow api success with calls
    ok_body = {"data": {"status": "succeeded", "id": "wr-1",
                        "outputs": {"tool_calls": [{"name": "note", "args": {"message": "x"}}]},
                        "error": None}}
    r = classify_workflow_api(200, ok_body)
    cases.append(("api_ok", r["status"] == "ok" and len(r["tool_calls"]) == 1))

    # 6. to_tool_calls mapping + raise
    calls = to_tool_calls(classify_mcp_result(mcp('{"tool_calls":[{"name":"note","args":{"message":"ok"}}]}')))
    cases.append(("to_calls", calls[0]["name"] == "note" and "raw_id" in calls[0]))
    try:
        to_tool_calls(_response(status="invalid_output"))
        cases.append(("raise_invalid", False))
    except LLMError:
        cases.append(("raise_invalid", True))

    # 7. build_request shape limits
    req = build_request(request_id="b11-1-2-3", mode="duel", frame=1, game_time_ms=2,
                        player_id="p1", world_epoch="w1", profile={}, candidates=[],
                        current_skill="", skill_bundle={}, battlefield_facts="test",
                        tool_specs=[], scope_table={})
    cases.append(("build", req["schema_version"] == "1.0" and req["mode"] == "duel"))

    bad = 0
    for name, ok in cases:
        print(f"{'PASS' if ok else 'FAIL'} {name}")
        bad += 0 if ok else 1
    print(f"SELFTEST {'OK' if bad == 0 else 'FAILED'} ({len(cases) - bad}/{len(cases)})")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    _selftest()
