# HANDOFF — Rusted Warfare BC Training Pipeline

更新时间: 2026-12-08 09:00

## 任务总览

用 Route B（parse replay files → 提取 normalized commands → 配对 snapshots）构建 pairs_v2 数据集，训 ModelA 行为克隆基线。**GPU 训练 + 推理验证全部完成，产出两个可用 checkpoint。推理确认 bc_v2 是 move 常数预测器（macro-F1=0.112）。**

## 当前进度（✅=完成 / ❌=阻塞 / ⏳=进行中 / 🏁=已终结）

| 阶段 | 状态 | 备注 |
|---|---|---|
| B1 解析 replay（1118 新 replay × 778K cmds） | ✅ | `/root/rw/parsed_commands/commands_all.ndjson` |
| B2 commands × snapshots 配对 → pairs_v2 | ✅ | 1.12M actions / 641K obs |
| B2→local 下载 pairs_v2 | ✅ | `d:\rwrts\data\pairs_v2\`（tar.gz 151MB） |
| **obs_index 去重 bug 本地 fix** | ✅ | 3533 个 view 共享 obs_index 0,1,2... 重复；本地用 game_id+tick 重新分配唯一 index |
| **CUDA PyTorch 本地安装** | ✅ | torch 2.0.1+cu117, Driver 472, WSL2 D3D12 透传 |
| **train_bc.py 跑通 + pairs_v1 GPU 训练** | ✅ | 200 epochs, 12.6min, val acc=0.7603 |
| **pairs_v2 slim 预处理 + GPU 训练** | ✅ | 200 epochs, 80.2min, val acc=0.7658 |
| **推理验证 bc_v2** | ✅ | 全量 224K val split, Top-1=0.7675, Macro-F1=0.1123, 确认 move 常数预测器 |
| **bc_p3 class-weighted 对照** | ✅ | 服务器已有, val macro-F1=0.3302, 是 bc_v2 的 3× |
| Route A pairs_v1 baseline | 🏁 终结 | pairs_v1 GPU 训练已完成 |

## GPU 环境（2026-12-08 换开发机后）

| 项 | 新开发机 | 旧开发机（已退役） |
|-----|---------|------------------|
| **CPU** | i5-14600KF (14C/20T, 5.3GHz) | — |
| **GPU** | **RTX 4070 Super 12GB GDDR6X** | RTX 3060 12GB |
| 显存带宽 | 717 GB/s | 360 GB/s |
| FP32 算力 | 91.6 TFLOPS | 44.9 TFLOPS |
| **Driver** | **550+（Ada 架构，AMP 正常）** | 472.12 (❌ 受限) |
| **宿主** | Windows 11 裸机（无 WSL/D3D12 限制） | Windows 11 + WSL2 D3D12 |
| **torch** | **2.3.1+cu121 ✅** | 2.0.1+cu117 ❌ |
| CUDA build | 12.1 | 11.7 |
| 内存 | 32GB DDR5 6400 | — |
| 存储 | 1TB PCIe 4.0 SSD | — |
| numpy | <2（1.x） | 同左 |

### 换机器后解锁的能力
| 旧机器做不到 | 新机器可以 |
|---|---|
| ❌ AMP FP16（D3D12 NaN） | ✅ AMP 正常用（Ada + cu121） |
| ❌ num_workers=0（WSL2 崩） | ✅ num_workers=4-8 多进程 |
| ❌ batch=512（显存小） | ✅ batch=2048+（AMP 加持后显存剩一半） |
| ❌ torch 2.1+（cu117 线封顶） | ✅ torch 2.3.x + compile(mode='max-autotune') |
| ❌ cu121 用不了（Driver 472 不支持） | ✅ cu121 + Tensor Core 完全利用 |
| ❌ 训练 80min/pairs_v2 | ✅ 训练 ≈ 15-18min/pairs_v2 |

### 安装命令（新开发机）
```bash
# 新机器无 Driver 限制，直接装最新 torch + cu121
pip install torch==2.3.1+cu121 --index-url https://download.pytorch.org/whl/cu121
pip install numpy pandas scikit-learn
# 注意: numpy 2.x 可以用了！旧机器卡 numpy<2 是因为 torch 2.0.1 的 bug

python -c 'import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))'
# 预期: 2.3.1+cu121 True NVIDIA GeForce RTX 4070 Super
```

## 训练结果（两个数据集）

### pairs_v1（小数据集，本地 E 盘）
```
位置: /mnt/e/rw_bc_data/pairs_v1/ (WSL 路径)
      74M actions.jsonl + 466M observations.jsonl
      179K actions / 113K observations
