# 包 A · 砚桥枢纽新成员入组（双端互认充分，一侧计数跨采集代）

- 作业标题（封存录制与后采录制相同）：`砚桥枢纽·新成员入组交接演练`
- 脱敏端点：西 `YQ-WEST-A` ↔ 东 `YQ-EAST-A`
- 计划新成员：`w10` ↔ `e10`（聚合键对 `17:27`，1000 Mbps，与旧锚 `w01↔e01` 同组 `17:27:1000`）
- 裁决刻度：决策刻 **t=90**；计数窗 **[60,90]**；约定流 `yq-agree-a`（west→east，240 Mbps，l4）

## 文件

| 文件 | 角色 | 关键标识/值 |
| --- | --- | --- |
| `01-sealed-receipt.json` | 有效的检修封存件（栏①） | receipt `786ddd357fc29835defcfbe1b2b88a97ce59e3591c475c1d756f3850d23eee81`；内嵌试算录制 `995581a5d83379d0fae45afcf89f4fc27797806995100f23bb0c950d797d19b9`；result `6f5f553397c57e2c989968e2ce0d263d31bd0a1ce9106338a418c318627c4d7f` |
| `plan-input.json` | 原试算候选：限用 `w01` `[10,30)`，min_links=2 | `/api/compare` t=10：候选 `below_min`（仅 w10），blocked=510 |
| `02-later-capture.json` | 同标题后采录制（栏②③主证据） | capture `8657ef9be02c82d9c6e800ade9d63b30ad52dcaba41a1f4bffd3d01e7b8e5ded` |
| `03-forwarded-load.csv` | 转发负载 CSV（后采导出，645 B） | sha256 `38c781fe9e8da425209cca4468ddcd653fd75c05759110922eaf81621aef49f7`；与 `/api/export` 逐字节一致 |
| `manifest.json` | 全部计算证据 | 配对状态、计数测量、落点、CSV 摘要 |
| `supplement/04-later-capture-samegen.json` | 最小补证：e10 的 gen1 同代 t=90 边界读数 | 新 capture `a90db7a97247d9f1fba6bee52f5b62b0d15d50af2635c205a88e42e3db89d68c`；e10 measured RX=240/TX=120 → L3 |
| `supplement/04-forwarded-load-samegen.csv` | 补证录制导出（投影不变，sha 与主 CSV 相同） | `38c781fe…f49f7` |

## 裁决

- **栏① 通过**：`POST /api/verify` 原样复算，回执 id 不变（手册 §4.1）。
- **栏② 是 → 配置班可结束配置工单**：t=90 `w10=ready`、`e10=ready`，互指/键对/同速/同步全一致；组 up/2 成员。
- **栏③ 主材料 L2 → 验收班暂不签完整方向**：`w10` 窗 [60,90] 同代 TX 240.0 Mbps 且流落点 `w10 bucket=1`；但 `e10` 窗口跨越采集代 `yq-e10-gen1→gen2`，`counters` 状态 `reset`、无速率。
- **最小补证**：e10 同代覆盖 [60,90] 的成对采样（或换代台账 + 新一代同代窗）。补证件演示后升 **L3**，可签 `yq-agree-a` / w10↔e10 / [60,90]。

复跑：`python3 handover/scripts/rehearse.py`（A 包断言见输出）；手工命令见 `HANDOVER.md` §4。
