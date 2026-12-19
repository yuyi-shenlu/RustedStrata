#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""IMPL-20261211-004 LLMBRIDGE — DeepSeek 欠费接管桥接服务（纯 Python stdlib）。

架构（用户授权接管，2026-12-11）：
    agent daemon (llm_client.py, OpenAI 兼容 /v1/chat/completions)
        → 本桥接服务 (127.0.0.1:33188)
        → 请求落盘 spool/pending/<id>.json
        → pilot（team-lead 子 agent，外部进程）轮询 pending、写 spool/replies/<id>.json
        → 本服务把回复原样作为 chat.completions 响应返回给 daemon。

行为契约：
    - POST /v1/chat/completions：请求 JSON 原样落盘 pending/<id>.json（原子写）；
      在 LLMBRIDGE_WAIT_SEC（默认 60s）内轮询 replies/<id>.json；有且含 "choices"
      则原样 200 返回；否则 503（daemon 侧按 LLMTimeout/HTTPError 退避重试，安全）。
    - 合并策略（游戏实时性优先）：每个新请求到达时，把 pending/ 中其它请求全部
      移入 stale/（标记 superseded）——pilot 只需回答最新 pending。
    - 回复过期清理：replies/ 中超过 LLMBRIDGE_REPLY_TTL_SEC（默认 120s）无人领取的
      回复移入 done/（防陈旧决策被后续请求误领——id 绑定本就防误领，此处仅防堆积）。
    - 不校验 Authorization（收到即忽略），绝不打印任何 header/key/密钥。
    - GET /health → 200 "llm_bridge_ok"（部署探活用）。

文件协议详见同目录 README.md。

环境变量：
    LLMBRIDGE_HOST         默认 127.0.0.1
    LLMBRIDGE_PORT         默认 33188（设 0 = 随机端口，供离线自检）
    LLMBRIDGE_SPOOL        spool 根目录（默认 <本文件目录>/spool）
    LLMBRIDGE_WAIT_SEC     等待 pilot 回复上限，默认 60
    LLMBRIDGE_POLL_SEC     replies 轮询间隔，默认 0.2
    LLMBRIDGE_REPLY_TTL_SEC 过期回复清理阈值，默认 120

离线自检：run_selfcheck.py C23 组在进程内起本服务（127.0.0.1 回环，零外网），
    模拟 request→pilot→response 全回路并断言 llm_client 消费口径。
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 模块级全局（测试可在 start 前直接覆写属性；服务器进程用 env 定值）
HOST = os.environ.get("LLMBRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("LLMBRIDGE_PORT", "33188"))
SPOOL = os.environ.get(
    "LLMBRIDGE_SPOOL",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "spool"))
WAIT_SEC = float(os.environ.get("LLMBRIDGE_WAIT_SEC", "60"))
POLL_SEC = float(os.environ.get("LLMBRIDGE_POLL_SEC", "0.2"))
REPLY_TTL_SEC = float(os.environ.get("LLMBRIDGE_REPLY_TTL_SEC", "120"))
MAX_BODY_BYTES = 16 * 1024 * 1024

SUBDIRS = ("pending", "replies", "stale", "done")


def ensure_dirs(spool=None):
    root = spool or SPOOL
    for sub in SUBDIRS:
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    return root


def _atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _safe_move(src, dst):
    """并发下源文件可能已被别的线程移走——静默容忍。"""
    try:
        os.replace(src, dst)
        return True
    except OSError:
        return False


def _sweep_expired_replies():
    """把 replies/ 中超期无人领取的回复移入 done/（防堆积）。"""
    rdir = os.path.join(SPOOL, "replies")
    ddir = os.path.join(SPOOL, "done")
    now = time.time()
    try:
        names = os.listdir(rdir)
    except OSError:
        return
    for fn in names:
        p = os.path.join(rdir, fn)
        try:
            if now - os.path.getmtime(p) > REPLY_TTL_SEC:
                _safe_move(p, os.path.join(ddir, fn))
        except OSError:
            pass


def _merge_pending(keep_id):
    """只保留最新 pending：其余请求移入 stale/（游戏实时性优先）。"""
    pdir = os.path.join(SPOOL, "pending")
    sdir = os.path.join(SPOOL, "stale")
    keep = keep_id + ".json"
    try:
        names = os.listdir(pdir)
    except OSError:
        return
    for fn in names:
        if fn == keep:
            continue
        _safe_move(os.path.join(pdir, fn), os.path.join(sdir, fn))


