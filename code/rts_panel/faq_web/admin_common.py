# -*- coding: utf-8 -*-
"""Shared standard-library helpers for the RTS panel control plane.

Imported by BOTH:
  - www-data Flask process (admin_auth.py / admin_views.py)
  - root worker process (worker.py, run with /opt/rts_faq_web/venv/bin/python)

Only standard-library imports are allowed in this module.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

TZ_CN = timezone(timedelta(hours=8))

OPT_DIR = "/opt/rts_faq_web"
DEFAULT_DB_PATH = "/opt/rts_faq_web/data/panel.db"

RULE_AGENT_DIR = "/root/rw/rule_agent"
MODEL_RE = re.compile(r"^models_[a-z0-9_]+$")
MODEL_MAX_LEN = 64

# ---- whitelist templates -------------------------------------------------
SERVICE_STARTABLE = ("rw-rule-arena", "rw-rule-league")
SERVICE_STOPPABLE = ("rw-rule-arena", "rw-rule-league", "rw-rule-bench")
LOG_KEYS = {
    "arena": "/root/rw/b11_live/logs/serve_rule_vs_human.log",
    "league": "/root/rw/rule_agent/logs/league.log",
    "bench": "/root/rw/rule_agent/logs/bench.log",
    "collector": None,  # journalctl -u rts-stats-collect.service
}
LOG_LINES = (50, 200, 500)

TEMPLATES = (
    "service.start",
    "service.stop",
    "service.restart",
    "arena.switch_model",
    "collect.refresh",
    "log.tail",
)
DANGEROUS_TEMPLATES = ("service.stop", "service.restart", "arena.switch_model")

AUDIT_ACTIONS = (
    "login_ok", "login_fail", "login_locked", "logout", "confirm_issue",
    "job_enqueue", "job_rejected", "job_start", "job_result", "job_cancel",
    "rate_limited",
)
JOB_STATUSES = ("queued", "running", "done", "failed", "rejected", "canceled")

TEXT_LIMIT = 131072      # 128 KB, log.tail text
ERROR_TEXT_LIMIT = 2048  # 2 KB
DETAIL_LIMIT = 500
PARAMS_SUMMARY_LIMIT = 300

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  template TEXT NOT NULL,
  params_json TEXT NOT NULL,
  params_digest TEXT NOT NULL,
  mutex_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('queued','running','done','failed','rejected','canceled')),
  confirm_id INTEGER, operator TEXT NOT NULL, remote_ip TEXT NOT NULL,
  created_at REAL NOT NULL, started_at REAL, finished_at REAL,
  worker_id TEXT, lease_expires_at REAL, result_json TEXT, error_text TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_active_mutex
  ON jobs(mutex_key) WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS ix_jobs_status_created ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS ix_jobs_created ON jobs(created_at);

CREATE TABLE IF NOT EXISTS confirm_tokens (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token_hash TEXT NOT NULL UNIQUE,
  session_digest TEXT NOT NULL,
  template TEXT NOT NULL, params_digest TEXT NOT NULL,
  operator TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL,
  used_at REAL, job_id INTEGER
);

CREATE TABLE IF NOT EXISTS login_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL, remote_ip TEXT NOT NULL, success INTEGER NOT NULL, attempted_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_fail ON login_attempts(username, remote_ip, attempted_at);

CREATE TABLE IF NOT EXISTS rate_events (
  scope TEXT NOT NULL, ident TEXT NOT NULL, ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rate_events ON rate_events(scope, ident, ts);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, operator TEXT NOT NULL, remote_ip TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN (
    'login_ok','login_fail','login_locked','logout','confirm_issue',
    'job_enqueue','job_rejected','job_start','job_result','job_cancel','rate_limited'
  )),
  template TEXT, params_summary TEXT, job_id INTEGER, confirm_id INTEGER,
  result TEXT, duration_ms INTEGER, detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit_log(ts);

CREATE TABLE IF NOT EXISTS snapshots (
  key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, updated_at REAL NOT NULL
);
"""


