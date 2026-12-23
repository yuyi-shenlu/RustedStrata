# -*- coding: utf-8 -*-
"""Root worker for the RTS panel control plane (rts-panel-worker.service).

Responsibilities:
  - single-instance flock;
  - claim queued jobs (BEGIN IMMEDIATE), renew leases (5s), reap expired leases;
  - execute ONLY the whitelisted templates via fixed argv, shell=False;
  - refresh the merged status snapshot every 3s (services/collector/arena/queue/orchestrator);
  - arena.switch_model: drop-in override + 20s stability window + automatic rollback;
  - audit job_start / job_result; periodic cleanup of old rows.

Run with /opt/rts_faq_web/venv/bin/python (shares admin_common.py with the Web app).
"""
import fcntl
import glob
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid

sys.path.insert(0, "/opt/rts_faq_web")
import admin_common as C  # noqa: E402

WORKER_ID = "panel-worker-%d-%s" % (os.getpid(), uuid.uuid4().hex[:6])
LOCK_PATH = "/run/rts-panel-worker.lock"

SYSTEMCTL = "/usr/bin/systemctl"
JOURNALCTL = shutil.which("journalctl") or "/usr/bin/journalctl"

ARENA_UNIT_NAME = "rw-rule-arena"
ARENA_UNIT_FILE = "/etc/systemd/system/rw-rule-arena.service"
ARENA_DROPIN_DIR = "/etc/systemd/system/rw-rule-arena.service.d"
ARENA_DROPIN = ARENA_DROPIN_DIR + "/panel-model.conf"
ARENA_LOG = "/root/rw/b11_live/logs/serve_rule_vs_human.log"
ARCHIVE_DIR = "/root/rw/b11_live/archive"
BACKUP_DIR = "/root/rw/backup_panel_20261223"
MODEL_DIR_BASE = "/root/rw/rule_agent"
STATS_JSON = "/var/www/stats/data.json"
ORCH_STATUS = "/run/rts-arena/status.json"
CONVERGE_FILE = "/run/rts-panel-worker.lock"

UNIT_LIST = (
    "rw-rule-arena",
    "rw-rule-league",
    "rw-rule-bench",
)

STATE_PROPS = ["ActiveState", "SubState", "MainPID", "NRestarts", "MemoryCurrent", "ExecMainStartTimestamp"]
FULL_PROPS = ["LoadState"] + STATE_PROPS + ["ExecMainExitTimestamp", "ExecMainStatus", "Result"]

_tls = threading.local()


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def db():
    conn = getattr(_tls, "conn", None)
    if conn is None:
        conn = C.connect()
        _tls.conn = conn
    return conn


def _reset_db():
    conn = getattr(_tls, "conn", None)
    try:
        if conn is not None:
            conn.close()
    except Exception:
        pass
    _tls.conn = None


