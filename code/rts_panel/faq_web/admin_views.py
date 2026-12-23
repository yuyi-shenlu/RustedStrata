# -*- coding: utf-8 -*-
"""Flask blueprint for the /admin control plane (www-data Web process).

Routes: /admin (page), /admin/login, /admin/logout, /admin/api/*
All state-changing API calls require session + X-CSRFToken.
"""
import hmac
import json
import os
import secrets
import sqlite3
import time
from datetime import timedelta
from functools import wraps

from flask import (
    Blueprint, current_app, g, jsonify, redirect, render_template, request,
    send_from_directory, session, make_response,
)

import admin_common as C
import admin_auth as A

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

STATUS_STALE_SECONDS = 15.0
CONFIRM_TTL_SECONDS = 120
METRIC_DEFINITIONS = {
    "note": (
        "严格门 = quality.ok ∧ checksum.passed；数据由 collect.py 生成，源文件 "
        "/var/www/stats/data.json；/root/rw/checksum_summary.jsonl 含历史跨机记录，不作为当前进度"
    ),
    "strict_pass": "严格门通过视角数 = quality.ok 与 checksum.passed 同时为 true",
    "checksum_passed": "checksum.passed 为 true 的视角数",
    "quality_ok": "quality.ok 为 true 的视角数",
    "views_dir": "已扫描到的视角目录数",
    "views_done": "采集完成的视角数",
    "in_progress": "尚未完成采集的视角数",
    "checksum_pass_rate": "checksum_passed / 有效视角",
    "quality_ok_rate": "quality_ok / 有效视角",
    "strict_pass_rate": "strict_pass / 有效视角",
    "generic": "instances/rates/system/notes 按 data.json 原结构展示，不额外推断逐目录数据",
}


def init_admin(app):
    """Attach secret/config/ProxyFix to the host Flask app (called from app.py)."""
    cfg = A.load_env()
    app.secret_key = cfg["SECRET_KEY"]
    app.config.update(
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        PANEL_CFG=cfg,
    )
    try:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=0, x_prefix=0)
    except Exception:
        pass


def _cfg():
    return current_app.config.get("PANEL_CFG") or {}


def _db():
    conn = getattr(g, "_panel_db", None)
    if conn is None:
        conn = C.connect(_cfg().get("PANEL_DB") or C.DEFAULT_DB_PATH)
        g._panel_db = conn
    return conn


