# -*- coding: utf-8 -*-
"""本地双端规则树对局：host(B11LiveRuntime) + join(B11LiveRuntime) + 两个 rule_agent 玩家。

用法：
  python3 run_rule_match.py --out-dir /root/rw/b11_live/run_rule/match_YYYYmmdd_HHMMSS \
      [--port 5330] [--game-ms 240000] [--wall 900] [--rate 1]

产出：<out>/match_summary.json、host/join 的 internal.json、agent0/1_out 的 summary/decisions、
      rt_host/rt_join 下的 replay。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

BASE = Path("/root/rw/b11_live")
RULE_ROOT = Path("/root/rw/rule_agent")
SDK_BUILD = Path("/root/rw/b09_probe/sdk/build/b09/ctx-role-split-20261218-A03")
SCHEMA = Path("/root/rw/b09_probe/sdk/schemas/agent-api-0.2.0.json")
AGENT_SDK = "/root/rw/b11_live/agent_deepseek/agent-sdk"


def wait_file(p: Path, procs, timeout, what):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                return d
            except Exception:
                pass
        for name, pr in procs.items():
            if pr.poll() is not None:
                raise RuntimeError("%s: process %s exited early rc=%s" % (what, name, pr.returncode))
        time.sleep(0.2)
    raise RuntimeError("%s: timeout waiting %s" % (what, p))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--port", type=int, default=5330)
    ap.add_argument("--game-ms", type=int, default=240000)
    ap.add_argument("--wall", type=int, default=900)
    ap.add_argument("--rate", type=float, default=1.0)
    ap.add_argument("--p1-general", action="store_true")
    ap.add_argument("--model0", default="", help="agent0(P0/host) 的 RULE_SPECIALIST_VOLCANO 模型目录")
    ap.add_argument("--model1", default="", help="agent1(P1/join) 的 RULE_SPECIALIST_VOLCANO 模型目录")
    ap.add_argument("--sample-log", action="store_true", help="让规则AI记录特征+动作样本(供联赛学习)")
    ap.add_argument("--display", default=":123")
    ap.add_argument("--decision-interval", type=float, default=0.0, help="0=auto 2.0/rate (keep 2 game-sec cadence)")
    args = ap.parse_args()
    dec_iv = args.decision_interval if args.decision_interval > 0 else max(0.2, 2.0 / max(args.rate, 0.1))
    out = Path(args.out_dir)
    if out.exists():
        raise SystemExit("out_dir exists: %s" % out)
    work_host, work_join = out / "host", out / "join"
    logs = out / "logs"
    sideband = out / "sideband"
    rt_host, rt_join = out / "rt_host", out / "rt_join"
    for d in (work_host, work_join, logs, sideband):
        d.mkdir(parents=True)
    shutil.copytree(BASE / "runtime", rt_host)
    shutil.copytree(BASE / "runtime", rt_join)
    # 清掉 runtime 副本里上一局的旧回放，否则 startRecording 拒绝同名文件
    for rt in (rt_host, rt_join):
        rp = rt / "replays"
        if rp.exists():
            shutil.rmtree(rp, ignore_errors=True)
        rp.mkdir(parents=True, exist_ok=True)

    # Xvfb
    disp_num = args.display.lstrip(":")
    xvfb = None
    if not Path("/tmp/.X11-unix/X" + disp_num).exists():
        xvfb = subprocess.Popen(["Xvfb", args.display, "-screen", "0", "800x450x24",
                                 "+extension", "GLX", "+extension", "RANDR", "+render", "-noreset"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)

    tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
    epoch = str(uuid.uuid4())
    env = dict(os.environ, B05_TOKEN=tokens[0], B05_TOKEN1=tokens[1], DISPLAY=args.display)
    exports = ["--add-exports", "java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED",
               "--add-exports", "java.base/jdk.internal.org.objectweb.asm.commons=ALL-UNNAMED"]
    common = ["java", "-Xmx2g", "-Xms1g", *exports, "-Djava.awt.headless=false", "-Dfile.encoding=UTF-8",
              "-Db06.schema=%s" % SCHEMA,
              "-Db07.networkPort=%d" % args.port,
              "-Db08.sideband=%s" % sideband,
              "-Db08.classPins=%s" % (BASE / "class-pins.properties"),
              "-Db07.worldEpoch=%s" % epoch,
              "-Db07.swap=false",
              "-Db07.gameMs=%d" % args.game_ms,
              "-Db07.wallSeconds=%d" % args.wall,
              "-Db07.outerRateMultiplier=%s" % args.rate,
              "-Db08.closeGraceMs=1500",
              "-Db08.lobbyWallSeconds=120",
              "-javaagent:%s" % (SDK_BUILD / "agent.jar")]
    procs = {}
    fh = {}
    try:
        # host
        (work_host / "start-lobby.signal").write_text("rule match", encoding="utf-8")
        cp_host = ":".join([str(BASE / "classes"), str(SDK_BUILD),
                            str(rt_host / "game-lib.jar"), str(rt_host / "libs/*")])
        cmd_host = common + ["-Db02.agent.audit=%s" % (work_host / "agent.jsonl"),
                             "-cp", cp_host, "B11LiveRuntime", "host",
                             str(work_host), str(work_host / "internal.json")]
        fh["host"] = open(logs / "host.log", "wb")
        procs["host"] = subprocess.Popen(cmd_host, cwd=str(rt_host), env=env,
                                         stdout=fh["host"], stderr=subprocess.STDOUT)
        wait_file(work_host / "listen.ready", {"host": procs["host"]}, 45, "host listen")

        # join
        cp_join = ":".join([str(BASE / "classes"), str(SDK_BUILD),
                            str(rt_join / "game-lib.jar"), str(rt_join / "libs/*")])
        cmd_join = common + ["-Db07.remoteHost=127.0.0.1:%d" % args.port,
                             "-Db02.agent.audit=%s" % (work_join / "agent.jsonl"),
                             "-cp", cp_join, "B11LiveRuntime", "join",
                             str(work_join), str(work_join / "internal.json")]
        fh["join"] = open(logs / "join.log", "wb")
        procs["join"] = subprocess.Popen(cmd_join, cwd=str(rt_join), env=env,
                                         stdout=fh["join"], stderr=subprocess.STDOUT)
        ready_host = wait_file(work_host / "ready.json", {"host": procs["host"]}, 60, "host ready")
        ready_join = wait_file(work_join / "ready.json", {"host": procs["host"], "join": procs["join"]}, 60, "join ready")

        # agents
        agent_procs = {}
        for idx, (role, ready, tok) in enumerate((("host", ready_host, tokens[0]), ("join", ready_join, tokens[1]))):
            aenv = dict(os.environ)
            for k in list(aenv):
                if k.startswith(("B05_TOKEN", "B06_", "B08_")):
                    aenv.pop(k)
            aenv.update(B05_URL=ready["url"], B05_TOKEN=tok,
                        B06_CLIENT_WALL=str(args.wall + 30),
                        AGENT_SDK_PATH=AGENT_SDK, RULE_AGENT_ROOT=str(RULE_ROOT))
            if args.p1_general and idx == 1:
                aenv["RULE_SPECIALIST_VOLCANO"] = "/nonexistent_use_general"
            if idx == 0 and args.model0:
                aenv["RULE_SPECIALIST_VOLCANO"] = args.model0
            if idx == 1 and args.model1:
                aenv["RULE_SPECIALIST_VOLCANO"] = args.model1
            if args.sample_log:
                aenv["RULE_SAMPLE_LOG"] = str(out / ("agent%d_out" % idx) / "league_samples.jsonl")
            fh["agent%d" % idx] = open(logs / ("agent%d.log" % idx), "wb")
            agent_procs[role] = subprocess.Popen(
                [sys.executable, str(RULE_ROOT / "player" / "rule_agent.py"),
                 "--out", str(out / ("agent%d_out" % idx)), "--ready", str(out / ("agent%d.ready" % idx)),
                 "--decision-interval", ("%.2f" % dec_iv)],
                cwd=str(BASE), env=aenv, stdout=fh["agent%d" % idx], stderr=subprocess.STDOUT)
        for idx, role in enumerate(("host", "join")):
            wait_file(out / ("agent%d.ready" % idx), {"agent_" + role: agent_procs[role]}, 30, "agent ready " + role)
        # start
        for w in (work_host, work_join):
            (w / "start.signal").write_text("rule match start", encoding="utf-8")
        print("[RUN] game started epoch=%s port=%d" % (epoch, args.port), flush=True)

        t0 = time.time()
        while time.time() - t0 < args.wall + 30:
            if all(p.poll() is not None for p in procs.values()):
                break
            time.sleep(0.5)
        for name, p in procs.items():
            if p.poll() is None:
                p.terminate()
        for name, p in procs.items():
            try:
                p.wait(timeout=10)
            except Exception:
                p.kill()
        for role, p in agent_procs.items():
            try:
                p.wait(timeout=8)
            except Exception:
                p.terminate()
        summary = {"epoch": epoch, "port": args.port, "gameMs": args.game_ms, "wall": args.wall,
                   "rate": args.rate, "out": str(out), "hostReady": ready_host, "joinReady": ready_join, "decisionInterval": dec_iv}
        for role, w in (("host", work_host), ("join", work_join)):
            ip = w / "internal.json"
            if ip.is_file():
                d = json.loads(ip.read_text(encoding="utf-8"))
                summary[role] = {"endReason": d.get("endReason"), "naturalResult": d.get("naturalResult"),
                                 "replay": (d.get("replay") or {}).get("path"),
                                 "finalFrame": ((d.get("final") or {}).get("frame")),
                                 "error": d.get("error")}
        for idx in (0, 1):
            sp = out / ("agent%d_out" % idx) / "summary.json"
            if sp.is_file():
                d = json.loads(sp.read_text(encoding="utf-8"))
                summary["agent%d" % idx] = {"reason": d.get("reason"), "counts": d.get("counts"),
                                            "error": d.get("error"), "modelBase": d.get("modelBase"),
                                            "trees": d.get("trees")}
        (out / "match_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print("[DONE]", json.dumps(summary, ensure_ascii=False)[:1500], flush=True)
    finally:
        for f in fh.values():
            try:
                f.close()
            except Exception:
                pass
        for name, p in procs.items():
            if p.poll() is None:
                p.terminate()
        if xvfb is not None and xvfb.poll() is None:
            xvfb.terminate()


if __name__ == "__main__":
    main()