def run_cmd(argv, timeout=30.0):
    """Run a fixed argv (never shell). Returns (rc, stdout, stderr)."""
    try:
        p = subprocess.run(
            argv,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "", "timeout after %.0fs" % timeout
    except FileNotFoundError as e:
        return 127, "", str(e)
    except Exception as e:  # pragma: no cover
        return 126, "", "%s: %s" % (type(e).__name__, e)


def _int_or_none(v):
    try:
        if v is None:
            return None
        s = str(v).strip()
        if s in ("", "[not set]", "n/a", "infinity"):
            return None
        n = int(s)
        if n > 10 ** 15:
            return None
        return n
    except Exception:
        return None


def _clean(v):
    if v is None:
        return None
    s = str(v).strip()
    if s in ("", "n/a", "[not set]"):
        return None
    return s


def _short(s, limit=200):
    s = (s or "").strip().replace("\n", " ")
    return s[:limit]


class JobError(Exception):
    pass


# --------------------------------------------------------------------------
# systemd inspection
# --------------------------------------------------------------------------
def svc_show(unit, props=None, timeout=10.0):
    props = props or STATE_PROPS
    argv = [SYSTEMCTL, "show", unit]
    for p in props:
        argv += ["-p", p]
    rc, out, err = run_cmd(argv, timeout)
    d = {"_rc": rc}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
    return d


def _stability_after_restart(unit, duration=15.0, log_path=None, log_offset=0, settle=1.5):
    """After start/restart: require active + MainPID>0 + NRestarts not growing for `duration`."""
    time.sleep(min(settle, max(0.0, duration)))
    p0 = svc_show(unit, ["ActiveState", "MainPID", "NRestarts"])
    if p0.get("ActiveState") != "active" or (_int_or_none(p0.get("MainPID")) or 0) <= 0:
        return False, "not_active: ActiveState=%s MainPID=%s" % (
            p0.get("ActiveState"), p0.get("MainPID"))
    baseline = _int_or_none(p0.get("NRestarts")) or 0
    deadline = time.time() + max(0.0, duration - settle)
    last = p0
    while True:
        p = svc_show(unit, ["ActiveState", "MainPID", "NRestarts"])
        last = p
        active = p.get("ActiveState")
        pid = _int_or_none(p.get("MainPID")) or 0
        nr = _int_or_none(p.get("NRestarts")) or 0
        if active != "active":
            return False, "not_active_during_stability: ActiveState=%s" % active
        if pid <= 0:
            return False, "no_pid_during_stability"
        if nr > baseline:
            return False, "restart_loop: NRestarts %d>%d" % (nr, baseline)
        if log_path:
            bad = _log_errors_since(log_path, log_offset)
            if bad:
                return False, "log_error: %s" % bad
        if time.time() >= deadline:
            return True, "ok pid=%d n_restarts=%d" % (pid, nr)
        time.sleep(min(2.0, max(0.05, deadline - time.time())))


def _wait_stopped(unit, duration=3.0, settle=1.0):
    time.sleep(settle)
    deadline = time.time() + max(0.0, duration - settle)
    while True:
        p = svc_show(unit, ["ActiveState", "SubState", "MainPID"])
        st = p.get("ActiveState")
        if st in ("inactive", "failed"):
            if time.time() >= deadline:
                return {"active": st, "sub": p.get("SubState"), "pid": 0,
                        "stability_seconds": duration}
        else:
            if time.time() >= deadline:
                raise JobError("service_still_active: ActiveState=%s" % st)
        time.sleep(min(0.5, max(0.05, deadline - time.time())))


def _log_errors_since(path, offset):
    try:
        size = os.path.getsize(path)
        if size <= offset:
            return None
        with open(path, "rb") as f:
            f.seek(max(0, offset))
            data = f.read(256 * 1024)
        txt = data.decode("utf-8", "replace")
    except Exception:
        return None
    for marker in ("Traceback (most recent call last)", "No such file or directory"):
        if marker in txt:
            return marker
    return None


# --------------------------------------------------------------------------
# unit parsing / model helpers
# --------------------------------------------------------------------------
def model_has_files(path):
    for pat in ("*.tree.json", "*.rules.txt", "*.pt", "*.onnx", "*.bin", "config.json", "*.models.json"):
        if glob.glob(os.path.join(path, pat)):
            return True
    return False


def list_models():
    names = []
    try:
        for name in os.listdir(MODEL_DIR_BASE):
            if not C.MODEL_RE.match(name):
                continue
            p = os.path.join(MODEL_DIR_BASE, name)
            if os.path.isdir(p) and model_has_files(p):
                names.append(name)
    except Exception:
        return []
    return sorted(names)


def _read_lines(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except Exception:
        return []


def parse_arena_config():
    """Parse unit + drop-ins (in effect order) for ExecStart --models and RULE_SPECIALIST_VOLCANO."""
    exec_lines = []
    env_val = None
    from_dropin = False

    def consume(lines, is_dropin):
        nonlocal exec_lines, env_val, from_dropin
        for ln in lines:
            s = ln.strip()
            if not s or s.startswith("#") or s.startswith(";"):
                continue
            if s.startswith("ExecStart="):
                v = s[len("ExecStart="):].strip()
                if v == "":
                    exec_lines = []
                else:
                    exec_lines.append(v)
                if is_dropin:
                    from_dropin = True
            elif s.startswith("Environment="):
                raw = s[len("Environment="):]
                try:
                    toks = shlex.split(raw)
                except ValueError:
                    toks = raw.split()
                for t in toks:
                    if t.startswith("RULE_SPECIALIST_VOLCANO="):
                        env_val = t.split("=", 1)[1]
                        if is_dropin:
                            from_dropin = True

    consume(_read_lines(ARENA_UNIT_FILE), False)
    for p in sorted(glob.glob(os.path.join(ARENA_DROPIN_DIR, "*.conf"))):
        consume(_read_lines(p), True)

    exec_start = exec_lines[-1] if exec_lines else ""
    model_path = None
    try:
        toks = shlex.split(exec_start)
    except ValueError:
        toks = []
    for i, t in enumerate(toks):
        if t == "--models" and i + 1 < len(toks):
            model_path = toks[i + 1]
        elif t.startswith("--models="):
            model_path = t.split("=", 1)[1]
    ok = bool(model_path and env_val)
    return {
        "ok": ok,
        "exec_start": exec_start,
        "model_path": model_path,
        "volcano_path": env_val,
        "from_dropin": from_dropin,
    }


def arena_model_info():
    cfg = parse_arena_config()
    if not cfg["ok"]:
        return {"current_model": "unknown", "source": "unknown"}
    model = os.path.basename(cfg["model_path"].rstrip("/"))
    env_base = os.path.basename(cfg["volcano_path"].rstrip("/"))
    if not C.MODEL_RE.match(model) or model != env_base:
        return {"current_model": "unknown", "source": "unknown"}
    source = "dropin" if cfg["from_dropin"] else "unit"
    return {"current_model": model, "source": source}


def _last_archive():
    best_n = None
    best_path = None
    try:
        for name in os.listdir(ARCHIVE_DIR):
            m = re.match(r"^g(\d+)$", name)
            if not m:
                continue
            p = os.path.join(ARCHIVE_DIR, name)
            if not os.path.isdir(p):
                continue
            n = int(m.group(1))
            if best_n is None or n > best_n:
                best_n = n
                best_path = p
    except Exception:
        return None, None
    if best_path is None:
        return None, None
    try:
        return C.iso(os.path.getmtime(best_path)), best_n
    except Exception:
        return None, best_n


def read_orchestrator(now):
    try:
        with open(ORCH_STATUS, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, dict):
            raise ValueError("not object")
    except Exception:
        return {"available": False, "stale": False, "updated_at": None}
    upd = payload.get("updatedAt")
    t = C.parse_iso(upd) if isinstance(upd, str) else None
    stale = True if t is None else (now - t) > 15.0
    return {"available": True, "stale": bool(stale), "updated_at": upd, "payload": payload}


def _read_stats_json():
    try:
        with open(STATS_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except Exception:
        return None


def build_snapshot(now=None):
    now = time.time() if now is None else now
    services = []
    for unit in UNIT_LIST:
        p = svc_show(unit, FULL_PROPS)
        services.append({
            "unit": unit,
            "load_state": p.get("LoadState", ""),
            "active": p.get("ActiveState", "unknown"),
            "sub": p.get("SubState", ""),
            "pid": _int_or_none(p.get("MainPID")) or 0,
            "memory_bytes": _int_or_none(p.get("MemoryCurrent")),
            "start_ts": _clean(p.get("ExecMainStartTimestamp")),
            "n_restarts": _int_or_none(p.get("NRestarts")) or 0,
        })

    rc, out, err = run_cmd([SYSTEMCTL, "is-active", "rts-stats-collect.timer"], 5)
    timer_active = (out.strip().splitlines()[0] if out.strip() else "unknown")
    cp = svc_show("rts-stats-collect.service", ["ExecMainExitTimestamp", "ExecMainStatus", "Result"])
    data = _read_stats_json()
    collector = {
        "timer_active": timer_active,
        "last_run": _clean(cp.get("ExecMainExitTimestamp")),
        "last_status": _clean(cp.get("ExecMainStatus")),
        "generated_ts": data.get("generated_ts") if isinstance(data, dict) else None,
        "generated_at": data.get("generated_at") if isinstance(data, dict) else None,
    }

    ai = arena_model_info()
    la_iso, la_g = _last_archive()
    arena = {
        "current_model": ai["current_model"],
        "source": ai["source"],
        "last_archive_at": la_iso,
        "last_archive_g": la_g,
        "available_models": list_models(),
    }

    conn = db()
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN status='queued' THEN 1 ELSE 0 END),0) AS q,"
        " COALESCE(SUM(CASE WHEN status='running' THEN 1 ELSE 0 END),0) AS r FROM jobs"
    ).fetchone()
    frow = conn.execute(
        "SELECT COUNT(*) AS c FROM jobs WHERE status='failed' AND finished_at IS NOT NULL AND finished_at > ?",
        (now - 86400.0,),
    ).fetchone()
    queue = {"queued": int(row["q"]), "running": int(row["r"]), "failed_24h": int(frow["c"])}

    return {
        "generated_at": C.iso(now),
        "services": services,
        "collector": collector,
        "arena": arena,
        "queue": queue,
        "orchestrator": read_orchestrator(now),
    }


