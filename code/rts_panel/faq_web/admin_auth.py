# -*- coding: utf-8 -*-
"""Web-process auth helpers: admin.env loading, password hash verify, login
rate-limit / lockout counters, API sliding-window limits, audit shortcuts.

Needs werkzeug (only imported by the Flask/www-data process).
"""
import hmac
import math
import os
import time

from werkzeug.security import check_password_hash, generate_password_hash

import admin_common as C

ENV_PATH = "/opt/rts_faq_web/admin.env"

# ---- login rate-limit / lockout parameters --------------------------------
USER_IP_WINDOW = 900        # 15 min
USER_IP_THRESHOLD = 5       # >= 5 failures -> lock 15 min
USER_IP_LOCK = 900

USER_GLOBAL_WINDOW = 3600   # 60 min
USER_GLOBAL_THRESHOLD = 15  # >= 15 failures -> lock 30 min
USER_GLOBAL_LOCK = 1800

LOGIN_IP_LIMIT = 5          # all login requests per IP per 60 s
LOGIN_IP_WINDOW = 60.0

API_WRITE_LIMIT = 30        # per session per 60 s
API_READ_LIMIT = 120        # per session per 60 s
API_WINDOW = 60.0

# Dummy hash used to equalize timing when the username does not match.
_DUMMY_HASH = generate_password_hash("panel-dummy-password-not-a-secret", method="scrypt")


def load_env(path=None):
    path = path or os.environ.get("PANEL_ENV", ENV_PATH)
    cfg = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def verify_credentials(cfg, username, password):
    """Constant-time-ish username compare + werkzeug scrypt hash verify."""
    stored_hash = cfg.get("ADMIN_PASSWORD_HASH", "")
    expected_user = cfg.get("ADMIN_USERNAME", "")
    if not stored_hash or not expected_user:
        try:
            check_password_hash(_DUMMY_HASH, password or "")
        except Exception:
            pass
        return False
    user_ok = hmac.compare_digest(
        (username or "").encode("utf-8"), expected_user.encode("utf-8")
    )
    pw_ok = False
    try:
        if user_ok:
            pw_ok = check_password_hash(stored_hash, password or "")
        else:
            check_password_hash(_DUMMY_HASH, password or "")
    except Exception:
        pw_ok = False
    return bool(user_ok and pw_ok)


# ---- login attempts / lockout --------------------------------------------
def login_lock_state(conn, username, remote_ip, now=None):
    """Return (locked: bool, retry_after: int, reason: str or None)."""
    now = time.time() if now is None else now
    best_retry = 0
    reason = None

    row = conn.execute(
        "SELECT COUNT(*) AS c, MAX(attempted_at) AS last FROM login_attempts"
        " WHERE username=? AND remote_ip=? AND success=0 AND attempted_at > ?",
        (username, remote_ip, now - USER_IP_WINDOW),
    ).fetchone()
    if row and row["c"] >= USER_IP_THRESHOLD and row["last"]:
        until = row["last"] + USER_IP_LOCK
        if now < until:
            best_retry = max(best_retry, int(math.ceil(until - now)))
            reason = "account_locked"

    row = conn.execute(
        "SELECT COUNT(*) AS c, MAX(attempted_at) AS last FROM login_attempts"
        " WHERE username=? AND success=0 AND attempted_at > ?",
        (username, now - USER_GLOBAL_WINDOW),
    ).fetchone()
    if row and row["c"] >= USER_GLOBAL_THRESHOLD and row["last"]:
        until = row["last"] + USER_GLOBAL_LOCK
        if now < until:
            best_retry = max(best_retry, int(math.ceil(until - now)))
            reason = "account_locked"

    if reason:
        return True, max(1, best_retry), reason
    return False, 0, None


def record_login_attempt(conn, username, remote_ip, success, now=None):
    now = time.time() if now is None else now
    conn.execute(
        "INSERT INTO login_attempts(username, remote_ip, success, attempted_at) VALUES(?,?,?,?)",
        (trunc(username, 64), trunc(remote_ip, 64), 1 if success else 0, now),
    )


def trunc(s, limit):
    s = "" if s is None else str(s)
    return s[:limit]


# ---- sliding-window rate limits (rate_events) ----------------------------
def rate_take(conn, scope, ident, limit, now=None, window=None):
    """Record one event if within limit. Returns (allowed, retry_after_seconds)."""
    now = time.time() if now is None else now
    if window is None:
        window = LOGIN_IP_WINDOW if scope == "login_ip" else API_WINDOW
    cutoff = now - window
    conn.execute(
        "DELETE FROM rate_events WHERE scope=? AND ident=? AND ts <= ?",
        (scope, ident, cutoff),
    )
    row = conn.execute(
        "SELECT COUNT(*) AS c, MIN(ts) AS oldest FROM rate_events"
        " WHERE scope=? AND ident=? AND ts > ?",
        (scope, ident, cutoff),
    ).fetchone()
    count = row["c"] if row else 0
    if count >= limit:
        oldest = row["oldest"] if row and row["oldest"] is not None else now
        retry = max(1, int(math.ceil(oldest + window - now)))
        return False, retry
    conn.execute(
        "INSERT INTO rate_events(scope, ident, ts) VALUES(?,?,?)", (scope, ident, now)
    )
    return True, 0


def audit(conn, action, operator="-", remote_ip="-", **kw):
    C.write_audit(conn, action, operator=operator, remote_ip=remote_ip, **kw)
