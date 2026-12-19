# HANDOFF — 项目 FAQ 站点（rts.shenlu.help）+ 两代 MLP 对比结论

日期：2026-12-18
作者：Space-Bunny（自主工作模式）
适用范围：RWRTS / 铁锈战争 分层决策项目
状态：✅ 已上线并验证（FAQ 三问全部可访问）；模型对比结论已固化

---

## 0. 一句话

项目在 `rts.shenlu.help` 上上线了一个只读 FAQ 站点（Flask + gunicorn + nginx + Let's Encrypt），把项目里最容易被反复问、也最容易被说错的三件事固化成可检索页面：**① 625 维特征从哪来；② "早期基于 P5 的模型"是什么；③ 1,631 局的新模型 vs 412 局的旧模型差在哪**。同时给出结论：**这两代模型的差距主要来自特征与时序，而不是数据量**。

---

## 1. 为什么做这个

- 项目交接文档分散在 `/root/rw/`、`/root/rw/b11_hybrid_dify/`、`D:/rwrts_recovery/knowledge/` 三处；外部协作者问"625 维怎么来的""到底哪个模型在用"没有单一出处。
- 线上模型（609 维 sdk-v2）与离线研究模型（e11 625 维）长期被混称，存在口径风险，需要在醒目位置写死"两套特征不是一回事"。
- FAQ 站点可作为后续知识沉淀的固定入口（新增问答 = 往 `FAQ.md` 追加 `## Q…` 段落 + 一条推送命令）。

---

## 2. 站点与部署（服务器 189.24.93.63）

| 项 | 值 |
|---|---|
| 域名 | `https://rts.shenlu.help/`（DNS 本就指向 189.24.93.63；HTTP 80 段 301 跳 HTTPS） |
| 应用目录 | `/opt/rts_faq_web/`（`app.py`、`templates/index.html`、`static/style.css`、`FAQ.md`） |
| Python 环境 | `/opt/rts_faq_web/venv`（Flask 3.1.3 / markdown 3.11.4 / gunicorn 27.0.1；Debian 12 系统 pip 为 EXTERNALLY-MANAGED，故用独立 venv） |
| 进程 | systemd 单元 `rts-faq-web.service`（`User=www-data`，gunicorn `--workers 1 --threads 4 --bind 127.0.0.1:5050`，`Restart=always`，已 `enable`） |
| 反代 | `/www/server/panel/vhost/nginx/rts.shenlu.help.conf`：80 段（ACME 路径例外）→ 301；443 `ssl` + `http2 on` → `proxy_pass http://127.0.0.1:5050`；带 gzip、`X-Frame-Options/X-Content-Type-Options/Referrer-Policy/HSTS` |
| 证书 | Let's Encrypt ECDSA，`/etc/letsencrypt/live/rts.shenlu.help/`（webroot 认证，webroot 目录 `/var/www/letsencrypt-rts`），有效期至 2027-03-18；`certbot renew --dry-run` 通过，certbot 定时续期任务已就绪 |
| 数据源 | `/opt/rts_faq_web/FAQ.md`，**每次 HTTP 请求重新读取**（改文件刷新页面即生效，无需重启） |

### 路由

| 路径 | 作用 |
|---|---|
| `/` | 全部问答（左侧目录自动生成、滚动高亮、顶部实时搜索过滤） |
| `/q/<id>` | 单问（如 `/q/q1`、`/q/q3`），便于分享 |
| `/api/faq` | JSON（每问含 `body_md` / `body_html`），供其他程序取用 |
| `/raw` | Markdown 原文（text/markdown） |
| `/download` | 下载 `FAQ.md` |
| `/healthz` | 健康检查，返回 `{"ok":true,"path":"/opt/rts_faq_web/FAQ.md"}` |

### 运维命令

```bash
systemctl status rts-faq-web          # 状态
systemctl restart rts-faq-web         # 重启
journalctl -u rts-faq-web -n 50       # 日志
nginx -t && nginx -s reload           # 改站点配置后重载
certbot renew --dry-run                # 验证证书续期
```

### 本地 → 服务器同步（Windows）