# --------------------------------------------------------------------------
# template handlers
# --------------------------------------------------------------------------
def h_service_start(params):
    unit = params["unit"]
    if unit not in C.SERVICE_STARTABLE:
        raise JobError("unit_not_startable")
    rc, out, err = run_cmd([SYSTEMCTL, "start", unit], 30)
    if rc != 0:
        raise JobError("systemctl_start_failed rc=%d %s" % (rc, _short(err)))
    ok, reason = _stability_after_restart(unit, duration=15.0)
    if not ok:
        raise JobError("start_unstable: %s" % reason)
    return {"unit": unit, "action": "start", "detail": reason, "stability_seconds": 15}


def h_service_restart(params):
    unit = params["unit"]
    if unit not in C.SERVICE_STARTABLE:
        raise JobError("unit_not_startable")
    rc, out, err = run_cmd([SYSTEMCTL, "restart", unit], 30)
    if rc != 0:
        raise JobError("systemctl_restart_failed rc=%d %s" % (rc, _short(err)))
    ok, reason = _stability_after_restart(unit, duration=15.0)
    if not ok:
        raise JobError("restart_unstable: %s" % reason)
    return {"unit": unit, "action": "restart", "detail": reason, "stability_seconds": 15}


def h_service_stop(params):
    unit = params["unit"]
    if unit not in C.SERVICE_STOPPABLE:
        raise JobError("unit_not_stoppable")
    rc, out, err = run_cmd([SYSTEMCTL, "stop", unit], 30)
    if rc != 0:
        raise JobError("systemctl_stop_failed rc=%d %s" % (rc, _short(err)))
    st = _wait_stopped(unit, duration=3.0)
    return {"unit": unit, "action": "stop", **st}


