# CONSOLIDATION-20261219 — 两分支整合记录

- 整合时间：2026-12-19（服务器本地时间）
- 目标目录：`/root/rw/RustedStrata/`
- 原则：**只复制、不移动、不删除**；原目录保持运行兼容。
- 工具：`python3`（`shutil.copytree` / `copy_merge_docs`），幂等可重跑。

## 1. 来源 → 目标映射

| 来源 | 目标 | 说明 |
|---|---|---|
| `/root/rw/b11_hybrid_dify/code/` | `code/` | 当前运行时（b11_agent、agent-sdk、analysis、llm_bridge、verification、work_econ_impl、backups） |
| `/root/rw/b11_hybrid_dify/policy_prior_weights/` | `policy_prior_weights/` | MLP 权重与校验文件 |
| `/root/rw/b11_hybrid_dify/policy_prior/` | `policy_prior/` | P5 冻结特征包 |
| `/root/rw/b11_hybrid_dify/dify/` | `dify/` | Dify 影子画布产物 |
| `/root/rw/b11_hybrid_dify/analysis_llmskill/` | `analysis_llmskill/` | llm-skill 评估脚本/报告 |
| `/root/rw/b11_hybrid_dify/analysis/` | `analysis/` | 空目录保留 |
| `/root/rw/b11_hybrid_dify/verification/` | `verification/` | mlp_shadow_v2 探针与证据 |
| `/root/rw/b11_hybrid_dify/HANDOFF*.md`、`PRINCIPLES*.md`、`BRANCH.md` | `docs/handoffs/` | 分支交接/原则/边界 |
| `/root/rw/b11_hybrid_dify/docs/*` + `/root/rw/b11_project/docs/*` + `b11_project/standards` + `FAQ.md` | `docs/` | 文档合并（同名不同内容自动加 `.__from_<label>`） |
| `/root/rw/b09_probe/sdk/b11_agent/` | `legacy/mainline_b11_agent/` | 主线 12-15 快照（排除 venv/pycache/旧备份） |
| `/root/rw/b09_probe/sdk/{scripts,schemas,llm_bridge}` | `harness/` | B09 评测与协议探针只读副本 |

## 2. 排除项（未复制进 RustedStrata）

- `dashboard_venv/`（主线 46MB 虚拟环境）、`__pycache__/`、`*.pyc/*.pyo`、`*.log`、`*.bak*/*.pre*` 历史文件、`.preoutlet_skills/`、`.preskillmig_skills/`
- `/root/rw/b11_project/verification/`（276MB 历史验证证据）、`b11_project/code`、`b11_project/data` 等重型归档仍保留原处（文档部分已合并）
- `/root/rw/b09_probe/sdk/research/`（868MB rounds/evidence）、`tmp/`、`build/` 等运行数据仍保留原处
- `/root/rw/b11_hybrid_dify` 原目录、`/root/rw/b09_probe/sdk/b11_agent` 原目录完全未动

## 3. 整合后顶层统计

| 路径 | 文件数 | 字节 |
|---|---:|---:|
| `.gitignore` | 1 | 105 |
| `ARCHITECTURE.md` | 1 | 4300 |
| `README.md` | 1 | 7904 |
| `analysis/` | 0 | 0 |
| `analysis_llmskill/` | 7 | 88748 |
| `code/` | 132 | 4602856 |
| `dify/` | 10 | 96855 |
| `docs/` | 69 | 1389171 |
| `harness/` | 65 | 541599 |
| `legacy/` | 279 | 2443971 |
| `policy_prior/` | 10 | 392272 |
| `policy_prior_weights/` | 4 | 914974 |
| `verification/` | 4 | 11217277 |

## 4. 关键文件 SHA-256（整合后）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `code/b11_agent/agent.py` | 131868 | `7fa79c345198ad1d85bd2700663f68f08b1226574046a096d74d86a12d88e017` |
| `code/b11_agent/config.py` | 20574 | `b83a60316a0b4963eac549b8d7fe47d49e882b1a63a90fd44c8eca969ae1ddd7` |
| `code/b11_agent/prompt.py` | 70039 | `12d74a62a327976e397c225d04f82686859bc54af11ff06f2b104a0263056889` |
| `code/b11_agent/strategy.py` | 152087 | `f4ce031f0cd70a113821787feb80b4931703d6dc723446a4ecad4da74f517ec1` |
| `code/b11_agent/tools.py` | 21733 | `4aa247a9fce6e9a61af1aebccab89b65b5adc00ab3d775325d65e738582b3064` |
| `code/b11_agent/llm_client.py` | 45639 | `c5144d3d66561a2f23765eeabf4bea3addb9de99dbdd60c6b6f5ec5c57e8a180` |
| `code/agent-sdk/client.py` | 7570 | `bfb0ee3d5de1944dccdf729a005d2ed7b5c26e81e6fd0aadb11a32cd0520e821` |
| `policy_prior_weights/mlp_probe_sdk_v2.pt` | 765922 | `35f03e6cf69e83d4f314568a15302f7e244cadc010f608f0c22f4836bc1697b8` |
| `legacy/mainline_b11_agent/agent.py` | 81659 | `aee1b9a3dc7b4d880772c5a28ce454bcf27672c759fd7d111cdc304d2a5969d9` |
| `legacy/mainline_b11_agent/config.py` | 19695 | `762745bfcf656b8fe1d90f94dfd5d672930953805b555f3e6f45fcb122b9e18e` |
| `legacy/mainline_b11_agent/prompt.py` | 54333 | `3c9d2db1a4449928c3f0bc3cc5c03b6ab99e499ac119ff3b7f248c00627c8682` |
| `legacy/mainline_b11_agent/strategy.py` | 122860 | `71e09f42b2778144dd021890a5deb4a92e3fd855a9c5f13660a5fe69f258ee94` |
| `legacy/mainline_b11_agent/tools.py` | 18572 | `1dd8f09f73a46b1494c0c8542c724ed16d70098180829a34a89aec7c9bfe6df3` |
| `legacy/mainline_b11_agent/llm_client.py` | 42179 | `227d1552f6a2403a1f5f7fce98dc4a183070677a73c973e82735dc20a38fd79b` |

## 5. 运行中服务（整合期间未触碰）

- 3× 回放采集 JVM + `batch_capture_reply.sh`（`out_reply_1/2/3`，12-19 仍在写）
- `dashboard_server.py:8765`（cwd=`/root/rw/b09_probe/sdk/b11_agent`，`--public-jsonl .../op2r6-mig-20261211-attempt-001/.../public.jsonl`）
- `llm_bridge/bridge_server.py`、Docker Dify 栈（仅观测/历史，未接热路径）
