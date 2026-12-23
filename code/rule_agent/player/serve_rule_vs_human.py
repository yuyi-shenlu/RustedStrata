#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""常驻对局服务：一直守在 5327 等神鹿进房 → 自动起规则 AI → 开打 → 自动归档 → 重新等下一局。

和 run_rule_vs_human.py 的差别：
  - 不退出，循环服务（systemd 服务 rw-rule-arena.service）；
  - 本局编号自动递增：取 archive/g* 最大值 +1；
  - 神鹿随时登客户端连 189.24.93.63:5327 进房，就会立刻和规则 AI 开打。

日志：/root/rw/b11_live/logs/serve_rule_vs_human.log（systemd append）
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

B11 = Path("/root/rw/b11_live")
RULE = Path("/root/rw/rule_agent")
HOSTWORK = B11 / "run" / "host"
AGENT_OUT = B11 / "run" / "agent_out"
REPLAY = B11 / "runtime" / "replays" / "B04-B07-host-host.replay"
ARCHIVE = B11 / "archive"
SDK = "/root/rw/b11_live/agent_deepseek/agent-sdk"
RULE_MODELS = os.environ.get("RULE_SPECIALIST_VOLCANO", "/root/rw/rule_agent/models_volcano_uniq10_raid")

_STOP = False