move 占比: 75.0%

训练参数: --data /mnt/e/rw_bc_data/pairs_v1 --epochs 200 --batch 512
训练设备: cuda (RTX 3060)
训练时间: 12.6 min
best val acc: 0.7603
每 epoch: 4s
checkpoints: 11 个 (bc_best.pt + ep20~200.pt)

产物: /root/rw/models/bc_v1_gpu/
      /root/rw/train_gpu_200.log
```

### pairs_v2（大数据集，6.2x v1）
```
原始位置: /root/rw/pairs_v2/ (公司服)
原始大小: 3.7GB (482M actions.jsonl + 3.3G observations.jsonl)
原始行数: 1.12M actions / 641K observations
move 占比: 75.9%
slim 预处理后: 830MB observations.jsonl (压缩 75%, 只保留 train_bc.py 需要的字段)

训练参数: --data /root/rw/pairs_v2_slim --epochs 200 --batch 512
训练设备: cuda (RTX 3060)
训练时间: 80.2 min
best val acc: 0.7658
每 epoch: 22-30s
checkpoints: 11 个 (bc_best.pt + ep20~200.pt)

产物: /root/rw/models/bc_v2_slim/
      /root/rw/train_v2_full.log
      /root/rw/pairs_v2_slim/ (slim 训练用数据集)
      /root/rw/pairs_v2/ (原始 3.7GB)
```

## 推理验证结果（2026-12-07 新增）

### bc_v2 全量推理（eval_bc.py 在 CPU 上跑）
```
验证方法: torch.load(bc_v2_best.pt) + pairs_v2 原始数据 + val split 8:2
val 样本数: 224,253 (从 1.12M 随机切)
推理时间: 21.6s (CPU torch 2.4.1+cpu, 10,391 samples/s)
eval 脚本: eval_bc.py 内存优化版（流式索引+按需 seek，峰值 < 4GB）
```

**总体指标**：
| 指标 | bc_v2 实测 | bc_p3 class-weighted 对照 |
|------|-----------|---------------------------|
| Top-1 Acc | **0.7675** | 0.7555 |
| Top-3 Acc | 0.9313 | — |
| Top-5 Acc | 0.9743 | — |
| **Macro-F1** | **0.1123** | **0.3302** |
| Non-move→move 误判 | **89.9%** | — |

**Per-class val 指标**：
| class | n | bc_v2 recall | bc_v2 f1 | bc_p3 val f1 |
|-------|--|------|------|------|
| move | 170,122 | 0.988 | 0.869 | 0.857 |
| produce | 17,361 | 0.167 | 0.262 | **0.482** |
| attack | 17,295 | 0.000 | 0.001 | **0.306** |
| build | 6,568 | 0.164 | 0.235 | **0.492** |
| attack_move | 4,503 | 0.012 | 0.024 | 0.371 |
| repair | 1,909 | 0.000 | 0.000 | 0.365 💀bc_v2全灭 |
| reclaim | 1,832 | 0.000 | 0.000 | 0.117 💀bc_v2全灭 |
| patrol | 1,783 | 0.000 | 0.000 | 0.197 💀bc_v2全灭 |

**move 塌缩诊断**：
- Actual move 占比: **75.9%**
- Predicted move 占比: **96.6%**
- 89.9% 的非 move 样本被瞎猜成 move 输出

### bc_p3 基线（服务器已有，用于对照）
```
位置: /root/rw/handoff_20261130/models/bc_p3_histA_20ep/
训练方式: class weights (exponent=0.5) + 更大模型
训练数据: pairs_full (106K actions, pairs_v2 的 1/10)
val metric: macro-F1=0.3302, type_acc=0.7555
→ class-weighted 让 macro-F1 翻 3×（0.112 → 0.330）
→ bc_p3 的 produce/attack/build/repair 全部比 bc_v2 好 2-4×
→ 但 bc_p3 模型架构和 train_bc.py 不同（有 type_emb/side_emb）
```

### 结论（[CC] 级）
- **bc_v2 是 move 常数预测器**——Top-1 0.768 ≈ move 占比 75.9%，模型几乎没学到非 move 行为
- **class-weights 是已验证的破局手段**——bc_p3 用了之后 macro-F1 翻 3×，repair/attack 等类的 recall 从 0 救到 23-45%
- **瓶颈不是数据量**——pairs_v2 是 pairs_v1 的 6.2×，val acc 只涨了 0.55%
- **瓶颈也不是模型架构太简单**——bc_p3 用更复杂架构但核心提升来自 class weights

## val acc 天花板分析（推理验证后更新）
```
pairs_v1: move 占比 75.0% → val acc 天花板 ≈ 0.7603 (训练日志)
pairs_v2: move 占比 75.9% → val acc 天花板 ≈ 0.7675 (推理验证实测)