def h_collect_refresh(params):
    before = _read_stats_json()
    m0 = _mtime(STATS_JSON)
    rc, out, err = run_cmd([SYSTEMCTL, "start", "--wait", "rts-stats-collect.service"], 40)
    after = _read_stats_json()
    m1 = _mtime(STATS_JSON)
    if rc != 0:
        raise JobError("collect_start_failed rc=%d %s" % (rc, _short(err)))
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise JobError("stats_json_unreadable")
    b_ts = before.get("generated_ts")
    a_ts = after.get("generated_ts")
    if not (isinstance(a_ts, (int, float)) and isinstance(b_ts, (int, float)) and a_ts > b_ts):
        raise JobError("generated_ts_not_advanced: before=%s after=%s" % (b_ts, a_ts))
    if not (m0 is not None and m1 is not None and m1 > m0):
        raise JobError("data_json_mtime_not_updated")
    return {
        "before_generated_ts": b_ts,
        "after_generated_ts": a_ts,
        "mtime_before": m0,
        "mtime_after": m1,
        "generated_at": after.get("generated_at"),
    }


def _tail_file(path, n):
    back = 0
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        back = min(size, 512 * 1024)
        f.seek(size - back)
        data = f.read()
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    if back > 0 and len(lines) > 1:
        lines = lines[1:]  # drop possibly partial first line
    if len(lines) > n:
        lines = lines[-n:]
    return "\n".join(lines) + ("\n" if lines else "")