本地源码：`C:\Users\admin\rw\faq_web\`（`app.py`、`templates/`、`static/`、`deploy_faq.py`、`README.md`）；本地 FAQ 正文：`C:\Users\admin\rw\FAQ.md`（项目根文档，同时是站点的唯一内容源）。

```bash
cd C:/Users/admin/rw/faq_web
python deploy_faq.py          # 只推 FAQ.md（页面实时生效，不用重启）
python deploy_faq.py --all    # 连 app.py/模板/样式一起推（会重启 systemd 并 chown）
```

`deploy_faq.py` 用 paramiko + `C:\Users\admin\.ssh\aurel-backup` 私钥走 22 端口上传，推完自动打 `/healthz` 校验。

---

## 3. FAQ 已收录的三问（内容要点）

### Q1 MLP 项目的 625 维特征组合基于什么产生

- 625 维 = **160（当前帧 base）+ 178（lag-1 差分）+ 26（单位动作计数）+ 66（动作计数差分）+ 195（最近 15 步 × 13 类动作历史）**。
- 160 = 84 个有效数值 + 76 个"这项有没有数据"的 mask 标记（原始 100 个 P5 schema 字段，剔掉 train 集零方差列）。
- 数据来源：`pairs_v2`（1,631 replay / 3,230 视角 / 641,415 观测 / 1,121,265 动作），按 replay 分组 80/10/10；严格因果、按 `game_id×segment` 隔离差分与历史。
- 消融轨迹（test 12/13 类 macro-F1）：e1 纯 160 维 0.171 → e3 +15 步历史 0.264 → e4 +差分 0.299 → e5 +types/time 0.297（弃）→ e8 多 lag 0.298（弃）→ e9 +act 计数 0.369 → **e11 +act 差分 0.4094** → e12 +types/time 0.398（弃）。
- **口径铁律**：625 维 = 离线 e11 研究模型（194,829 参数，未上线）；线上实际加载 **609 维 `sdk-v2-temporal-609d/1`**（302 base + 303 delta + 4 time，190,733 参数，test macro-F1 0.3921 / 10 类 0.4173）。原因：act 计数、act 差分、15 步历史依赖回放侧动作历史，线上 SDK `/v1/observe` 拿不到，运行时无法复现。

### Q2 什么是"早期基于 P5 的模型"

- **P4/P5 是项目研究包编号，不是算法名**：P4 = 单位静态机制表（`mechanics_table.json`，132 单位）；P5 = 策略先验特征提取器 `policy_prior`（C1–C4 共 100 个当前局面字段；只读当前帧 + 静态表；缺字段用 mask 不填假值；shadow 默认 off；**落地时无任何 MLP 权重**）。
- **"早期基于 P5 的模型" = e1（`mlp_p5_e1_p5`）**：只用当前帧 P5 字段展开的 160 维，160→256→13，**75,789 参数**，无差分/无历史/无动作计数；test macro-F1 **0.1712**（10 类 0.1780）、acc 0.7588、best epoch 14。
- 短板：只看"此刻"，attackMove 等类 recall 极低（~0.015 量级）→ 催生 e2~e11 演进链。
- 现在**不用**：e1 只作消融基线留档（`work_mlp/log_e1_p5.txt`、`metrics_p5_e1_p5.json`）。e2~e12 名字里都带 `p5`（特征底座同源）。

### Q3 1,600 多局的新模型 vs 400 多局的旧模型

数据规模：pairs_full 412 局 / 68,291 观测 / 106,993 动作；pairs_v1 692 局 / 113,599 / 179,611；pairs_v2 1,631 局（3,230 视角）/ 641,415 / 1,121,265（动作 10.5×）。

| 模型 | 数据 | 特征/结构 | 参数 | macro-F1 | 10 类同口径 | acc/type_acc |
|---|---|---|---:|---:|---:|---:|
| bc_m1 | 412 | ModelA 基础 | 106,042 | 0.168 | — | type_acc 0.771（move 常数预测） |
| bc_m1_bal | 412 | +类别权重+类型目录 | 106,554 | 0.168 | — | — |
| bc_p1d_coord_fixed_weights | 412 | +时序条件/坐标 | 136,076 | 0.302 | — | — |
| **bc_p3_histA_20ep（旧权威基线）** | 412 | +15 步动作残差+修版权重 | 212,732 | **0.330** | 0.330 | type_acc 0.755 |
| mlp_v0_flat295 | 692 | 295 维平铺 | 95,509 | 0.2414 | — | acc 0.7639 |
| mlp_v1_units_perside | 692 | 逐单位 encoder+池化+15 步历史 | — | 0.2568 | — | acc 0.7658 |
| bc_v2_slim / bc_v2 | 1,637 | 旧 slim 特征 | ~10 万级 | 0.1123 | — | val acc 0.7658 / Top-1 0.7675 |
| e1_p5 | 1,631 | P5 当前帧 160 维 | 75,789 | 0.1712 | 0.1780 | acc 0.7588 |
| **e11（现离线最佳）** | 1,631 | **625 维** | 194,829 | **0.4094** | **0.4440** | acc 0.7468 |
| mlp_probe_sdk_v2（现线上） | 1,631 导出 | 609 维 sdk-v2-temporal | 190,733 | 0.3921 | 0.4173 | acc 0.7239 |

结论：
1. **数据量不是瓶颈**：1,631 局 + 弱特征（e1 0.171 / bc_v2_slim 0.112）**低于** 412 局 + 强特征（0.330）；增益主要来自特征与时序（e3 0.264 → e4 0.299 → e9 0.369 → e11 0.409）。与 `HANDOFF-20261217-FEATURE-TEMPORAL.md` §1.3 结论 1（pairs_v2 大 10 倍、val acc 只涨 0.55pp）一致。
2. **新一代全面更强**：同口径 macro-F1 0.330 → 0.444（+0.114）；逐类 recall：attack 0.256→0.482、produce 0.405→0.474、build 0.507→0.525、attack_move 0.475、repair 0.487、reclaim 0.526、patrol 0.577、guard 0.451、upgrade 0.319、move 0.828（e11 是首个 10 个非 move 类 recall 全部 ≥ bc_p3 的模型）。
3. **accuracy 反降**（0.755→0.747）因 move 占 76% 主导 → 坚持看 macro-F1 与逐类召回。
4. **诚实缺口**：未做"同架构同特征、只换数据量"的受控消融；两代同时换了特征/架构/标签口径（10 vs 13 类、单位词表 33 vs 76），属端到端系统对比。**建议补做**：从 pairs_v2 按 replay 抽 412 局子集，用与 e11 完全相同的 625 维特征与脚本重训 → 得到纯数据量增益；并可叠加 §0.3 人类基线（`STD-MELEE-SINGLE-PLAYER-20MIN`）的按分钟加权采样对照。

---

## 4. 验证记录（2026-12-18）

| 项 | 结果 |
|---|---|
| systemd | `rts-faq-web.service` active + enabled；gunicorn 监听 127.0.0.1:5050 |
| 服务器本机 | `https://rts.shenlu.help/` 200（ssl_verify=0）；`http://` 301 → https |
| 证书 | subject=CN=rts.shenlu.help，SAN=DNS:rts.shenlu.help，Let's Encrypt YE2，2026-12-18 ~ 2027-03-18；`renew --dry-run` 成功 |
| 外部独立验证 | 远端抓取服务取回完整 Q1 页面（标题/表格/正文齐全） |
| 接口 | `/healthz` 200、`/api/faq` 200（questions 列表 3 条）、`/q/q1` 200、不存在的 `/q/nope` 404 |
| 现网无影响 | b2b.wantong.shop 200、qj.shenlu.help 301、chaowei.shenlu.help 401（本就带 basic auth）、wantong.shop 200；3 个回放采集实例仍在运行，磁盘 81% |
| 同步脚本 | `deploy_faq.py` 实测推送后 healthz 200 |