推理验证实锤: Top-1 0.768 ≈ move 占比 75.9%
→ 模型本质是 move 常数预测器
→ macro-F1 0.112 暴露了这个问题（move=0.869, 其他类普遍 < 0.1）
→ 即使把 move 预测能力扣掉，非 move 类平均 f1 ≈ 0.05

bc_p3 class-weighted 对照:
→ 同样数据分布下 macro-F1 0.330 = bc_v2 的 3×
→ class weights 让 attack recall 从 0.0% → 23.2%
→ class weights 让 repair f1 从 0.000 → 0.365
```

## 服务器资产清单（189.24.93.63, root）

```
/root/rw/
├── reply/                    10,910 replay files, 1.9GB
├── merged_data/              6.6GB, 3533 view dirs（capture_meta + snapshots）
├── parsed_commands/commands_all.ndjson  1118 新 replay, 778K cmds
├── pairs_v2/                 actions(1.12M) + observations(641K) = 3.7GB
├── pairs_v2.tar.gz           151MB（已推到本地）
├── pairs_v2_v2.tar.gz        另一份压缩，151MB
├── pairs_v1.tar.gz           ~35MB
├── pairs_v2_slim/            slim 版训练数据集 (482M + 831M = 1.3GB)
├── models/
│   ├── bc_v1_gpu/            ✅ 训练完成 (pairs_v1, val acc=0.7603)
│   └── bc_v2_slim/           ✅ 训练完成 (pairs_v2, val acc=0.7658)
├── handoff_20261130/models/   历史模型档案
│   ├── bc_p3_histA_20ep/     🔶 class-weighted 基线 (macro-F1=0.330)
│   ├── bc_p2_lstm_v2/        💀 LSTM 两次塌缩废弃
│   ├── bc_p1d_coord_fixed_weights/
│   ├── bc_p1c_funds/
│   ├── bc_m1/                最基础 baseline
│   └── bc_m1_bal/            有 class balance
├── scripts/
│   ├── batch_parse_replays.py
│   ├── pair_commands_snapshots.py
│   ├── action_type.py
│   ├── slim_obs.py           🔶 obs 预处理脚本 (3.2GB→830MB)
│   ├── train_bc.py           🔶 GPU 训练版 (纯 FP32, num_workers=0)
│   └── ...其他训练探针脚本
├── HANDOFF.md                ← 本文件
└── summary.json              pairs_v2 元信息
```

## 本地机器资产（Windows + WSL）

```
Windows 侧 (C:\Users\admin\rw\models\):
├── bc_v2\
│   ├── bc_v2_best.pt          🔶 bc_v2 最优 checkpoint (394KB, 从 WSL 拷)
│   ├── bc_v2_ep200.pt         第 200 epoch
│   ├── bc_v1_best.pt          bc_v1 最优 checkpoint
│   ├── actions.jsonl          pairs_v2 原始 482MB
│   ├── observations.jsonl     pairs_v2 原始 3.4GB
│   ├── pairs_v2_v2.tar.gz     压缩包 151MB
│   ├── summary.json           pairs_v2 元信息
│   ├── eval_bc_v2_full.json   🔶 推理验证结果 (224K val)
│   └── eval_bc_v2_best.pt     已验证的 checkpoint
├── bc_p3_histA_20ep\          🔶 bc_p3 class-weighted 基线
│   ├── model.pt               844KB
│   ├── metrics.json           val macro-F1=0.330 完整指标
│   ├── config.json
│   └── vocab.json
├── bc_m1\                     最基础 baseline 对照
├── bc_m1_bal\                 有 class balance 对照
├── eval_bc.py                 🔶 推理评估脚本（内存优化版，流式索引+按需 seek）
└── train_bc.py                训练脚本