def h_log_tail(params):
    key = params["log_key"]
    lines = params["lines"]
    if key == "collector":
        rc, out, err = run_cmd(
            [JOURNALCTL, "--no-pager", "-u", "rts-stats-collect.service", "-n", str(lines)], 10
        )
        if rc != 0 and not out:
            raise JobError("journalctl_failed rc=%d %s" % (rc, _short(err)))
        text = out
        exists = True
        source = "journalctl --no-pager -u rts-stats-collect.service -n %d" % lines
    else:
        path = C.LOG_KEYS[key]
        source = path
        exists = os.path.exists(path)
        if not exists:
            raise JobError("log_missing: %s" % path)
        text = _tail_file(path, lines)
    text, truncated = C.truncate_tail(text, C.TEXT_LIMIT)
    return {
        "log_key": key,
        "source": source,
        "exists": exists,
        "lines": lines,
        "truncated": truncated,
        "text": text,
    }


def _write_dropin(content):
    os.makedirs(ARENA_DROPIN_DIR, exist_ok=True)
    tmp = ARENA_DROPIN + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    os.chmod(tmp, 0o644)
    os.replace(tmp, ARENA_DROPIN)


def _daemon_reload():
    rc, out, err = run_cmd([SYSTEMCTL, "daemon-reload"], 20)
    if rc != 0:
        raise JobError("daemon_reload_failed rc=%d %s" % (rc, _short(err)))