---

## 5. 边界与风险

- FAQ 站点是**只读展示**，无鉴权、无写接口；内容是公开口径，若含内部敏感信息需先评估（当前 3 问均为技术口径，不含凭据）。
- `FAQ.md` 是**唯一内容源**，本地 `C:\Users\admin\rw\FAQ.md` 与服务器 `/opt/rts_faq_web/FAQ.md` 需保持同步（用 `deploy_faq.py`）；两边分叉会导致线上内容过期。
- 站点不参与任何决策链路，**不触碰** LLM 线 / MLP 线 / 算法线代码与实验口径，符合 ARCHITECTURE.md §0.1「各线各拿各的优化、默认 off、可回滚」。
- venv 位于 `/opt/rts_faq_web/venv`，如需升级依赖先备份；systemd 单元如需改动请保留 `Restart=always` 与 `Environment=FAQ_PATH=/opt/rts_faq_web/FAQ.md`。

---

## 6. 后续可做

1. **Q4 建议**：把「§0.3 人类混联赛命令节奏基线（STD-MELEE-SINGLE-PLAYER-20MIN）」写成 FAQ 一问（标准条文 + 当前差距：drive-A01 13.4 条/分钟、attack=0、move=1 三条不达标）。
2. **Q5 建议**：「线上 609 维 vs 离线 625 维，为什么不能直接用 625 维上线」——把 SDK 字段缺口清单列成表。
3. 受控消融：从 pairs_v2 抽 412 局子集重训 e11，产出"数据量 vs 特征"对照曲线，结果回写 Q3。
4. 采集完成后（当前 3 实例在补 8,884 个未采回放），重跑全量 e11 并更新 Q1/Q3 的数据规模与指标。

---

## 7. 相关文件

| 文件 | 说明 |
|---|---|
| `/root/rw/b11_hybrid_dify/HANDOFF-20261218-FAQ-WEB.md` | 本文档（权威副本） |
| `/root/rw/b11_project/FAQ.md` | FAQ 正文（站点渲染源，v1.0，3 问） |
| `/root/rw/b11_project/docs/handover/HANDOFF-20261218-FAQ-WEB.md` | 归档副本 |
| `/opt/rts_faq_web/` | 线上应用（app.py / templates / static / FAQ.md / venv） |
| `/www/server/panel/vhost/nginx/rts.shenlu.help.conf` | nginx 站点配置 |
| `/etc/systemd/system/rts-faq-web.service` | systemd 单元 |
| `C:\Users\admin\rw\FAQ.md` | 本地 FAQ 正文（唯一编辑入口） |
| `C:\Users\admin\rw\faq_web\` | 本地应用源码 + `deploy_faq.py` + `README.md` |
| `D:\rwrts_recovery\knowledge\handover\HANDOFF-20261218-FAQ-WEB.md` | 本地知识库镜像 |