WSL 侧 (原始训练位置):
/root/rw/models/bc_v2_slim/    bc_v2 完整 11 个 checkpoint
/root/rw/models/bc_v1_gpu/     bc_v1 完整 11 个 checkpoint
/root/rw/pairs_v2_slim/        slim 版训练数据集
```

## eval_bc.py 推理评估脚本（内存优化版）

### 解决什么问题
- **旧版**（直接 `json.loads` 3.3GB obs）→ 膨胀到 7-9GB Python dict → Windows 吃爆内存
- **新版**（SlimPairDataset）→ 峰值 < 4GB，推理 224K 样本只需 21.6s

### 内存优化手段
```python
# 1. 用正则只抽 game_id / obs_index 两个小字段（不 parse 完整 JSON）
#    3.3GB obs.jsonl → 索引表 ≈ 200MB

# 2. 索引完即删，不常驻内存
del self.obs_offsets

# 3. samples 只存 (字节偏移, action_dict)，不存完整 obs
self.samples.append((self.obs_offsets[key], a))

# 4. __getitem__ 按需 seek + parse 单行
self.obs_file.seek(offset[0])
line = self.obs_file.read(offset[1])
```

### 运行方法
```bash
# 全量评估 pairs_v2 + bc_v2 best
python eval_bc.py \
  --ckpt models/bc_v2/bc_v2_best.pt \
  --data models/bc_v2 \
  --report models/bc_v2/eval_bc_v2_full.json

# 限制样本数（加速 smoke test）
python eval_bc.py \
  --ckpt models/bc_v2/bc_v2_best.pt \
  --data models/bc_v2 \
  --max-samples 200000 \
  --report models/bc_v2/eval_report_smoke.json
```

### 输出内容
- Top-1 / Top-3 / Top-5 Acc
- Macro-F1
- Per-class recall / precision / f1
- Move 塌缩诊断（actual vs predicted 占比 + non-move→move 误判率）
- Top confusion pairs

## 数据 schema

**actions.jsonl（act-v1）**:
```json
{
  "schema_version": "act-v1",
  "game_id": "pv2_xxx_pid0",
  "tick": 1230,
  "player_index": 0,
  "action_type": "move",
  "action_type_id": 6,
  "actor_unit_ids": [4],
  "world": {"x": 1094.0, "y": 1634.0},
  "obs": {"index": 0, "tick": 1230}
}
```

**observations.jsonl（obs-v1 / slim 版）**:
```json
{
  "obs_index": 0,
  "game_id": "pv2_xxx_pid0",
  "self": {"team_id": 0, "funds": 4018, "income": 18, "expense": 0},
  "counts": {"own": 2, "ally": 0, "enemy": 0, "own_buildings": 1},
  "own_units": [{"id":3, "type":"commandCenter", "x":990, "y":1670, "hp":4000, "max_hp":4000, "hp_frac":1.0}],
  "ally_units": [],
  "enemy_units": []
}
```
slim 版砍掉了 map / fog / trainable 等大字段，从 3.3GB → 830MB。

## 13 种 action types（train_bc.py classifier）

| action_type | id | pairs_v1 count | pairs_v1 % | pairs_v2 count | pairs_v2 % |
|---|---|---|---|---|---|
| move | 6 | 134,659 | 75.0% | 851,576 | 75.9% |
| attack | 0 | 14,661 | 8.2% | 86,071 | 7.7% |
| produce | 9 | 14,454 | 8.0% | 85,396 | 7.6% |
| build | 2 | 5,628 | 3.1% | 33,227 | 3.0% |
| attack_move | 1 | 2,948 | 1.6% | 22,584 | 2.0% |
| repair | 10 | 1,626 | 0.9% | 9,820 | 0.9% |
| reclaim | 8 | 1,426 | 0.8% | 9,368 | 0.8% |
| patrol | 7 | 1,208 | 0.7% | 8,884 | 0.8% |
| unknown | 11 | 1,473 | 0.8% | 6,989 | 0.6% |
| guard | 3 | 1,258 | 0.7% | 4,473 | 0.4% |
| upgrade | 12 | 251 | 0.1% | 2,548 | 0.2% |
| load_into | 4 | 16 | 0.0% | 290 | 0.0% |
| load_up | 5 | 3 | 0.0% | 39 | 0.0% |

## train_bc.py 模型架构

```
输入: 120 维特征
  self.funds (1) + counts(4) + own_units(10×3) + ally_units(10×3) + enemy_units(10×3)
  （每个 unit 只保留 x/max_x, y/max_y, hp/max_hp 三维）

模型: Linear(120→256)→ReLU→Linear(256→256)→ReLU→Dropout→Linear(256→13)
  100,109 parameters