def _rollback_arena(prev_dropin):
    try:
        if prev_dropin is None:
            if os.path.exists(ARENA_DROPIN):
                os.remove(ARENA_DROPIN)
            try:
                os.rmdir(ARENA_DROPIN_DIR)
            except OSError:
                pass
        else:
            _write_dropin(prev_dropin)
        _daemon_reload()
        log_off = os.path.getsize(ARENA_LOG) if os.path.exists(ARENA_LOG) else 0
        rc, out, err = run_cmd([SYSTEMCTL, "restart", ARENA_UNIT_NAME], 30)
        if rc != 0:
            return False, "rollback_restart_failed rc=%d %s" % (rc, _short(err))
        ok, reason = _stability_after_restart(
            ARENA_UNIT_NAME, duration=20.0, log_path=ARENA_LOG, log_offset=log_off
        )
        if not ok:
            return False, "rollback_stability_failed: %s" % reason
        return True, "rolled_back"
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def h_arena_switch_model(params):
    target = params["model"]
    if not C.MODEL_RE.match(target):
        raise JobError("invalid_model_name")
    target_dir = os.path.join(MODEL_DIR_BASE, target)
    if not os.path.isdir(target_dir) or not model_has_files(target_dir):
        raise JobError("model_not_found: %s (missing dir or model files)" % target)

    cfg = parse_arena_config()
    if not cfg["ok"]:
        raise JobError("parse_unit_failed: cannot parse --models/Environment from unit")
    before_path = cfg["model_path"]
    before_env = cfg["volcano_path"]
    before_model = os.path.basename(before_path.rstrip("/"))

    # keep path form (absolute vs relative) of the existing unit
    if before_path.startswith("/"):
        base_dir = os.path.dirname(before_path.rstrip("/"))
        new_path = (base_dir.rstrip("/") + "/" + target) if base_dir else ("/" + target)
    else:
        d = os.path.dirname(before_path)
        new_path = (d + "/" + target) if d else target
    if before_env.startswith("/"):
        env_dir = os.path.dirname(before_env.rstrip("/"))
        new_env = (env_dir.rstrip("/") + "/" + target) if env_dir else ("/" + target)
    else:
        env_dir = os.path.dirname(before_env)
        new_env = (env_dir + "/" + target) if env_dir else target

    before = {
        "model": before_model,
        "path": before_path,
        "env": before_env,
        "source": "dropin" if cfg["from_dropin"] else "unit",
    }
    after = {"model": target, "path": new_path, "env": new_env}

    if before_model == target and os.path.basename(before_env.rstrip("/")) == target:
        return {"already_current": True, "current_model": target, "before": before}

    if before_path == new_path and before_env == new_env:
        return {"already_current": True, "current_model": target, "before": before}

    new_exec = cfg["exec_start"].replace(before_path, new_path)
    if new_exec == cfg["exec_start"]:
        raise JobError("execstart_replace_failed: --models path not found in ExecStart")
    dropin = (
        "# Managed by rts-panel-worker (arena.switch_model)\n"
        "[Service]\n"
        "Environment=RULE_SPECIALIST_VOLCANO=%s\n"
        "ExecStart=\n"
        "ExecStart=%s\n" % (new_env, new_exec)
    )

    # backup previous drop-in (first-seen original kept in backup dir)
    prev_dropin = None
    if os.path.exists(ARENA_DROPIN):
        try:
            with open(ARENA_DROPIN, "r", encoding="utf-8") as f:
                prev_dropin = f.read()
        except Exception:
            prev_dropin = None
        try:
            bdir = os.path.join(BACKUP_DIR, "arena_dropin_before")
            os.makedirs(bdir, exist_ok=True)
            bpath = os.path.join(bdir, "panel-model.conf")
            if not os.path.exists(bpath):
                shutil.copy2(ARENA_DROPIN, bpath)
        except Exception:
            pass

    log_off = os.path.getsize(ARENA_LOG) if os.path.exists(ARENA_LOG) else 0
    try:
        _write_dropin(dropin)
        _daemon_reload()
        p = svc_show(ARENA_UNIT_NAME, ["ExecStart", "Environment", "DropInPaths", "FragmentPath"])
        if new_path not in (p.get("ExecStart") or ""):
            raise JobError("show_execstart_mismatch")
        if ("RULE_SPECIALIST_VOLCANO=" + new_env) not in (p.get("Environment") or ""):
            raise JobError("show_environment_mismatch")
        rc, out, err = run_cmd([SYSTEMCTL, "restart", ARENA_UNIT_NAME], 30)
        if rc != 0:
            raise JobError("restart_failed rc=%d %s" % (rc, _short(err)))
        ok, reason = _stability_after_restart(
            ARENA_UNIT_NAME, duration=20.0, log_path=ARENA_LOG, log_offset=log_off
        )
        if not ok:
            raise JobError("stability_failed: %s" % reason)
    except Exception as e:
        reason = str(e) if isinstance(e, JobError) else ("%s: %s" % (type(e).__name__, e))
        rb_ok, rb_reason = _rollback_arena(prev_dropin)
        if rb_ok:
            raise JobError("switch_failed_rolled_back: %s" % reason)
        raise JobError("switch_and_rollback_failed: %s / rollback: %s" % (reason, rb_reason))

    return {
        "before": before,
        "after": after,
        "verified_at": C.iso(time.time()),
        "stability_seconds": 20,
        "already_current": False,
    }


HANDLERS = {
    "service.start": h_service_start,
    "service.stop": h_service_stop,
    "service.restart": h_service_restart,
    "arena.switch_model": h_arena_switch_model,
    "collect.refresh": h_collect_refresh,
    "log.tail": h_log_tail,
}