@admin_bp.teardown_request
def _close_db(exc):
    conn = getattr(g, "_panel_db", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        g._panel_db = None


@admin_bp.after_request
def _security_headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/admin/api") or request.path in ("/admin/login", "/admin/logout"):
        pass
    return resp


def _client_ip():
    return request.remote_addr or "-"


def _operator():
    return session.get("user") or "-"


def _sid_digest():
    sid = session.get("sid") or ""
    return C.session_digest(sid) if sid else ""


def _ok(**kw):
    d = {"ok": True}
    d.update(kw)
    return jsonify(d)


def _err(error, message, status=400, extra=None, retry_after=None):
    d = {"ok": False, "error": error, "message": message}
    if extra:
        d.update(extra)
    resp = jsonify(d)
    resp.status_code = status
    if retry_after is not None:
        resp.headers["Retry-After"] = str(max(1, int(retry_after)))
    return resp


def _audit_safe(conn, action, operator=None, remote_ip=None, **kw):
    try:
        A.audit(conn, action, operator=operator or _operator(), remote_ip=remote_ip or _client_ip(), **kw)
    except Exception:
        pass


def _csrf_ok(provided):
    cur = session.get("csrf") or ""
    return bool(cur) and isinstance(provided, str) and bool(provided) and hmac.compare_digest(cur, provided)


def _json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    return data


def _rate_check(scope, limit):
    """Sliding-window per-session rate limit; returns a Flask response or None."""
    conn = _db()
    ident = _sid_digest()
    if not ident:
        return _err("unauthorized", "login required", 401)
    allowed, retry = A.rate_take(conn, scope, ident, limit)
    if not allowed:
        _audit_safe(conn, "rate_limited", detail=scope)
        return _err("rate_limited", "too many requests", 429, retry_after=retry)
    return None


def login_required_json(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("sid"):
            return _err("unauthorized", "login required", 401)
        return fn(*args, **kwargs)

    return wrapper


@admin_bp.before_request
def _ip_allowlist():
    allow = (_cfg().get("IP_ALLOWLIST") or "").strip()
    if not allow:
        return None
    ips = {x.strip() for x in allow.split(",") if x.strip()}
    if _client_ip() not in ips:
        if request.path.startswith("/admin/api"):
            return _err("forbidden", "ip not allowed", 403)
        return make_response("403 Forbidden", 403)


# --------------------------------------------------------------------------
# Pages & assets
# --------------------------------------------------------------------------
@admin_bp.route("/", strict_slashes=False)
def index():
    if not session.get("sid"):
        return redirect("/admin/login", code=302)
    meta = {
        "csrf": session.get("csrf", ""),
        "user": session.get("user", ""),
        "templates": list(C.TEMPLATES),
        "dangerous": list(C.DANGEROUS_TEMPLATES),
        "units": list(C.SERVICE_STOPPABLE),
        "startable": list(C.SERVICE_STARTABLE),
        "logKeys": list(C.LOG_KEYS.keys()),
        "logLines": list(C.LOG_LINES),
    }
    return render_template("admin.html", meta=meta)


@admin_bp.route("/assets/<path:filename>")
def assets(filename):
    if filename not in ("admin.css", "admin.js"):
        return make_response("404 Not Found", 404)
    return send_from_directory(os.path.join(C.OPT_DIR, "static"), filename)


@admin_bp.route("/login", methods=["GET", "POST"])
def login_page():
    cfg = _cfg()
    if request.method == "GET":
        if session.get("sid"):
            return redirect("/admin", code=302)
        if not session.get("csrf"):
            session["csrf"] = secrets.token_urlsafe(32)
        return render_template("admin_login.html", csrf=session["csrf"], error=None, error_code=None)

    cur = session.get("csrf", "")
    form_token = request.form.get("csrf_token", "")
    if not cur or not isinstance(form_token, str) or not hmac.compare_digest(cur, form_token):
        return make_response(
            render_template("admin_login.html", csrf=cur, error="表单校验失败，请刷新页面重试", error_code=None), 403
        )

    username = (request.form.get("username") or "").strip()[:128]
    password = (request.form.get("password") or "")[:256]
    ip = _client_ip()
    conn = _db()
    now = time.time()

    allowed, retry = A.rate_take(conn, "login_ip", ip, A.LOGIN_IP_LIMIT, now=now, window=A.LOGIN_IP_WINDOW)
    if not allowed:
        _audit_safe(conn, "rate_limited", username or "-", ip, detail="login_ip")
        resp = make_response(
            render_template("admin_login.html", csrf=cur, error="尝试过于频繁，请稍后再试", error_code="rate_limited"), 429
        )
        resp.headers["Retry-After"] = str(int(retry))
        return resp

    locked, retry, _reason = A.login_lock_state(conn, username, ip, now=now)
    if locked:
        _audit_safe(conn, "login_locked", username or "-", ip, detail="account_locked")
        resp = make_response(
            render_template("admin_login.html", csrf=cur, error="账号已临时锁定，请稍后再试", error_code="account_locked"), 429
        )
        resp.headers["Retry-After"] = str(int(retry))
        return resp

    if not A.verify_credentials(cfg, username, password):
        A.record_login_attempt(conn, username, ip, False, now=now)
        _audit_safe(conn, "login_fail", username or "-", ip)
        return make_response(
            render_template("admin_login.html", csrf=cur, error="账号或口令错误", error_code="login_failed"), 401
        )

    A.record_login_attempt(conn, username, ip, True, now=now)
    session.clear()
    session["sid"] = secrets.token_urlsafe(16)
    session["csrf"] = secrets.token_urlsafe(32)
    session["user"] = username
    session.permanent = True
    _audit_safe(conn, "login_ok", username, ip)
    return redirect("/admin", code=303)


@admin_bp.route("/logout", methods=["POST"])
def logout():
    if not session.get("sid"):
        return redirect("/admin/login", code=303)
    tok = request.headers.get("X-CSRFToken") or request.form.get("csrf_token") or ""
    if not _csrf_ok(tok):
        return _err("csrf_failed", "invalid csrf token", 403)
    _audit_safe(_db(), "logout", _operator(), _client_ip())
    session.clear()
    return redirect("/admin/login", code=303)


# --------------------------------------------------------------------------
# Read APIs
# --------------------------------------------------------------------------
def _snapshot_payload():
    conn = _db()
    row = conn.execute("SELECT payload_json, updated_at FROM snapshots WHERE key='status'").fetchone()
    if not row:
        return None, None
    try:
        return json.loads(row["payload_json"]), row["updated_at"]
    except Exception:
        return None, None


def _snapshot_arena(conn):
    row = conn.execute("SELECT payload_json FROM snapshots WHERE key='status'").fetchone()
    if not row:
        return {}
    try:
        return (json.loads(row["payload_json"]) or {}).get("arena", {}) or {}
    except Exception:
        return {}


@admin_bp.route("/api/status")
@login_required_json
def api_status():
    rl = _rate_check("api_read", A.API_READ_LIMIT)
    if rl is not None:
        return rl
    payload, updated_at = _snapshot_payload()
    if not payload or updated_at is None:
        return _err("snapshots_unavailable", "worker snapshot not ready", 503)
    stale = (time.time() - float(updated_at)) > STATUS_STALE_SECONDS
    return _ok(
        generated_at=payload.get("generated_at") or C.iso(updated_at),
        stale=bool(stale),
        services=payload.get("services", []),
        collector=payload.get("collector", {}),
        arena=payload.get("arena", {}),
        queue=payload.get("queue", {}),
        orchestrator=payload.get("orchestrator", {"available": False}),
    )


@admin_bp.route("/api/metrics")
@login_required_json
def api_metrics():
    path = "/var/www/stats/data.json"
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        mtime = os.path.getmtime(path)
    except Exception:
        return _err("metrics_unavailable", "stats data.json not readable", 503)
    if not isinstance(data, dict):
        return _err("metrics_unavailable", "stats data.json malformed", 503)
    resp = dict(data)
    resp["ok"] = True
    resp["source"] = path
    resp["mtime"] = C.iso(mtime)
    resp["definitions"] = METRIC_DEFINITIONS
    return jsonify(resp)


def _duration_ms(row):
    if row["started_at"] is not None and row["finished_at"] is not None:
        return int((row["finished_at"] - row["started_at"]) * 1000)
    return None


def _job_brief(row):
    try:
        params = json.loads(row["params_json"])
    except Exception:
        params = {}
    try:
        summary = C.params_summary(row["template"], params if isinstance(params, dict) else {})
    except Exception:
        summary = ""
    return {
        "id": row["id"],
        "template": row["template"],
        "status": row["status"],
        "params_summary": summary,
        "operator": row["operator"],
        "remote_ip": row["remote_ip"],
        "created_at": C.iso(row["created_at"]),
        "created_ts": row["created_at"],
        "started_at": C.iso(row["started_at"]),
        "finished_at": C.iso(row["finished_at"]),
        "duration_ms": _duration_ms(row),
    }


@admin_bp.route("/api/jobs")
@login_required_json
def api_jobs_list():
    rl = _rate_check("api_read", A.API_READ_LIMIT)
    if rl is not None:
        return rl
    status_f = request.args.get("status", "").strip()
    template_f = request.args.get("template", "").strip()
    if status_f and status_f not in C.JOB_STATUSES:
        return _err("invalid_params", "unknown status filter", 400)
    if template_f and template_f not in C.TEMPLATES:
        return _err("invalid_params", "unknown template filter", 400)
    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        return _err("invalid_params", "limit must be integer", 400)
    if limit < 1 or limit > 200:
        return _err("invalid_params", "limit must be 1..200", 400)

    clauses = []
    args = []
    if status_f:
        clauses.append("status=?")
        args.append(status_f)
    if template_f:
        clauses.append("template=?")
        args.append(template_f)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    conn = _db()
    total = conn.execute("SELECT COUNT(*) AS c FROM jobs" + where, args).fetchone()["c"]
    rows = conn.execute(
        "SELECT * FROM jobs" + where + " ORDER BY id DESC LIMIT ?", args + [limit]
    ).fetchall()
    return _ok(jobs=[_job_brief(r) for r in rows], total=total)


@admin_bp.route("/api/jobs/<int:job_id>")
@login_required_json
def api_job_detail(job_id):
    rl = _rate_check("api_read", A.API_READ_LIMIT)
    if rl is not None:
        return rl
    row = _db().execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        return _err("not_found", "job not found", 404)
    job = _job_brief(row)
    try:
        job["params"] = json.loads(row["params_json"])
    except Exception:
        job["params"] = None
    job["confirm_id"] = row["confirm_id"]
    job["worker_id"] = row["worker_id"]
    result = None
    if row["result_json"]:
        try:
            result = json.loads(row["result_json"])
        except Exception:
            result = None
    return _ok(job=job, result=result, error_text=row["error_text"])


@admin_bp.route("/api/audit")
@login_required_json
def api_audit():
    rl = _rate_check("api_read", A.API_READ_LIMIT)
    if rl is not None:
        return rl
    action = request.args.get("action", "").strip()
    if action and action not in C.AUDIT_ACTIONS:
        return _err("invalid_params", "unknown action filter", 400)

    def _parse_ts(v):
        if v is None or v == "":
            return None
        try:
            return float(v)
        except ValueError:
            return C.parse_iso(v)

    t_from = _parse_ts(request.args.get("from"))
    t_to = _parse_ts(request.args.get("to"))
    if request.args.get("from") and t_from is None:
        return _err("invalid_params", "invalid from", 400)
    if request.args.get("to") and t_to is None:
        return _err("invalid_params", "invalid to", 400)
    try:
        limit = int(request.args.get("limit", "100"))
    except ValueError:
        return _err("invalid_params", "limit must be integer", 400)
    if limit < 1 or limit > 500:
        return _err("invalid_params", "limit must be 1..500", 400)

    clauses = []
    args = []
    if action:
        clauses.append("action=?")
        args.append(action)
    if t_from is not None:
        clauses.append("ts>=?")
        args.append(t_from)
    if t_to is not None:
        clauses.append("ts<=?")
        args.append(t_to)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = _db().execute(
        "SELECT * FROM audit_log" + where + " ORDER BY ts DESC, id DESC LIMIT ?", args + [limit]
    ).fetchall()
    items = []
    for r in rows:
        items.append({
            "id": r["id"],
            "ts": C.iso(r["ts"]),
            "ts_epoch": r["ts"],
            "operator": r["operator"],
            "remote_ip": r["remote_ip"],
            "action": r["action"],
            "template": r["template"],
            "params_summary": r["params_summary"],
            "job_id": r["job_id"],
            "confirm_id": r["confirm_id"],
            "result": r["result"],
            "duration_ms": r["duration_ms"],
            "detail": r["detail"],
        })
    return _ok(items=items)


# --------------------------------------------------------------------------
# Write APIs
# --------------------------------------------------------------------------
def _csrf_guard():
    tok = request.headers.get("X-CSRFToken") or ""
    if not _csrf_ok(tok):
        _audit_safe(_db(), "job_rejected", detail="csrf_failed")
        return _err("csrf_failed", "invalid csrf token", 403)
    return None


def _existing_active_job(conn, mkey):
    return conn.execute(
        "SELECT id FROM jobs WHERE mutex_key=? AND status IN ('queued','running') LIMIT 1", (mkey,)
    ).fetchone()


def _enqueue_job(template, raw_params, confirm_token, operator, remote_ip):
    """Validate + atomically enqueue. Returns (status_code, body_dict)."""
    conn = _db()
    if not isinstance(template, str) or template not in C.TEMPLATES:
        _audit_safe(conn, "job_rejected", operator, remote_ip, detail="unknown_template")
        return 400, {"ok": False, "error": "unknown_template", "message": "template not in whitelist"}
    try:
        params = C.normalize_params(template, raw_params if raw_params is not None else {})
    except C.ParamError as e:
        _audit_safe(conn, "job_rejected", operator, remote_ip, template=template, detail=e.code)
        return 400, {"ok": False, "error": e.code, "message": e.message}

    mkey = C.mutex_key_for(template, params)
    pd = C.params_digest(template, params)
    psum = C.params_summary(template, params)
    dangerous = C.is_dangerous(template)
    now = time.time()
    sid_dig = _sid_digest()

    if dangerous and (not isinstance(confirm_token, str) or not confirm_token):
        _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                    params_summary_=psum, detail="confirm_required")
        return 403, {"ok": False, "error": "confirm_required", "message": "confirm_token required for dangerous template"}

    confirm_id = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        if dangerous:
            th = C.token_hash(confirm_token)
            trow = conn.execute("SELECT * FROM confirm_tokens WHERE token_hash=?", (th,)).fetchone()
            reason = None
            if trow is None:
                reason = "confirm_invalid"
            elif trow["used_at"] is not None:
                reason = "confirm_used"
            elif trow["expires_at"] <= now:
                reason = "confirm_expired"
            elif not sid_dig or not hmac.compare_digest(trow["session_digest"], sid_dig):
                reason = "confirm_session_mismatch"
            elif trow["template"] != template or trow["params_digest"] != pd:
                reason = "confirm_params_mismatch"
            if reason:
                conn.execute("ROLLBACK")
                _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                            params_summary_=psum, detail=reason)
                return 403, {"ok": False, "error": reason, "message": "confirm token invalid"}
            confirm_id = trow["id"]

        existing = _existing_active_job(conn, mkey)
        if existing:
            conn.execute("ROLLBACK")
            _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                        params_summary_=psum, detail="mutex_busy")
            return 409, {"ok": False, "error": "mutex_busy", "message": "another job holds this mutex",
                         "existing_job_id": existing["id"]}

        try:
            cur = conn.execute(
                "INSERT INTO jobs(template, params_json, params_digest, mutex_key, status,"
                " confirm_id, operator, remote_ip, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (template, C.canonical_json(params), pd, mkey, "queued", confirm_id,
                 operator, remote_ip, now),
            )
            job_id = cur.lastrowid
        except sqlite3.IntegrityError:
            conn.execute("ROLLBACK")
            r2 = _existing_active_job(conn, mkey)
            _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                        params_summary_=psum, detail="mutex_busy")
            body = {"ok": False, "error": "mutex_busy", "message": "another job holds this mutex"}
            if r2:
                body["existing_job_id"] = r2["id"]
            return 409, body

        if dangerous:
            cur = conn.execute(
                "UPDATE confirm_tokens SET used_at=?, job_id=? WHERE id=? AND used_at IS NULL",
                (now, job_id, confirm_id),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                            params_summary_=psum, detail="confirm_used")
                return 403, {"ok": False, "error": "confirm_used", "message": "confirm token already used"}
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise

    _audit_safe(conn, "job_enqueue", operator, remote_ip, template=template,
                params_summary_=psum, job_id=job_id, confirm_id=confirm_id)
    return 202, {"ok": True, "job_id": job_id, "status": "queued"}