def log(msg):
    sys.stdout.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg + "\n")
    sys.stdout.flush()


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "llm_bridge/1.0"

    def log_message(self, fmt, *args):  # 默认访问日志关闭（避免刷 nohup 日志）
        pass

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            body = b"llm_bridge_ok\n"
            self._respond(200, body, "text/plain")
        else:
            self._respond(404, b'{"error":{"message":"not_found"}}',
                          "application/json")

    # ----------------------------------------------------------------- POST
    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/v1/chat/completions":
            self._respond(404, b'{"error":{"message":"not_found"}}',
                          "application/json")
            return

        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            self._respond(400, b'{"error":{"message":"bad_content_length"}}',
                          "application/json")
            return
        body = self.rfile.read(length)

        try:
            req = json.loads(body.decode("utf-8"))
        except (UnicodeError, ValueError):
            self._respond(400, b'{"error":{"message":"bad_json_request"}}',
                          "application/json")
            return

        req_id = time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
        model = str(req.get("model", "?"))
        n_msgs = len(req.get("messages") or [])
        n_tools = len(req.get("tools") or [])
        began = time.monotonic()
        # 安全纪律：只记录 id/字节量/条数/model——header（含 Authorization）
        # 与消息内容一律不打印。
        log(f"req {req_id} bytes={length} model={model} "
            f"msgs={n_msgs} tools={n_tools}")

        ensure_dirs()
        _sweep_expired_replies()

        pdir = os.path.join(SPOOL, "pending")
        rdir = os.path.join(SPOOL, "replies")
        sdir = os.path.join(SPOOL, "stale")
        ddir = os.path.join(SPOOL, "done")

        # 先落盘自己，再把其余 pending 标记 stale（保证窗口内自己必在 pending）
        _atomic_write(os.path.join(pdir, req_id + ".json"), body)
        _merge_pending(req_id)

        deadline = time.monotonic() + WAIT_SEC
        reply_path = os.path.join(rdir, req_id + ".json")
        while time.monotonic() < deadline:
            if os.path.isfile(reply_path):
                try:
                    with open(reply_path, "rb") as fh:
                        raw = fh.read()
                    reply = json.loads(raw.decode("utf-8"))
                    if not isinstance(reply.get("choices"), list) \
                            or not reply["choices"]:
                        raise ValueError("reply_missing_choices")
                except (UnicodeError, ValueError, OSError) as exc:
                    # 无效回复：移入 stale（不消费），继续等 pilot 重写
                    log(f"req {req_id} invalid_reply ({exc}) -> stale")
                    _safe_move(reply_path, os.path.join(
                        sdir, req_id + ".invalid.json"))
                    time.sleep(POLL_SEC)
                    continue
                # 原样返回 OpenAI chat.completions 回复；两文件归档 done/
                _safe_move(reply_path, os.path.join(ddir, req_id + ".reply.json"))
                _safe_move(os.path.join(pdir, req_id + ".json"),
                           os.path.join(ddir, req_id + ".request.json"))
                dur = time.monotonic() - began
                log(f"req {req_id} REPLIED dur={dur:.2f}s bytes={len(raw)}")
                self._respond(200, raw, "application/json")
                return
            time.sleep(POLL_SEC)

        # 超时：503（daemon 退避重试，安全）；请求文件标记超时归档
        _safe_move(os.path.join(pdir, req_id + ".json"),
                   os.path.join(sdir, req_id + ".timeout.json"))
        dur = time.monotonic() - began
        log(f"req {req_id} TIMEOUT dur={dur:.2f}s -> 503")
        err = json.dumps({
            "error": {
                "message": "llm_bridge_no_pilot_reply_within_wait_window",
                "type": "bridge_timeout",
                "code": "bridge_timeout",
            }
        }).encode("utf-8")
        self._respond(503, err, "application/json", close=True)

    # -------------------------------------------------------------- helpers
    def _respond(self, status, body, ctype, close=False):
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            # daemon 侧已超时放弃——桥接线程安全收尾，不抛
            pass


def make_server(host=None, port=None):
    """供离线自检在进程内起服务（port=0 随机端口）。"""
    ensure_dirs()
    return ThreadingHTTPServer(
        (host if host is not None else HOST,
         port if port is not None else PORT),
        BridgeHandler)


def main():
    ensure_dirs()
    httpd = make_server()
    host, port = httpd.server_address[0], httpd.server_address[1]
    log(f"llm_bridge listening on {host}:{port} spool={SPOOL} "
        f"wait={WAIT_SEC}s poll={POLL_SEC}s")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    httpd.server_close()


if __name__ == "__main__":
    main()