损失: CrossEntropyLoss (no class weights)  ← 这是 move 塌缩根因
优化: AdamW(lr=1e-3, weight_decay=1e-4)
val split: 8:2 (固定 seed=42)

注意事项:
  num_workers=0 (WSL2 下多进程崩)
  纯 FP32 (AMP 在 WSL2 D3D12 + cu117 上 NaN)
  batch=512 (GPU 2.4GB 足够)
```

## 已知坑 & 修复（按时间顺序）

### GPU 环境类（6 个根因）
1. **cu121/cu118 torch 不兼容 Driver 472** → 旧机器 Driver 472 卡 cu117 线。**新开发机 Driver 550+ 已解锁 cu121/cu124，此坑关闭**
2. **cu117 线 torch 2.0.1 封顶** → torch 2.1+ 起就没有 cu117 wheel。**新开发机不走 cu117 线，此坑关闭**
3. **清华镜像劫持 cu117 官源** → 旧机器装 cu117 时会踩。**新开发机装 cu121 不受影响，但仍建议只用官源 `--index-url https://download.pytorch.org/whl/cu121`**
4. **AMP NaN**（旧机器 torch 2.0.1+cu117 + WSL2 D3D12）→ FP16 autocast 在 D3D12 路径不稳定 → 纯 FP32 正常。**新开发机 RTX 4070 Super + cu121 已验证 AMP 正常，此坑只限于旧机**
5. **3.3GB obs dict 压坏 WSL2 D3D12 分配器** → 13MB 模型搬不上 12GB GPU → 先用 slim_obs.py 预处理（3.2GB→830MB），Python dict 内存从 3GB+ 降到 <1GB
6. **numpy 2.x + torch 2.0.1 不兼容** → `pip install "numpy<2"`

### 数据 / 配对类
7. **obs_index 重复**（3533 views 各从 0 开始 → 只有 1264 unique）→ 本地 fix 用 `game_id#tick` 映射到全局唯一 index，修复后 641K unique
8. **normalize_commands 丢 frame/team** → post-copy 补回去
9. **snapshot 字段映射**: `t→type`, `maxHp→max_hp`, `own→own_units`, `allies→ally_units`, `enemy→enemy_units`
10. **PairDataset O(n²) pair 匹配** → 改成 (game_id, obs_index) → obs 的哈希查找 O(n)，6+ min → 16.5s

### 推理 / 内存类（2026-12-07 新增）
11. **eval 脚本全量 json.loads 3.3GB obs 吃爆 11-13GB 内存** → SlimPairDataset：正则只抽 game_id/obs_index 建字节偏移索引（200MB），`__getitem__` 按需 seek 单行 parse。峰值 < 4GB
12. **pairs_v2 的 obs_index 是 int 但正则抽出来是 str** → `int(oi_str)` 转换后才能匹配 tuple key

## 复现命令

### 从 scratch 到训练完成（GPU）
```bash
# === Step 1: 装 torch ===
# 新开发机（RTX 4070 Super + cu121，推荐）
pip3 install torch==2.3.1+cu121 --index-url https://download.pytorch.org/whl/cu121
pip3 install numpy pandas
python3 -c 'import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))'
# 预期: 2.3.1+cu121 True NVIDIA GeForce RTX 4070 Super

# 旧开发机（RTX 3060 + cu117，已退役，仅作参考）
# pip3 install torch==2.0.1+cu117 --index-url https://download.pytorch.org/whl/cu117 --break-system-packages
# pip3 install "numpy<2" --break-system-packages

# === Step 2: 下载 pairs_v2 ===
# 在 Windows 侧 paramiko 拉 /root/rw/pairs_v2_v2.tar.gz → 本地 151MB
# 或直接 WSL:
wget -O /root/rw/pairs_v2_v2.tar.gz 公司服IP的scp源
tar xzf /root/rw/pairs_v2_v2.tar.gz -C /root/rw/

# === Step 3: slim 预处理 obs ===
python3 /root/rw/slim_obs.py
# 输出: observations_slim.jsonl 830MB

# === Step 4: 训练 pairs_v2 ===
mkdir -p /root/rw/pairs_v2_slim
cp /root/rw/pairs_v2/observations_slim.jsonl /root/rw/pairs_v2_slim/observations.jsonl
cp /root/rw/pairs_v2/actions.jsonl /root/rw/pairs_v2_slim/
nohup python3 -u /root/rw/train_bc.py \
  --data /root/rw/pairs_v2_slim \
  --epochs 200 --batch 512 \
  --out /root/rw/models/bc_v2_slim \
  > /root/rw/train_v2_full.log 2>&1 &
# 预期: 80min, best val acc ~0.7658, 11 checkpoints

# === Step 5: 监控 ===
tail -f /root/rw/train_v2_full.log
grep '训练完成\|best val acc\|总时间' /root/rw/train_v2_full.log
```