@admin_bp.route("/api/confirm", methods=["POST"])
@login_required_json
def api_confirm():
    cg = _csrf_guard()
    if cg is not None:
        return cg
    rl = _rate_check("api_write", A.API_WRITE_LIMIT)
    if rl is not None:
        return rl
    body = _json_body()
    if body is None:
        return _err("invalid_params", "JSON body required", 400)
    template = body.get("template")
    params = body.get("params", {})
    conn = _db()
    operator = _operator()
    remote_ip = _client_ip()
    if not isinstance(template, str) or template not in C.TEMPLATES:
        _audit_safe(conn, "job_rejected", operator, remote_ip, detail="unknown_template")
        return _err("unknown_template", "template not in whitelist", 400)
    try:
        norm = C.normalize_params(template, params)
    except C.ParamError as e:
        _audit_safe(conn, "job_rejected", operator, remote_ip, template=template, detail=e.code)
        return _err(e.code, e.message, 400)
    if not C.is_dangerous(template):
        _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                    detail="confirm_not_required")
        return _err("confirm_not_required", "confirm only issued for dangerous templates", 400)

    mkey = C.mutex_key_for(template, norm)
    pd = C.params_digest(template, norm)
    psum = C.params_summary(template, norm)
    existing = _existing_active_job(conn, mkey)
    if existing:
        _audit_safe(conn, "job_rejected", operator, remote_ip, template=template,
                    params_summary_=psum, detail="mutex_busy")
        return _err("mutex_busy", "another job holds this mutex", 409,
                    extra={"existing_job_id": existing["id"]})

    now = time.time()
    token = secrets.token_urlsafe(24)
    expires = now + CONFIRM_TTL_SECONDS
    cur = conn.execute(
        "INSERT INTO confirm_tokens(token_hash, session_digest, template, params_digest,"
        " operator, created_at, expires_at) VALUES(?,?,?,?,?,?,?)",
        (C.token_hash(token), _sid_digest(), template, pd, operator, now, expires),
    )
    confirm_id = cur.lastrowid
    _audit_safe(conn, "confirm_issue", operator, remote_ip, template=template,
                params_summary_=psum, confirm_id=confirm_id)
    arena = _snapshot_arena(conn)
    return _ok(
        confirm_token=token,
        confirm_id=confirm_id,
        expires_at=C.iso(expires),
        expires_in=CONFIRM_TTL_SECONDS,
        template=template,
        params_summary=psum,
        current_model=arena.get("current_model"),
        last_archive_at=arena.get("last_archive_at"),
    )