class ParamError(Exception):
    """Validation error carrying a stable machine error code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def now():
    return time.time()


def iso(ts):
    """Epoch seconds -> ISO 8601 string in +08:00 (or None)."""
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), TZ_CN).isoformat(timespec="seconds")


def parse_iso(s):
    """ISO 8601 string -> epoch seconds (or None)."""
    if not isinstance(s, str) or not s.strip():
        return None
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(t)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ_CN)
    return dt.timestamp()


def connect(db_path=None):
    """Open a SQLite connection (DELETE journal mode, autocommit off-manual)."""
    conn = sqlite3.connect(db_path or DEFAULT_DB_PATH, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_schema(conn):
    conn.executescript(SCHEMA_SQL)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
    except Exception:
        pass


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def params_digest(template, params):
    raw = template + "|" + canonical_json(params)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def session_digest(sid):
    return hashlib.sha256(str(sid).encode("utf-8")).hexdigest()


def token_hash(token):
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def truncate(s, limit):
    if s is None:
        return None
    s = str(s)
    if len(s) <= limit:
        return s
    return s[:limit]


def truncate_tail(s, limit):
    """Keep the last `limit` characters; returns (text, truncated)."""
    if s is None:
        s = ""
    s = str(s)
    if len(s) <= limit:
        return s, False
    return s[-limit:], True


# ---- template validation --------------------------------------------------
def normalize_params(template, params):
    """Validate and normalize params for a whitelisted template.

    Raises ParamError(code, message) on any invalid input.
    """
    if template not in TEMPLATES:
        raise ParamError("unknown_template", "template not in whitelist")
    if not isinstance(params, dict):
        raise ParamError("invalid_params", "params must be a JSON object")

    if template in ("service.start", "service.restart", "service.stop"):
        unit = params.get("unit")
        if not isinstance(unit, str) or not unit:
            raise ParamError("invalid_params", "params.unit is required")
        if template in ("service.start", "service.restart"):
            if unit == "rw-rule-bench":
                raise ParamError(
                    "bench_transient_unsupported",
                    "rw-rule-bench is a transient unit: snapshot status and stop only",
                )
            if unit not in SERVICE_STARTABLE:
                raise ParamError("invalid_params", "unit not in whitelist")
        else:
            if unit not in SERVICE_STOPPABLE:
                raise ParamError("invalid_params", "unit not in whitelist")
        return {"unit": unit}

    if template == "arena.switch_model":
        model = params.get("model")
        if (
            not isinstance(model, str)
            or len(model) > MODEL_MAX_LEN
            or not MODEL_RE.match(model)
        ):
            raise ParamError("invalid_params", "params.model must match ^models_[a-z0-9_]+$")
        return {"model": model}

    if template == "collect.refresh":
        if params:
            raise ParamError("invalid_params", "collect.refresh takes no params")
        return {}

    if template == "log.tail":
        log_key = params.get("log_key")
        lines = params.get("lines", 50)
        if log_key not in LOG_KEYS:
            raise ParamError("invalid_params", "params.log_key not in {arena,league,bench,collector}")
        if isinstance(lines, bool) or not isinstance(lines, int) or lines not in LOG_LINES:
            raise ParamError("invalid_params", "params.lines must be one of 50,200,500")
        return {"log_key": log_key, "lines": lines}

    raise ParamError("unknown_template", "template not in whitelist")


def mutex_key_for(template, params):
    """Mutex key for an already-normalized (template, params)."""
    if template in ("service.start", "service.stop", "service.restart"):
        return "unit:%s" % params["unit"]
    if template == "arena.switch_model":
        return "unit:rw-rule-arena"
    if template == "collect.refresh":
        return "collect"
    if template == "log.tail":
        return "read:%s" % secrets.token_hex(8)
    raise ParamError("unknown_template", "template not in whitelist")


def params_summary(template, params):
    """Short human-readable summary; never includes secrets."""
    if template in ("service.start", "service.stop", "service.restart"):
        s = "unit=%s" % params.get("unit", "")
    elif template == "arena.switch_model":
        s = "model=%s" % params.get("model", "")
    elif template == "collect.refresh":
        s = "refresh collector stats"
    elif template == "log.tail":
        s = "log_key=%s,lines=%s" % (params.get("log_key", ""), params.get("lines", ""))
    else:
        s = ""
    return truncate(s, PARAMS_SUMMARY_LIMIT) or ""


def is_dangerous(template):
    return template in DANGEROUS_TEMPLATES


def write_audit(conn, action, operator="-", remote_ip="-", template=None,
                params_summary_=None, job_id=None, confirm_id=None, result=None,
                duration_ms=None, detail=None, ts=None):
    """Insert one audit_log row (own autocommit statement)."""
    conn.execute(
        "INSERT INTO audit_log(ts, operator, remote_ip, action, template, params_summary,"
        " job_id, confirm_id, result, duration_ms, detail) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            ts if ts is not None else now(),
            truncate(operator or "-", 64),
            truncate(remote_ip or "-", 64),
            action,
            truncate(template, 64) if template else None,
            truncate(params_summary_, PARAMS_SUMMARY_LIMIT) if params_summary_ else None,
            job_id,
            confirm_id,
            truncate(result, 64) if result else None,
            int(duration_ms) if duration_ms is not None else None,
            truncate(detail, DETAIL_LIMIT) if detail else None,
        ),
    )


if __name__ == "__main__":
    # Manual init: python admin_common.py [db_path]
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB_PATH
    c = connect(path)
    init_schema(c)
    row = c.execute("PRAGMA journal_mode").fetchone()
    print(json.dumps({"ok": True, "db": path, "journal_mode": row[0]}))