# --------------------------------------------------------------------------
# worker core
# --------------------------------------------------------------------------
class Worker:
    def __init__(self):
        self.active_job = None
        self.active_lock = threading.Lock()
        self.stop_flag = False
        self.last_hb = 0.0

    def _write_snapshot(self, snap):
        db().execute(
            "INSERT INTO snapshots(key, payload_json, updated_at) VALUES('status',?,?)"
            " ON CONFLICT(key) DO UPDATE SET payload_json=excluded.payload_json, updated_at=excluded.updated_at",
            (json.dumps(snap, ensure_ascii=False), time.time()),
        )

    def _hb_loop(self):
        last_snap = 0.0
        while not self.stop_flag:
            now = time.time()
            try:
                with self.active_lock:
                    job = self.active_job
                if job is not None and (now - max(self.last_hb, job["started"])) >= 5.0:
                    db().execute(
                        "UPDATE jobs SET lease_expires_at=? WHERE id=? AND status='running'",
                        (now + 30.0, job["id"]),
                    )
                    self.last_hb = now
                if now - last_snap >= 3.0:
                    self._write_snapshot(build_snapshot(now))
                    last_snap = now
            except Exception:
                traceback.print_exc()
                _reset_db()
            time.sleep(0.5)

    def _claim(self):
        conn = db()
        now = time.time()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY id ASC LIMIT 1"
            ).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return None
            cur = conn.execute(
                "UPDATE jobs SET status='running', started_at=?, worker_id=?, lease_expires_at=?"
                " WHERE id=? AND status='queued'",
                (now, WORKER_ID, now + 30.0, row["id"]),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                return None
            conn.execute("COMMIT")
            d = dict(row)
            d["status"] = "running"
            d["started_at"] = now
            return d
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise

    def _reap(self, all_running=False):
        conn = db()
        now = time.time()
        if all_running:
            rows = conn.execute("SELECT * FROM jobs WHERE status='running'").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status='running' AND lease_expires_at IS NOT NULL"
                " AND lease_expires_at < ?",
                (now,),
            ).fetchall()
        for r in rows:
            with self.active_lock:
                if self.active_job is not None and r["id"] == self.active_job["id"]:
                    continue
            err = (r["error_text"] or "")
            err = (err + "; lease_expired").strip("; ")[:C.ERROR_TEXT_LIMIT]
            conn.execute(
                "UPDATE jobs SET status='failed', finished_at=?, lease_expires_at=NULL, error_text=?"
                " WHERE id=? AND status='running'",
                (now, err, r["id"]),
            )
            try:
                C.write_audit(
                    conn, "job_result", operator=r["operator"], remote_ip=r["remote_ip"],
                    template=r["template"], job_id=r["id"], result="failed",
                    detail="lease_expired",
                )
            except Exception:
                pass

    def _cleanup(self):
        conn = db()
        now = time.time()
        conn.execute(
            "DELETE FROM jobs WHERE status IN ('done','failed','rejected','canceled')"
            " AND finished_at IS NOT NULL AND finished_at < ?",
            (now - 90 * 86400,),
        )
        conn.execute("DELETE FROM audit_log WHERE ts < ?", (now - 180 * 86400,))
        conn.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (now - 7 * 86400,))
        conn.execute("DELETE FROM rate_events WHERE ts < ?", (now - 7 * 86400,))
        conn.execute(
            "DELETE FROM confirm_tokens WHERE (used_at IS NULL AND expires_at < ?)"
            " OR (used_at IS NOT NULL AND used_at < ?)",
            (now - 86400, now - 7 * 86400),
        )

    def _execute(self, job):
        tpl = job["template"]
        t0 = time.time()
        try:
            params = json.loads(job["params_json"])
            if not isinstance(params, dict):
                params = {}
        except Exception:
            params = {}
        try:
            psum = C.params_summary(tpl, params)
        except Exception:
            psum = ""
        conn = db()
        try:
            C.write_audit(
                conn, "job_start", operator=job["operator"], remote_ip=job["remote_ip"],
                template=tpl, params_summary_=psum, job_id=job["id"],
                confirm_id=job.get("confirm_id"), detail="worker=" + WORKER_ID,
            )
        except Exception:
            traceback.print_exc()

        with self.active_lock:
            self.active_job = {"id": job["id"], "started": t0}
        self.last_hb = 0.0

        status = "failed"
        result = None
        err = None
        try:
            fn = HANDLERS.get(tpl)
            if fn is None:
                raise JobError("unknown_template")
            result = fn(params)
            status = "done"
        except JobError as e:
            err = str(e)[:C.ERROR_TEXT_LIMIT]
        except subprocess.TimeoutExpired as e:
            err = ("timeout: %s" % e)[:C.ERROR_TEXT_LIMIT]
        except Exception as e:
            err = ("%s: %s" % (type(e).__name__, e))[:C.ERROR_TEXT_LIMIT]
            traceback.print_exc()
        finally:
            dur = int((time.time() - t0) * 1000)
            now = time.time()
            try:
                conn.execute(
                    "UPDATE jobs SET status=?, finished_at=?, result_json=?, error_text=?,"
                    " lease_expires_at=NULL WHERE id=?",
                    (
                        status, now,
                        json.dumps(result, ensure_ascii=False) if result is not None else None,
                        err, job["id"],
                    ),
                )
                C.write_audit(
                    conn, "job_result", operator=job["operator"], remote_ip=job["remote_ip"],
                    template=tpl, params_summary_=psum, job_id=job["id"],
                    confirm_id=job.get("confirm_id"), result=status, duration_ms=dur,
                    detail=err,
                )
            except Exception:
                traceback.print_exc()
                _reset_db()
            with self.active_lock:
                self.active_job = None

    def run(self, once=False):
        try:
            self._reap(all_running=True)
        except Exception:
            traceback.print_exc()
        try:
            self._write_snapshot(build_snapshot())
        except Exception:
            traceback.print_exc()

        if once:
            job = self._claim()
            if job:
                self._execute(job)
            try:
                self._write_snapshot(build_snapshot())
            except Exception:
                traceback.print_exc()
            return

        hb = threading.Thread(target=self._hb_loop, name="panel-hb", daemon=True)
        hb.start()
        last_reap = time.time()
        last_clean = time.time()
        while not self.stop_flag:
            try:
                now = time.time()
                if now - last_reap >= 30.0:
                    self._reap()
                    last_reap = now
                if now - last_clean >= 3600.0:
                    self._cleanup()
                    last_clean = now
                job = self._claim()
                if job:
                    self._execute(job)
                    continue
            except Exception:
                traceback.print_exc()
                _reset_db()
            time.sleep(1.0)


def main():
    once = "--once" in sys.argv[1:]
    lock_fd = None
    if not once:
        try:
            lock_fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o644)
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.ftruncate(lock_fd, 0)
            os.write(lock_fd, ("%d\n" % os.getpid()).encode())
        except OSError:
            print("[worker] another instance holds lock, exiting", flush=True)
            sys.exit(0)

    try:
        c = C.connect()
        r = c.execute("PRAGMA integrity_check").fetchone()[0]
        c.execute("PRAGMA journal_mode=DELETE")
        c.close()
        print("[worker] db integrity_check=%s" % r, flush=True)
        if r != "ok":
            print("[worker] integrity_check failed, exiting", flush=True)
            sys.exit(2)
    except Exception as e:
        print("[worker] db open failed: %s" % e, flush=True)
        traceback.print_exc()
        sys.exit(2)

    print("[worker] start id=%s once=%s" % (WORKER_ID, once), flush=True)
    w = Worker()

    def _stop(signum, frame):
        w.stop_flag = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    w.run(once=once)
    print("[worker] exit", flush=True)


if __name__ == "__main__":
    main()
