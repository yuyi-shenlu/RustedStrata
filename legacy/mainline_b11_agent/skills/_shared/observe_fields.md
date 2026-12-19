# 公共数据字典 — 战场快照字段（冻结规范集 v1.1.0）
# v1.1.0：追加出口事实行派生切片（ARCH-20261210-005 §5 末尾可选项，随 ②③④ 一并申请）。

所有 Skill 的"数据切片"段引用本字典，不重复抄写。loader 按需注入。

## 顶层字段
| 字段 | 类型 | 语义 |
|---|---|---|
| frame | int | 当前帧号（W7 基线 ~374.9 fps） |
| gameTimeMs | int | 游戏毫秒 |
| credits | int | 我方矿物余额 |
| ownedUnits | list | 我方已完成单位/建筑（含 id/type/x/y/hp/maxHp/busy(waypoints)/tasks） |
| visibleEnemies | list | 视野内敌方单位（id/type/x/y/hp） |
| metalSpots | list | 地图矿点坐标 {x,y} |
| menus | dict | {actorId: [action]} — actions=[...]（supported=true 可用）/ buildable=[actionId->buildType]（走 build 工具，必须带 x,y，建筑项一律在此）/ unsupported=[actionId(reason)] actions 路由未验证（不禁止选择，按回执调整） |

## units 字段
| 字段 | 语义 |
|---|---|
| id | 单位 id（字符串，subjects/target_id 必须用它） |
| type | 原生类型名：commandCenter/landFactory/airFactory/seaFactory/extractorT1..T3/turret/builder/c_tank/... |
| x,y | 像素坐标（整数或两位小数） |
| hp,maxHp | 当前/最大生命 |
| busy | waypoints 长度（>0 = 正在执行任务；禁止对 busy builder 重复 build） |
| tasks | 引擎侧任务列表（witness/observe 回传，见下方 kind 全集） |
| complete | 1 = 已完成 |

## tasks kind 全集（REV-SKILL-02 R-1 冻结口径）
引擎侧 tasks[].kind 的封闭集合（witness/observe 实测）：
- `move` — 位移中（x,y 为目标点）
- `attack` — 攻击中（targetId 为目标）
- `build` — 建造中（buildType 为建筑类型）
- `repair` — 维修中（targetId 为被修目标）
- `guard` — 驻守（原生 guardArea 姿态）
- `attack_move` — 攻击性移动
- 未知 kind 一律原样渲染，不得假设语义；空列表 `[]` = idle。
语义用途：70 的接战判定（tasks 非空 = 非 idle）、OP5 空转豁免(a)（tasks 恒非空且全为
非位移语义 build/repair/guard 类）、60 retreat 前置（停接战需覆盖 move/attack tasks）。

## 派生切片（由 loader 计算后随 Skill 注入）
| 切片 | 定义 |
|---|---|
| damaged[] | hp/maxHp < 0.9 的 builder∪工厂 目标，按 hp 比率升序（80 专用） |
| idle_builders[] | type=builder 且 busy=0 的 id 列表 |
| idle_factories[] | 工厂类且 busy=0 |
| free_spots[] | 距任一己方 extractor/建造中目标 >40px 的 metalSpots（10/20 选址） |
| enemy_proximity | 敌距最近己方建筑/战斗单位的距离摘要 |
| 出口事实行 | 经济出口层纯数据行（ARCH-20261210-005 §3.2）：出口事实[工厂T2]（工厂菜单 110/109 upgrade 条目+费）/ [升级]（矿/塔 upgrade 条目+费+busy 标注+可行动空矿数）/ [贵价]（菜单最贵战斗单位+价，主体降级链建成厂→在建厂→idle CC）/ [防御]（idle_builder+塔存量+credits）；数据在场即渲染，无建议语义，"怎么做"在对应 SKILL.md |
| skill ledger | ≤6 行账本段（当前 Skill/步号/最近回执/冷却数/黑名单数） |

## 档位标注（M-17 迁入，原经济板行）
档位: B05>L3 | B10>L0+L3 | B15>V —— 经济板档位行证据等级标注（B05 强制消费 L3 / B10 新矿优先
L0+L3 / B15 等待改道 V 迁移用法）；应对规则在 20_expansion SKILL.md §2。
