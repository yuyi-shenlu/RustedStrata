#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则 AI（神鹿 Volcano 策略）与真人（神鹿）实战编排：
1) 归档/清理旧 run；2) 启动 B11 host（5327）；3) 等神鹿进房生成 ready.json；
4) 启动 rule_agent 作为 P0；5) 等 agent.ready 后 touch start.signal；6) 结束后归档到 archive/<tag>/。

用法：
  python3 run_rule_vs_human.py --tag g18 --game-ms 1800000 --wall 1800
  # 自检（不等真人）：--tag test_dry --join-timeout 15
"""
from __future__ import annotations

import argparse
import json
import os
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
SDK = "/root/rw/b11_live/agent_deepseek/agent-sdk"


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def pid_alive(pid):
    return Path("/proc/%d" % pid).exists()


def wait_file(p, timeout, what, proc=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if p.is_file():
            return True
        if proc is not None and proc.poll() is not None:
            raise RuntimeError("%s 提前退出 rc=%s" % (what, proc.returncode))
        time.sleep(0.5)
    raise RuntimeError("等待超时: %s (%s)" % (what, p))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--game-ms", type=int, default=1800000)
    ap.add_argument("--wall", type=int, default=1800)
    ap.add_argument("--join-timeout", type=int, default=1200)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    arch = B11 / "archive" / args.tag
    if arch.exists():
        raise SystemExit("归档目录已存在，换个 tag: %s" % arch)

    # 1) 旧 run 备份到 run_rule/prev_run_<ts>（不删除，避免误删）
    ts = time.strftime("%Y%m%d_%H%M%S")
    prev = B11 / "run_rule" / ("prev_run_" + ts)
    if HOSTWORK.exists() or AGENT_OUT.exists():
        prev.mkdir(parents=True, exist_ok=True)
        for src, name in ((HOSTWORK, "host"), (AGENT_OUT, "agent_out")):
            if src.exists():
                shutil.move(str(src), str(prev / name))
        log("旧 run 已备份到 %s" % prev)
    HOSTWORK.mkdir(parents=True, exist_ok=True)
    # 注意：rule_agent.py 自己会用 exist_ok=False 创建 agent_out，这里不能预先创建
    for m in ("run/agent.ready", "run/b05_token"):
        try:
            (B11 / m).unlink()
        except FileNotFoundError:
            pass
    if REPLAY.exists():
        REPLAY.unlink()
        log("已删除旧回放")
    logf = B11 / "logs"
    logf.mkdir(exist_ok=True)

    # 2) 启动 host
    epoch = str(uuid.uuid4())
    (B11 / "run" / "epoch.txt").write_text(epoch, encoding="utf-8")
    env = dict(os.environ)
    env["B11_EPOCH"] = epoch
    with open(logf / "host_launch.log", "wb") as fh:
        subprocess.run(["bash", "launch_host.sh"], cwd=str(B11), env=env, stdout=fh, stderr=subprocess.STDOUT, check=True)
    wait_file(HOSTWORK / "listen.ready", 90, "host listen.ready")
    host_pid = int((B11 / "host.pid").read_text().strip())
    log("host 已启动 epoch=%s pid=%d port=5327" % (epoch, host_pid))

    # 3) 等真人进房（ready.json）
    try:
        wait_file(HOSTWORK / "ready.json", args.join_timeout, "神鹿进房 ready.json")
    except Exception as e:
        log("未等到真人进房：%s" % e)
        if args.dry_run:
            log("dry-run 结束：清理 host")
            try:
                os.kill(host_pid, signal.SIGTERM)
            except Exception:
                pass
            time.sleep(2)
            return 0
        try:
            os.kill(host_pid, signal.SIGTERM)
        except Exception:
            pass
        return 2
    ready = json.loads((HOSTWORK / "ready.json").read_text(encoding="utf-8"))
    log("神鹿已进房: url=%s playerId=%s" % (ready.get("url"), ready.get("playerId")))

    # 4) 启动规则 AI
    tok = (B11 / "run" / "b05_token").read_text(encoding="utf-8").strip()
    aenv = dict(os.environ)
    for k in list(aenv):
        if k.startswith(("B05_TOKEN", "B06_", "B08_")):
            aenv.pop(k)
    aenv.update(B05_URL=ready["url"], B05_TOKEN=tok, B06_CLIENT_WALL=str(args.wall + 60),
                AGENT_SDK_PATH=SDK, RULE_AGENT_ROOT=str(RULE))
    agent_log = open(logf / "agent_rule.log", "wb")
    proc = subprocess.Popen([sys.executable, str(RULE / "player" / "rule_agent.py"),
                             "--out", str(AGENT_OUT), "--ready", str(B11 / "run" / "agent.ready")],
                            cwd=str(B11), env=aenv, stdout=agent_log, stderr=subprocess.STDOUT)
    (B11 / "rule_agent.pid").write_text(str(proc.pid), encoding="utf-8")
    try:
        wait_file(B11 / "run" / "agent.ready", 60, "rule_agent.ready", proc)
    except Exception:
        if proc.poll() is None:
            proc.terminate()
        try:
            os.kill(host_pid, signal.SIGTERM)
        except Exception:
            pass
        raise
    log("规则 AI 已就绪 pid=%d" % proc.pid)

    # 5) 开打
    (HOSTWORK / "start.signal").write_text("rule vs human start", encoding="utf-8")
    log("已发送 start.signal，开打")

    # 6) 等结束
    t0 = time.time()
    while time.time() - t0 < args.wall:
        if proc.poll() is not None and not pid_alive(host_pid):
            break
        time.sleep(1.0)
    for p in (proc,):
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=8)
            except Exception:
                p.kill()
    if pid_alive(host_pid):
        try:
            os.kill(host_pid, signal.SIGTERM)
        except Exception:
            pass
        time.sleep(2)

    # 7) 归档
    arch.mkdir(parents=True, exist_ok=True)
    if HOSTWORK.exists():
        shutil.move(str(HOSTWORK), str(arch / "host"))
    if AGENT_OUT.exists():
        shutil.move(str(AGENT_OUT), str(arch / "agent_out"))
    if REPLAY.exists():
        shutil.move(str(REPLAY), str(arch / "B04-B07-host-host.replay"))
    summary = {"tag": args.tag, "epoch": epoch, "wall": args.wall}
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
            summary["agent"] = {"reason": d.get("reason"), "counts": d.get("counts"), "error": d.get("error")}
        except Exception:
            pass
    (arch / "match_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    log("已归档到 %s : %s" % (arch, json.dumps(summary, ensure_ascii=False)[:400]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
