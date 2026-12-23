/* RTS panel control plane - frontend logic (vanilla JS, no deps) */
(function () {
  "use strict";

  const META = JSON.parse(document.getElementById("panel-meta").textContent);
  const CSRF = META.csrf || "";
  const DANGEROUS = new Set(META.dangerous || []);
  const STARTABLE = new Set(META.startable || []);
  const AUDIT_ACTIONS = [
    "login_ok", "login_fail", "login_locked", "logout", "confirm_issue",
    "job_enqueue", "job_rejected", "job_start", "job_result", "job_cancel", "rate_limited"
  ];

  let currentTab = "ops";
  let pendingApprove = null;
  let statusCache = null;
  let watchTimer = null;
  let errTimer = null;

  const $ = (id) => document.getElementById(id);

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    return String(iso).replace("T", " ").replace(/\+08:00$/, "");
  }

  function fmtBytes(n) {
    if (n == null) return "—";
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB";
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n >= 1024) return (n / 1024).toFixed(0) + " KB";
    return n + " B";
  }

  function fmtMs(ms) {
    if (ms == null) return "—";
    if (ms >= 1000) return (ms / 1000).toFixed(1) + " s";
    return ms + " ms";
  }

  function showError(msg) {
    const el = $("global-error");
    el.textContent = msg;
    el.hidden = false;
    if (errTimer) clearTimeout(errTimer);
    errTimer = setTimeout(() => { el.hidden = true; }, 12000);
  }

  function handleApiError(d) {
    if (!d) return;
    let msg = (d.error || "error") + ": " + (d.message || "");
    if (d.existing_job_id) msg += "（进行中任务 #" + d.existing_job_id + "，请等待其完成）";
    if (d.retry_after) msg += "（" + d.retry_after + "s 后重试）";
    showError(msg);
  }

  async function api(method, path, body) {
    const opts = { method: method, headers: { "X-CSRFToken": CSRF }, credentials: "same-origin" };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      return { ok: false, error: "network", message: String(e) };
    }
    if (res.status === 401) {
      location.href = "/admin/login";
      throw new Error("unauthorized");
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* ignore */ }
    if (!data || typeof data !== "object") {
      data = { ok: false, error: "bad_response", message: "HTTP " + res.status };
    }
    data._status = res.status;
    return data;
  }

  // ---------------- tabs ----------------
  function switchTab(name) {
    currentTab = name;
    document.querySelectorAll("#tabs .tab[data-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === name);
    });
    document.querySelectorAll("section.panel").forEach((p) => {
      p.hidden = p.dataset.panel !== name;
    });
    if (name === "ops") { refreshStatus(); refreshJobs(); }
    if (name === "collect") { refreshMetrics(); }
    if (name === "audit") { refreshAudit(); }
  }

  document.querySelectorAll("#tabs .tab[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // ---------------- status ----------------
  function card(k, vHtml, sHtml, small) {
    return '<div class="card"><div class="k">' + esc(k) + '</div>' +
      '<div class="v' + (small ? ' small' : '') + '">' + vHtml + '</div>' +
      '<div class="s">' + (sHtml || "") + '</div></div>';
  }

  function renderCards(d) {
    const arena = d.arena || {};
    const q = d.queue || {};
    const col = d.collector || {};
    const orch = d.orchestrator || {};
    let html = "";
    html += card("快照时间", esc(fmtTime(d.generated_at)),
      d.stale ? '<span class="badge badge-warn">stale</span>' : '<span class="badge badge-ok">fresh</span>');
    html += card("arena 当前模型", '<span class="mono">' + esc(arena.current_model || "unknown") + "</span>",
      "source: " + esc(arena.source || "unknown"), true);
    html += card("最近归档", '<span class="mono">' + esc(arena.last_archive_at ? fmtTime(arena.last_archive_at) : "—") + "</span>",
      arena.last_archive_g != null ? ("g" + esc(arena.last_archive_g)) : "未找到 g<N> 目录", true);
    html += card("任务队列", String(q.queued == null ? 0 : q.queued) + " / " + String(q.running == null ? 0 : q.running),
      "queued / running · 24h failed: " + esc(q.failed_24h == null ? 0 : q.failed_24h));
    const timerBadge = col.timer_active === "active"
      ? '<span class="badge badge-ok">active</span>'
      : '<span class="badge badge-bad">' + esc(col.timer_active || "unknown") + "</span>";
    html += card("采集计时器", timerBadge,
      "data.json: " + esc(fmtTime(col.generated_at || null)) +
      (col.generated_ts ? " · ts=" + esc(col.generated_ts) : "") +
      "<br>last_run: " + esc(fmtTime(col.last_run || null)), true);
    let orchHtml;
    if (!orch.available) orchHtml = '<span class="badge badge-muted">不可用</span>';
    else if (orch.stale) orchHtml = '<span class="badge badge-warn">陈旧</span>';
    else orchHtml = '<span class="badge badge-ok">正常</span>';
    html += card("orchestrator", orchHtml,
      "updatedAt: " + esc(orch.updated_at || "—"), true);
    $("cards").innerHTML = html;

    const sel = $("model-select");
    const prev = sel.value;
    const models = (arena.available_models || []).slice();
    if (arena.current_model && arena.current_model !== "unknown" && models.indexOf(arena.current_model) === -1) {
      models.unshift(arena.current_model);
    }
    sel.innerHTML = models.map((m) => {
      const cur = (m === arena.current_model) ? "（当前）" : "";
      return '<option value="' + esc(m) + '">' + esc(m + cur) + "</option>";
    }).join("");
    if (prev && models.indexOf(prev) !== -1) sel.value = prev;
    $("switch-model-btn").disabled = !sel.value;
  }

  function renderServices(services) {
    const tbody = document.querySelector("#svc-table tbody");
    if (!services || !services.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty">无快照数据</td></tr>';
      return;
    }
    tbody.innerHTML = services.map((s) => {
      const active = s.active === "active";
      const badge = active
        ? '<span class="badge badge-ok">active</span>'
        : '<span class="badge badge-bad">' + esc(s.active || "unknown") + "</span>";
      const canStart = STARTABLE.has(s.unit);
      const btnStart = '<button class="btn btn-small" data-act="service.start" data-unit="' + esc(s.unit) + '"' +
        (canStart ? "" : ' disabled title="transient 单元不支持启动"') + ">启动</button>";
      const btnRestart = '<button class="btn btn-small" data-act="service.restart" data-unit="' + esc(s.unit) + '"' +
        (canStart ? "" : ' disabled title="transient 单元不支持重启"') + ">重启</button>";
      const btnStop = '<button class="btn btn-small btn-danger" data-act="service.stop" data-unit="' + esc(s.unit) + '">停止</button>';
      return "<tr>" +
        '<td class="mono">' + esc(s.unit) + "</td>" +
        "<td>" + badge + "</td>" +
        '<td class="mono">' + esc(s.sub || "") + "</td>" +
        '<td class="mono">' + esc(s.pid) + "</td>" +
        '<td class="mono">' + esc(fmtBytes(s.memory_bytes)) + "</td>" +
        '<td class="mono">' + esc(s.n_restarts) + "</td>" +
        '<td class="mono">' + esc(s.start_ts || "—") + "</td>" +
        "<td>" + btnStart + " " + btnRestart + " " + btnStop + "</td>" +
        "</tr>";
    }).join("");
  }

  document.querySelector("#svc-table tbody").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-act]");
    if (!btn || btn.disabled) return;
    submitTemplate(btn.dataset.act, { unit: btn.dataset.unit });
  });

  async function refreshStatus() {
    try {
      const d = await api("GET", "/admin/api/status");
      if (!d.ok) {
        if (d.error !== "snapshots_unavailable") handleApiError(d);
        $("stale-banner").hidden = false;
        return;
      }
      statusCache = d;
      $("stale-banner").hidden = !d.stale;
      renderCards(d);
      renderServices(d.services || []);
    } catch (e) { /* 401 handled */ }
  }

  // ---------------- submit / confirm modal ----------------
  function openModal(info) {
    pendingApprove = info;
    const kv = [
      ["模板", info.template],
      ["参数", JSON.stringify(info.params)],
      ["当前模型", info.current_model || "unknown"],
      ["最近归档", info.last_archive_at ? fmtTime(info.last_archive_at) : "无"],
      ["令牌有效期", "120 秒（一次性，绑定本次会话与参数）"]
    ];
    $("modal-kv").innerHTML = kv.map((p) =>
      "<dt>" + esc(p[0]) + "</dt><dd>" + esc(p[1]) + "</dd>").join("");
    $("modal-backdrop").hidden = false;
  }

  function closeModal() {
    pendingApprove = null;
    $("modal-backdrop").hidden = true;
  }

  async function approveModal() {
    const p = pendingApprove;
    if (!p) return;
    closeModal();
    try {
      const r = await api("POST", "/admin/api/jobs", {
        template: p.template, params: p.params, confirm_token: p.confirm_token
      });
      if (!r.ok) { handleApiError(r); return; }
      await refreshJobs();
      watchJob(r.job_id);
    } catch (e) { /* ignore */ }
  }

  $("modal-cancel").addEventListener("click", closeModal);
  $("modal-ok").addEventListener("click", approveModal);
  $("modal-backdrop").addEventListener("click", (ev) => {
    if (ev.target === $("modal-backdrop")) closeModal();
  });

  async function submitTemplate(template, params) {
    try {
      if (DANGEROUS.has(template)) {
        const c = await api("POST", "/admin/api/confirm", { template: template, params: params });
        if (!c.ok) { handleApiError(c); return; }
        openModal({
          template: template, params: params, confirm_token: c.confirm_token,
          current_model: c.current_model, last_archive_at: c.last_archive_at
        });
        return;
      }
      const r = await api("POST", "/admin/api/jobs", { template: template, params: params });
      if (!r.ok) { handleApiError(r); return; }
      await refreshJobs();
      watchJob(r.job_id);
    } catch (e) { /* ignore */ }
  }

  $("switch-model-btn").addEventListener("click", () => {
    const model = $("model-select").value;
    if (!model) return;
    submitTemplate("arena.switch_model", { model: model });
  });

  $("collect-refresh-btn").addEventListener("click", async () => {
    try {
      const r = await api("POST", "/admin/api/collect/refresh");
      if (!r.ok) { handleApiError(r); return; }
      await refreshJobs();
      watchJob(r.job_id);
    } catch (e) { /* ignore */ }
  });

  // ---------------- jobs ----------------
  function statusBadge(st) {
    const map = {
      queued: "badge-warn", running: "badge-warn", done: "badge-ok",
      failed: "badge-bad", canceled: "badge-muted", rejected: "badge-bad"
    };
    return '<span class="badge ' + (map[st] || "badge-muted") + '">' + esc(st) + "</span>";
  }

  async function refreshJobs() {
    try {
      const st = $("job-status-filter").value;
      const q = st ? ("?status=" + encodeURIComponent(st)) : "";
      const d = await api("GET", "/admin/api/jobs" + q);
      if (!d.ok) return;
      const tbody = document.querySelector("#jobs-table tbody");
      if (!d.jobs || !d.jobs.length) {
        tbody.innerHTML = '<tr><td colspan="8" class="empty">暂无任务</td></tr>';
        return;
      }
      tbody.innerHTML = d.jobs.map((j) => {
        const cancel = j.status === "queued"
          ? ' <button class="btn btn-small" data-act="cancel" data-id="' + j.id + '">取消</button>' : "";
        return "<tr>" +
          '<td class="mono">' + j.id + "</td>" +
          '<td class="mono">' + esc(j.template) + "</td>" +
          '<td class="mono">' + esc(j.params_summary || "") + "</td>" +
          "<td>" + statusBadge(j.status) + "</td>" +
          "<td>" + esc(j.operator) + "</td>" +
          '<td class="mono">' + esc(fmtTime(j.created_at)) + "</td>" +
          '<td class="mono">' + esc(fmtMs(j.duration_ms)) + "</td>" +
          '<td><button class="btn btn-small" data-act="detail" data-id="' + j.id + '">详情</button>' + cancel + "</td>" +
          "</tr>";
      }).join("");
    } catch (e) { /* ignore */ }
  }

  document.querySelector("#jobs-table tbody").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("button[data-act]");
    if (!btn) return;
    const id = btn.dataset.id;
    if (btn.dataset.act === "detail") {
      showJobDetail(id);
    } else if (btn.dataset.act === "cancel") {
      try {
        const r = await api("POST", "/admin/api/jobs/" + id + "/cancel");
        if (!r.ok) { handleApiError(r); return; }
        await refreshJobs();
      } catch (e) { /* ignore */ }
    }
  });

  function fillLogView(res) {
    const box = $("log-view");
    box.hidden = false;
    $("log-view-meta").textContent = "log_key=" + res.log_key + " · source=" + res.source +
      " · lines=" + res.lines + (res.truncated ? " · truncated=true (仅保留末尾 128KB)" : "");
    $("log-view-text").textContent = res.text || "(空)";
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function showJobDetail(id) {
    try {
      const d = await api("GET", "/admin/api/jobs/" + id);
      if (!d.ok) { handleApiError(d); return; }
      const job = d.job || {};
      const res = d.result;
      $("job-detail").hidden = false;
      $("job-detail-title").textContent = "任务 #" + job.id + " · " + job.template + " · " + job.status;
      const errEl = $("job-detail-err");
      errEl.hidden = !d.error_text;
      errEl.textContent = d.error_text || "";
      $("job-detail-pre").hidden = true;
      const summary = {
        job: job,
        result: res,
        error_text: d.error_text || null
      };
      $("job-detail-text").textContent = JSON.stringify(summary, null, 2);
      if (res && typeof res.text === "string") fillLogView(res);
    } catch (e) { /* ignore */ }
  }

  function watchJob(id) {
    if (watchTimer) clearInterval(watchTimer);
    let done = false;
    const tick = async () => {
      if (done) return;
      try {
        const d = await api("GET", "/admin/api/jobs/" + id);
        if (d.ok && d.job) {
          if (d.job.status === "done" || d.job.status === "failed" || d.job.status === "canceled") {
            done = true;
            clearInterval(watchTimer);
            await showJobDetail(id);
            await refreshJobs();
            await refreshStatus();
          }
        }
      } catch (e) { /* ignore */ }
    };
    watchTimer = setInterval(tick, 1200);
    setTimeout(tick, 600);
  }

  $("log-tail-btn").addEventListener("click", () => {
    submitTemplate("log.tail", {
      log_key: $("log-key").value,
      lines: parseInt($("log-lines").value, 10)
    });
  });
  $("log-view-close").addEventListener("click", () => { $("log-view").hidden = true; });
  $("job-detail-close").addEventListener("click", () => { $("job-detail").hidden = true; });
  $("jobs-refresh-btn").addEventListener("click", refreshJobs);
  $("job-status-filter").addEventListener("change", refreshJobs);

  // populate selects
  $("log-key").innerHTML = (META.logKeys || []).map((k) =>
    '<option value="' + esc(k) + '">' + esc(k) + "</option>").join("");

  // ---------------- metrics ----------------
  async function refreshMetrics() {
    try {
      const d = await api("GET", "/admin/api/metrics");
      if (!d.ok) {
        $("metrics-meta").textContent = "metrics 不可用: " + (d.error || "");
        return;
      }
      const totals = d.totals || {};
      $("metrics-meta").textContent = "源: " + d.source + " · generated_at: " + (d.generated_at || "—") +
        " · mtime: " + fmtTime(d.mtime);
      $("metrics-note").textContent = (d.definitions && d.definitions.note) || "";
      const defs = [
        ["views_dir", "视角目录总数", totals.views_dir, ""],
        ["views_done", "采集完成", totals.views_done, ""],
        ["in_progress", "进行中", totals.in_progress, ""],
        ["strict_pass", "严格门通过", totals.strict_pass,
          "严格门通过率 " + (totals.strict_pass_rate != null ? (totals.strict_pass_rate * 100).toFixed(2) + "%" : "—")],
        ["quality_ok", "quality.ok", totals.quality_ok,
          "quality_ok_rate " + (totals.quality_ok_rate != null ? (totals.quality_ok_rate * 100).toFixed(2) + "%" : "—")],
        ["checksum_passed", "checksum 通过", totals.checksum_passed,
          "checksum_pass_rate " + (totals.checksum_pass_rate != null ? (totals.checksum_pass_rate * 100).toFixed(2) + "%" : "—")],
        ["unique_replays_done", "去重 replay(完成)", totals.unique_replays_done, ""],
        ["unique_replays_strict", "去重 replay(严格门)", totals.unique_replays_strict, ""]
      ];
      $("metrics-cards").innerHTML = defs.map((x) =>
        card(x[1] + " (" + x[0] + ")", esc(x[2] == null ? "—" : x[2]), esc(x[3]), false)).join("");

      const inst = d.instances || [];
      const thead = document.querySelector("#instances-table thead tr");
      const tbody = document.querySelector("#instances-table tbody");
      if (inst.length) {
        const keys = Object.keys(inst[0]);
        thead.innerHTML = keys.map((k) => "<th>" + esc(k) + "</th>").join("");
        tbody.innerHTML = inst.map((it) =>
          "<tr>" + keys.map((k) => '<td class="mono">' + esc(it[k]) + "</td>").join("") + "</tr>"
        ).join("");
      } else {
        thead.innerHTML = "";
        tbody.innerHTML = '<tr><td class="empty">无 instances 数据</td></tr>';
      }

      const rates = d.rates || {};
      $("rates-kv").innerHTML = Object.keys(rates).map((k) =>
        '<div class="k">' + esc(k) + '</div><div class="v">' + esc(rates[k]) + "</div>").join("");

      let defHtml = "";
      const defsObj = d.definitions || {};
      Object.keys(defsObj).forEach((k) => {
        defHtml += '<div class="k">' + esc(k) + '</div><div class="v">' + esc(defsObj[k]) + "</div>";
      });
      defHtml += '<div class="k">system</div><div class="v">' + esc(JSON.stringify(d.system || {})) + "</div>";
      defHtml += '<div class="k">notes</div><div class="v">' + esc(JSON.stringify(d.notes || [])) + "</div>";
      $("defs-kv").innerHTML = defHtml;
    } catch (e) { /* ignore */ }
  }
  $("metrics-refresh-btn").addEventListener("click", refreshMetrics);

  // ---------------- audit ----------------
  const auditSel = $("audit-action-filter");
  AUDIT_ACTIONS.forEach((a) => {
    const o = document.createElement("option");
    o.value = a; o.textContent = a;
    auditSel.appendChild(o);
  });

  async function refreshAudit() {
    try {
      const act = auditSel.value;
      const q = act ? ("?limit=100&action=" + encodeURIComponent(act)) : "?limit=100";
      const d = await api("GET", "/admin/api/audit" + q);
      if (!d.ok) return;
      const tbody = document.querySelector("#audit-table tbody");
      if (!d.items || !d.items.length) {
        tbody.innerHTML = '<tr><td colspan="10" class="empty">暂无审计记录</td></tr>';
        return;
      }
      tbody.innerHTML = d.items.map((it) =>
        "<tr>" +
        '<td class="mono">' + esc(fmtTime(it.ts)) + "</td>" +
        "<td>" + esc(it.action) + "</td>" +
        "<td>" + esc(it.operator) + "</td>" +
        '<td class="mono">' + esc(it.remote_ip) + "</td>" +
        '<td class="mono">' + esc(it.template || "") + "</td>" +
        '<td class="mono">' + esc(it.params_summary || "") + "</td>" +
        '<td class="mono">' + esc(it.job_id == null ? "" : it.job_id) + "</td>" +
        "<td>" + esc(it.result || "") + "</td>" +
        '<td class="mono">' + esc(it.duration_ms == null ? "" : it.duration_ms) + "</td>" +
        "<td>" + esc(it.detail || "") + "</td>" +
        "</tr>"
      ).join("");
    } catch (e) { /* ignore */ }
  }
  $("audit-refresh-btn").addEventListener("click", refreshAudit);
  auditSel.addEventListener("change", refreshAudit);

  // ---------------- logout ----------------
  $("logout-btn").addEventListener("click", async () => {
    try { await fetch("/admin/logout", { method: "POST", headers: { "X-CSRFToken": CSRF }, credentials: "same-origin" }); } catch (e) { /* ignore */ }
    location.href = "/admin/login";
  });

  // ---------------- polling ----------------
  setInterval(() => {
    if (document.hidden) return;
    if (currentTab === "ops") refreshStatus();
  }, 3000);
  setInterval(() => {
    if (document.hidden) return;
    if (currentTab === "ops") refreshJobs();
  }, 5000);

  // initial
  switchTab("ops");
})();