@admin_bp.route("/api/jobs", methods=["POST"])
@login_required_json
def api_jobs_create():
    cg = _csrf_guard()
    if cg is not None:
        return cg
    rl = _rate_check("api_write", A.API_WRITE_LIMIT)
    if rl is not None:
        return rl
    body = _json_body()
    if body is None:
        return _err("invalid_params", "JSON body required", 400)
    template = body.get("template")
    params = body.get("params", {})
    token = body.get("confirm_token")
    code, payload = _enqueue_job(template, params, token, _operator(), _client_ip())
    resp = jsonify(payload)
    resp.status_code = code
    return resp


@admin_bp.route("/api/jobs/<int:job_id>/cancel", methods=["POST"])
@login_required_json
def api_job_cancel(job_id):
    cg = _csrf_guard()
    if cg is not None:
        return cg
    rl = _rate_check("api_write", A.API_WRITE_LIMIT)
    if rl is not None:
        return rl
    conn = _db()
    operator = _operator()
    remote_ip = _client_ip()
    now = time.time()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            return _err("not_found", "job not found", 404)
        if row["status"] != "queued":
            conn.execute("ROLLBACK")
            _audit_safe(conn, "job_rejected", operator, remote_ip, template=row["template"],
                        job_id=job_id, detail="not_cancelable")
            return _err("not_cancelable", "only queued job can be canceled", 409)
        conn.execute(
            "UPDATE jobs SET status='canceled', finished_at=? WHERE id=? AND status='queued'",
            (now, job_id),
        )
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    _audit_safe(conn, "job_cancel", operator, remote_ip, template=row["template"], job_id=job_id)
    return _ok(id=job_id, status="canceled")


@admin_bp.route("/api/collect/refresh", methods=["POST"])
@login_required_json
def api_collect_refresh():
    cg = _csrf_guard()
    if cg is not None:
        return cg
    rl = _rate_check("api_write", A.API_WRITE_LIMIT)
    if rl is not None:
        return rl
    code, payload = _enqueue_job("collect.refresh", {}, None, _operator(), _client_ip())
    resp = jsonify(payload)
    resp.status_code = code
    return resp