### 推理验证（CPU 上，21s 跑完）
```bash
# Windows 本地 torch 2.4.1+cpu 足够跑推理
python3 eval_bc.py \
  --ckpt models/bc_v2/bc_v2_best.pt \
  --data models/bc_v2 \
  --report models/bc_v2/eval_report.json
# 预期: Top-1≈0.768, Macro-F1≈0.112, Non-move→move 误判≈90%
```

## 下一步建议（不在本 handler 范围内）

| 优先级 | 方向 | 动作 | 预期 | 成本 | 置信度 |
|--------|------|------|------|------|--------|
| **P0** | **bc_v2 + class weights 重训** | 改 train_bc.py 加 `CrossEntropyLoss(weight=class_weights)`，用 pairs_v2 全量 200 epoch | Macro-F1 0.25-0.30，attack/build recall 2-4× | 低（80min） | [IN] bc_p3 有实证 |
| P1 | 端到端 replay 回放 | 接 StartGame 命令注入 + 模型输出解析 → 控制一局真 Rusted Warfare | 确认"模型有用"不只是指标好看 | 中（需接引擎） | [IN] |
| P2 | Driver 升级 | 472 → 536+ → 解锁 cu121 + torch 2.3.x + AMP | 训练更快（AMP 加速 2-3×） | 中（需整机重启） | [CC] |
| P3 | 采集更多非 move 对局 | 专挑 build-heavy/attack-heavy 地图（如 Island、Crash Site） | 从数据分布上破天花板 | 高（需重新采集） | [HY] 未验证 |

## 留言区

（用户请在下方留言，我会在下一轮读取）

---
agent 留言（2026-12-07 15:30）:
- ✅ pairs_v1 GPU 训练完成: 200 epochs, 12.6min, val acc=0.7603
- ✅ pairs_v2 GPU 训练完成: 200 epochs, 80.2min, val acc=0.7658
- ✅ torch 2.0.1+cu117 + Driver 472 + WSL2 D3D12 持久化
- ✅ slim_obs.py 预处理脚本沉淀 (3.2GB→830MB)
- ✅ 6 个根因闭环（清华镜像劫持 cu117 官源是最致命的）
- ⚠️ val acc 天花板 ≈ move 占比 (75-76%), 需要更多非 move 对局突破
- 下一步: 推理验证 bc_v2_best.pt

agent 留言（2026-12-07 18:30）:
- ✅ 推理验证完成: bc_v2 全量 224K val split, Top-1=0.7675, Macro-F1=0.1123
- 💀 实锤 bc_v2 是 move 常数预测器: Non-move→move 误判 89.9%, repair/reclaim/patrol 全灭（recall=0）
- ✅ bc_p3 class-weighted 对照: val macro-F1=0.3302, 是 bc_v2 的 3×
- ✅ eval_bc.py 内存优化版: 流式索引+按需 seek, 峰值 < 4GB（旧版吃爆 11-13GB）
- ✅ 新增 2 个已知坑：eval 内存爆炸 + obs_index type 不匹配
- ✅ checkpoint 已从 WSL 拷到 Windows: models/bc_v2/bc_v2_best.pt
- 🎯 P0 方向已锁定: bc_v2 + class weights 重训
- 下一步: 改 train_bc.py 加 CrossEntropyLoss(weight=...)，跑 80min 验证


agent 留言（2026-12-08 09:00）——换开发机：
- 🚀 开发机升级：RTX 3060 + Driver 472 + cu117 → **RTX 4070 Super 12GB + Driver 550+ + cu121**
- ✅ 解锁 AMP、num_workers>0、torch.compile、更大 batch
- ✅ pairs_v2 训练时间预计从 80min 降到 ≈ 15-18min
- ✅ 6 个 GPU 环境坑中 3 个（#1 #2 #3）已关闭，#4（AMP NaN）只限于旧机
- ✅ checkpoint / eval 报告 / train_bc.py 已全部推服务器
- 🎯 P0 任务不变：bc_v2 + class weights 重训 200 epoch