def log(msg):
    print("[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


def _on_term(signum, frame):
    global _STOP
    _STOP = True
    log("收到信号 %s：本轮结束后退出" % signum)


def pid_alive(pid):
    try:
        return Path("/proc/%d" % int(pid)).exists()
    except Exception:
        return False


def kill_pid(pid, grace=3.0):
    if pid is None:
        return
    try:
        if not pid_alive(pid):
            return
        os.kill(int(pid), signal.SIGTERM)
        t0 = time.time()
        while time.time() - t0 < grace:
            if not pid_alive(pid):
                return
            time.sleep(0.2)
        os.kill(int(pid), signal.SIGKILL)
    except Exception:
        pass


def wait_file(p, timeout, what, proc=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if p.is_file():
            return True
        if proc is not None and proc.poll() is not None:
            raise RuntimeError("%s 提前退出 rc=%s" % (what, proc.returncode))
        time.sleep(0.5)
    raise RuntimeError("等待超时: %s (%s)" % (what, p))


def next_tag():
    n = 0
    if ARCHIVE.is_dir():
        for d in ARCHIVE.iterdir():
            m = re.fullmatch(r"g(\d+)", d.name)
            if m and d.is_dir():
                n = max(n, int(m.group(1)))
    return "g%d" % (n + 1)


def serve_one(tag, game_ms, wall, join_timeout):
    arch = ARCHIVE / tag
    if arch.exists():
        raise RuntimeError("归档目录已存在: %s" % arch)

    # 1) 旧 run 备份到 run_rule/prev_run_<ts>（不删除），清理本轮标记
    ts = time.strftime("%Y%m%d_%H%M%S")
    prev = B11 / "run_rule" / ("prev_run_" + ts)
    moved = False
    for src, name in ((HOSTWORK, "host"), (AGENT_OUT, "agent_out")):
        if src.exists():
            prev.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(prev / name))
            moved = True
    if moved:
        log("旧 run 已备份到 %s" % prev)
    HOSTWORK.mkdir(parents=True, exist_ok=True)
    for m in ("run/agent.ready", "run/b05_token"):
        try:
            (B11 / m).unlink()
        except FileNotFoundError:
            pass
    if REPLAY.exists():
        REPLAY.unlink()
        log("已删除旧回放")
    (B11 / "logs").mkdir(parents=True, exist_ok=True)

    # 2) 启动 host（5327）
    epoch = str(uuid.uuid4())
    (B11 / "run").mkdir(parents=True, exist_ok=True)
    (B11 / "run" / "epoch.txt").write_text(epoch, encoding="utf-8")
    env = dict(os.environ)
    env["B11_EPOCH"] = epoch
    env["B11_PLAYER_NAME"] = os.path.basename(str(RULE_MODELS).rstrip("/")) or "rule_agent"
    with open(B11 / "logs" / "host_launch.log", "wb") as fh:
        subprocess.run(["bash", "launch_host.sh"], cwd=str(B11), env=env,
                       stdout=fh, stderr=subprocess.STDOUT, check=True)
    wait_file(HOSTWORK / "listen.ready", 90, "host listen.ready")
    host_pid = int((B11 / "host.pid").read_text().strip())
    log("host 已启动 epoch=%s pid=%d 端口 5327，等神鹿进房…" % (epoch, host_pid))

    proc = None
    try:
        # 3) 等真人进房
        try:
            wait_file(HOSTWORK / "ready.json", join_timeout, "神鹿进房 ready.json")
        except Exception as e:
            log("等神鹿进房超时/失败：%s → 重启 host 继续等" % e)
            return {"tag": tag, "result": "no_player"}

        ready = json.loads((HOSTWORK / "ready.json").read_text(encoding="utf-8"))
        log("神鹿已进房: url=%s playerId=%s" % (ready.get("url"), ready.get("playerId")))

        # 4) 启动规则 AI（P0）
        tok = (B11 / "run" / "b05_token").read_text(encoding="utf-8").strip()
        aenv = dict(os.environ)
        for k in list(aenv):
            if k.startswith(("B05_TOKEN", "B06_", "B08_")):
                aenv.pop(k)
        aenv.update(B05_URL=ready["url"], B05_TOKEN=tok, B06_CLIENT_WALL=str(wall + 60),
                    AGENT_SDK_PATH=SDK, RULE_AGENT_ROOT=str(RULE),
                    RULE_SPECIALIST_VOLCANO=RULE_MODELS)
        agent_log = open(B11 / "logs" / "agent_rule.log", "wb")
        proc = subprocess.Popen([sys.executable, str(RULE / "player" / "rule_agent.py"),
                                 "--out", str(AGENT_OUT), "--ready", str(B11 / "run" / "agent.ready")],
                                cwd=str(B11), env=aenv, stdout=agent_log, stderr=subprocess.STDOUT)
        (B11 / "rule_agent.pid").write_text(str(proc.pid), encoding="utf-8")
        wait_file(B11 / "run" / "agent.ready", 60, "rule_agent.ready", proc)
        log("规则 AI 已就绪 pid=%d，开打" % proc.pid)

        # 5) 开打
        (HOSTWORK / "start.signal").write_text("serve rule vs human start", encoding="utf-8")

        # 6) 等结束
        t0 = time.time()
        host_dead_at = None
        while time.time() - t0 < wall:
            if _STOP:
                log("收到停止信号，结束本局")
                break
            a_alive = proc.poll() is None
            h_alive = pid_alive(host_pid)
            if not a_alive and not h_alive:
                break
            if not h_alive:
                if host_dead_at is None:
                    host_dead_at = time.time()
                elif time.time() - host_dead_at > 15:
                    break
            else:
                host_dead_at = None
            time.sleep(1.0)
    finally:
        # 7) 清理本局进程
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
        kill_pid(host_pid)
        time.sleep(1)

    # 8) 归档
    arch.mkdir(parents=True, exist_ok=True)
    if HOSTWORK.exists():
        shutil.move(str(HOSTWORK), str(arch / "host"))
    if AGENT_OUT.exists():
        shutil.move(str(AGENT_OUT), str(arch / "agent_out"))
    if REPLAY.exists():
        shutil.move(str(REPLAY), str(arch / "B04-B07-host-host.replay"))
    summary = {"tag": tag, "epoch": epoch, "wall": wall,
               "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    ip = arch / "host" / "internal.json"
    if ip.is_file():
        try:
            d = json.loads(ip.read_text(encoding="utf-8"))
            summary["naturalResult"] = d.get("naturalResult")
            summary["endReason"] = d.get("endReason")
        except Exception:
            pass
    sp = arch / "agent_out" / "summary.json"
    if sp.is_file():
        try:
            d = json.loads(sp.read_text(encoding="utf-8"))
            summary["agent"] = {"reason": d.get("reason"), "counts": d.get("counts"),
                                "error": d.get("error")}
        except Exception:
            pass
    (arch / "match_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    log("已归档 %s: %s" % (tag, json.dumps(summary, ensure_ascii=False)[:400]))
    return summary


def main():
    global RULE_MODELS
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-ms", type=int, default=1800000)
    ap.add_argument("--wall", type=int, default=1800)
    ap.add_argument("--join-timeout", type=int, default=1700)
    ap.add_argument("--models", default=RULE_MODELS)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    if args.models:
        RULE_MODELS = args.models

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    # 单实例锁
    lock_path = B11 / "run" / "serve_rule.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_fh = open(lock_path, "w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("已有 serve_rule_vs_human 在运行，退出")
        return 1

    log("常驻服务启动：models=%s game_ms=%d wall=%d join_timeout=%d join=%s"
        % (RULE_MODELS, args.game_ms, args.wall, args.join_timeout, "yes"))
    while True:
        tag = next_tag()
        log("===== 新一轮 %s：启动 host 监听 5327 等神鹿 =====" % tag)
        try:
            r = serve_one(tag, args.game_ms, args.wall, args.join_timeout)
            log("本轮结束: %s" % (r.get("naturalResult") or r.get("result") or "ok"))
        except Exception as e:
            log("本轮异常: %r" % (e,))
            try:
                if (B11 / "host.pid").is_file():
                    kill_pid((B11 / "host.pid").read_text().strip())
            except Exception:
                pass
        if _STOP or args.once:
            break
        time.sleep(1.0)
    log("常驻服务退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
