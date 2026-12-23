# -*- coding: utf-8 -*-
"""项目 FAQ 简易 Web（Flask）。

- 直接读取项目根目录 FAQ.md（可用环境变量 FAQ_PATH 覆盖），每次请求重新读取，
  所以在根目录改了 FAQ.md 刷新页面就生效，无需重启。
- 按 "## Q" 二级标题切分为问答条目；渲染 Markdown（表格、代码块等）。
- 页面提供：侧边问题目录、全文过滤搜索、锚点直达、原始 Markdown 下载、JSON API。
- 启动：python app.py   （默认 127.0.0.1:5050，可用 HOST/PORT 环境变量覆盖）
"""
import html
import json
import os
import re
from datetime import datetime

import markdown as md
from flask import Flask, Response, abort, render_template, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FAQ = os.path.normpath(os.path.join(BASE_DIR, "..", "FAQ.md"))
FAQ_PATH = os.environ.get("FAQ_PATH", DEFAULT_FAQ)

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

MD_EXTENSIONS = ["tables", "fenced_code", "sane_lists", "nl2br"]
ANSWER_SPLIT = re.compile(r"(?m)^##\s+(Q\d+.*?)\s*$")


def read_faq_text():
    """读取 FAQ.md 原文；不存在时返回一个占位提示。"""
    if not os.path.exists(FAQ_PATH):
        return (
            "# 项目 FAQ\n\n"
            "> 未找到 `FAQ.md`（查找路径：`%s`）。请先创建该文件，或在启动时用环境变量 "
            "`FAQ_PATH` 指定路径。\n" % FAQ_PATH
        ), False
    with open(FAQ_PATH, "r", encoding="utf-8") as f:
        return f.read(), True


def _slugify(text, idx):
    """从标题生成稳定锚点：Q1 -> q1；没有编号时退化为 qN-<idx>。"""
    m = re.search(r"Q(\d+)", text)
    if m:
        return "q%s" % m.group(1)
    return "q-%d" % idx


def parse_faq(text):
    """把 FAQ.md 切成 header（文首元信息）+ entries（逐问）。"""
    lines = text.splitlines()
    # 文首：到第一个 "## Q" 之前
    first = ANSWER_SPLIT.search(text)
    header_md = text[: first.start()] if first else text
    entries = []
    if first:
        matches = list(ANSWER_SPLIT.finditer(text))
        for i, m in enumerate(matches):
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            title = m.group(1).strip()
            body_md = text[start:end].strip()
            entries.append(
                {
                    "idx": i + 1,
                    "id": _slugify(title, i + 1),
                    "title": title,
                    "title_html": md.markdown(title, extensions=MD_EXTENSIONS),
                    "body_md": body_md,
                    "body_html": md.markdown(body_md, extensions=MD_EXTENSIONS),
                }
            )
    header_html = md.markdown(header_md, extensions=MD_EXTENSIONS)
    return header_html, entries


def _norm(s):
    return re.sub(r"\s+", "", s.lower())


def build_payload():
    text, ok = read_faq_text()
    header_html, entries = parse_faq(text)
    # 搜索用的纯文本（去 HTML 标签），供前端过滤
    for e in entries:
        plain = re.sub(r"<[^>]+>", " ", e["body_html"])
        plain = html.unescape(plain)
        e["search"] = _norm(e["title"] + " " + plain)
        e["plain"] = plain
    meta = {
        "path": FAQ_PATH,
        "exists": ok,
        "mtime": (
            datetime.fromtimestamp(os.path.getmtime(FAQ_PATH)).strftime("%Y-%m-%d %H:%M:%S")
            if ok
            else None
        ),
        "n_questions": len(entries),
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    return text, header_html, entries, meta


@app.route("/")
def index():
    text, header_html, entries, meta = build_payload()
    return render_template(
        "index.html",
        header_html=header_html,
        entries=entries,
        meta=meta,
    )


@app.route("/q/<qid>")
def question(qid):
    """单问页面（便于分享链接）。"""
    text, header_html, entries, meta = build_payload()
    hit = next((e for e in entries if e["id"] == qid), None)
    if not hit:
        abort(404)
    return render_template(
        "index.html",
        header_html=header_html,
        entries=[hit],
        meta=meta,
        single=True,
    )


@app.route("/api/faq")
def api_faq():
    """JSON：问题列表与正文（body_md / body_html）。"""
    text, header_html, entries, meta = build_payload()
    data = {
        "meta": meta,
        "header_md": text.split("## Q")[0].strip(),
        "questions": [
            {
                "id": e["id"],
                "idx": e["idx"],
                "title": e["title"],
                "body_md": e["body_md"],
                "body_html": e["body_html"],
            }
            for e in entries
        ],
    }
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2),
        mimetype="application/json; charset=utf-8",
    )


@app.route("/raw")
def raw():
    """原始 Markdown 文本（浏览器中即纯文本）。"""
    text, ok = read_faq_text()
    return Response(text, mimetype="text/markdown")


@app.route("/download")
def download():
    text, ok = read_faq_text()
    resp = Response(text, mimetype="text/markdown")
    resp.headers["Content-Disposition"] = 'attachment; filename="FAQ.md"'
    return resp


@app.route("/healthz")
def healthz():
    _, ok = read_faq_text()
    return {"ok": ok, "path": FAQ_PATH}



# --- RTS panel control plane (T-20261223-001): append-only registration ---
try:
    from admin_views import admin_bp, init_admin
    init_admin(app)
    app.register_blueprint(admin_bp)
except Exception as _admin_exc:  # pragma: no cover - never break FAQ routes
    import sys as _sys
    import traceback as _tb
    _sys.stderr.write("[admin] init failed: %r\n" % (_admin_exc,))
    _tb.print_exc()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5050"))
    print("FAQ web: http://%s:%d  (source: %s)" % (host, port, FAQ_PATH))
    app.run(host=host, port=port, debug=False)
