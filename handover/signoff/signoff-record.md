# 交接签署记录（脱敏演练 · 已填样例）

- 记录编号：`HO-DRILL-20261207-R009`
- 演练日期：2026-12-07　｜　演练分支：`task/r009-run-41fu3fai`　｜　模型版本：`cq-1`
- 演练性质：**合成脱敏材料上的交接班推演**，不对应任何真实工单、设备或人员；签名均为脱敏角色。
- 配套手册：[`../../HANDOVER.md`](../../HANDOVER.md)（分步命令与预期输出）；机读台账：[`signoff-ledger.csv`](signoff-ledger.csv)；逐场景计算证据：`../packages/*/manifest.json`；自动证据表：[`evidence-table.md`](evidence-table.md)。
- 复算方式：`python3 handover/scripts/rehearse.py`（230 项断言全过）与 `python3 -m cablequorum.verify`（11 组全 OK）。

---

## 一、三栏裁决总表（同一包材料按两种口径分别决定）

栏①＝原试算能否复算到同一结果；栏②＝现场双端是否已互认**计划中的新成员**（配置工单口径）；栏③＝约定方向在指定窗口是否看到新成员的**实测流量**（承载验收口径，签署级别 L0–L3 见手册 §1.1）。

| 材料行 | ① 原试算复算 | ② 双端互认计划新成员（端口 / 决策刻） | ③ 约定方向指定窗实测流量（端口 / 计数窗） | 两班分别决定 |
| --- | --- | --- | --- | --- |
| **包 A 主材料** `pkg-a-crossgen/02-later-capture.json` | ✅ 通过：回执 `786ddd35…eee81` 经 `POST /api/verify` 重算同一 id；内嵌试算录制 `995581a5…19b9`；结果摘要 `6f5f5533…4d7f`；`/api/compare` t=10 复现候选 below_min、blocked 510 | ✅ **是**：新成员 `YQ-WEST-A/w10` ↔ `YQ-EAST-A/e10`，t=**90** 两端 `ready`（键 17↔27、1000 Mbps、双同步/收发资格齐）；录制 `8657ef9b…e5ded` | ⚠️ **L2（不签完整验收）**：w10 窗 **[60,90]** 同代 `yq-w10-gen1` measured TX **240.0 Mbps**（Δ900,000,000 B），`yq-agree-a` 落点 `w10 bucket=1`；对端 e10 同窗 `yq-e10-gen1→gen2` **跨代 reset 无速率**；CSV sha `38c781fe…f49f7` 复算一致 | **配置班：可结束配置工单（栏②充分）**。**验收班：挂起**，最小补证＝e10 同代 [60,90] 成对采样或换代台账+新一代同代窗 |
| **包 A 补证** `supplement/04-later-capture-samegen.json` | 同包封存件（①不变） | 同主包，w10↔e10 仍 ready | ✅ **L3**：新录制 `a90db7a9…d68c`；e10 同代 `yq-e10-gen1` measured RX **240.0**/TX 120.0，与 w10 对账 | **验收班：可交回 `yq-agree-a`（w10↔e10，[60,90]）承载验收** |
| **包 B 主材料** `pkg-b-dual-member/02-later-capture.json` | ✅ 通过：回执 `693922ce…4ccc`；封存录制 `773873a7…acfa`；结果摘要 `1918fc05…156ea`；t=15 试算复现两新成员组 up/2000 与重排 | **分成员**：M1 `HW-WEST-B/w20` ↔ `HW-EAST-B/e20`，t=**75** 双 `ready`（键 21↔32）✅；计划内 M2 `HW-WEST-B/w21` ↔ `HW-EAST-B/e21` 中 **e21 全程无观测**：`w21=peer_unknown`、`e21=unseen` ❌；录制 `a0a4cf40…0930` | ✅ **L3（仅限约定方向 M1）**：w20 窗 **[60,90]** `hw-w20-g3` TX **260.0**（Δ975,000,000 B）；e20 `hw-e20-g3` RX **260.0**/TX 140.0 双端对账；`hw-agree-b→w20 bucket=1`（组 up/2）；CSV sha `dbe3f03d…75bce29` 一致 | **配置班：整单不能结束**（M2 未互认），最小补证＝e21 的 t=0/t=75 观测批次。**验收班：可交回 `hw-agree-b`（w20↔e20，[60,90]）承载验收，范围三限定写入签署** |
| **包 B M2 补证** `supplement/05-later-capture-m2-recognized.json` | 同包封存件（①不变） | ✅ M2 补齐：新录制 `af80694a…c5cc`，t=75 w21/e21 双 `ready`，获选组 `21:32:1000` 成员 3 ≥ 门槛 2 | 落点随成员集重算：3 成员下 `hw-agree-b→w21 bucket=2`（新证据代次以该录制 frame 为准；M1 计数证据不变） | **配置班：计划两成员均互认，可结束配置工单（演练）** |
| **B-Δ 缺对端观测** `variant-no-peer/02-later-capture-no-peer.json` | 沿用包 B 封存件 | ❌ 变体中 M1 亦不互认：`w20=peer_unknown`、`e20=unseen`（e20 观测全缺；其计数保留）；录制 `09083bd2…97b57` | ⛔ **仅 L1**：w20 窗 [60,90] 同代 measured TX **260.0 Mbps**（Δ975,000,000 B）——发送端口增量可签；但组 `below_min`（仅 w01 一对，1<2）、`hw-agree-b blocked/port=null`；变体 CSV sha `548ca4d4…b97b57` 仅 below_min 空行 | **验收班：只能签收 w20 端口增量 L1，方向验收挂起**；**配置班**同时登记 M1 互认缺口。最小补证＝e20 的 t=0/t=75 观测（其同代计数已齐；若计数也缺则再加 [60,90] 同代采样） |
| **B-Δ 补证** `variant-no-peer/supplement/04-later-capture-peer-restored.json` | 同 | ✅ e20 观测补回，w20/e20 双 ready；规范化内容与包 B 主录制**同一标识** `a0a4cf40…0930` | ✅ **L3 恢复**：组 up/2、`hw-agree-b→w20 bucket=1`、双端 260.0 对账、CSV 回到 sha `dbe3f03d…` | **验收班：可签完整方向验收（演练）** |

> 「其余结论所缺的最小补证」已逐行列入上表与 `signoff-ledger.csv` 的 `最小补证` 列；补证件均已随包提供并经 `rehearse.py` 验证升级后的裁决。

## 二、结论可追溯索引（完整标识）

| 编号 | 结论 | 录制/回执完整标识 | 溯源入口与刻度 |
| --- | --- | --- | --- |
| C1 | 包A 栏①通过 | receipt `786ddd357fc29835defcfbe1b2b88a97ce59e3591c475c1d756f3850d23eee81`；capture `995581a5d83379d0fae45afcf89f4fc27797806995100f23bb0c950d797d19b9`；result `6f5f553397c57e2c989968e2ce0d263d31bd0a1ce9106338a418c318627c4d7f` | `POST /api/verify`；`POST /api/compare` tick=10 |
| C2 | 包A 栏②通过 | 后采 `8657ef9be02c82d9c6e800ade9d63b30ad52dcaba41a1f4bffd3d01e7b8e5ded` | `GET /api/pairs?id=8657…&tick=90` |
| C3 | 包A 栏③ L2/跨代 | 同上 | `GET /api/counters?id=8657…&tick=90`；`/api/frame?tick=90`；`/api/export` |
| C4 | 包A 补证 L3 | 补证 `a90db7a97247d9f1fba6bee52f5b62b0d15d50af2635c205a88e42e3db89d68c` | `GET /api/counters?id=a90d…&tick=90` |
| C5 | 包B 栏①通过 | receipt `693922cef258e85a9f0b53d4eb39c2c05130e793a2f6e01660219a1d6e1c4ccc`；capture `773873a7cb24cc7ec3600f56783de4ddbb81908910982f490b268744aee7acfa`；result `1918fc0535d346b21eeed0039687db47d0331d01d6803ade0c57286f94e156ea` | `POST /api/verify`；`POST /api/compare` tick=15 |
| C6 | 包B 栏② M1 通过 | 主录制 `a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930` | `GET /api/pairs?id=a0a4…&tick=75` |
| C7 | 包B 栏② M2 缺失 | 同上 | `GET /api/pairs?id=a0a4…&tick=75`（w21/e21 行） |
| C8 | 包B M2 补证通过 | 补证 `af80694a83c418baf0d88f2d228d523bbe4b9c51fcf55fc6d5651932c1bbc5cc` | `GET /api/pairs?id=af80…&tick=75`；`/api/frame` |
| C9 | 包B 栏③ M1 L3 | `a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930` | `counters?tick=90`；`frame?tick=75`；`export`（CSV sha256 `dbe3f03df6f1920a3a09ab7ffcfb3eb7a1eb4e4930f346b8df8ce3db975bce29`） |
| C10 | B-Δ 仅 L1 | 变体 `09083bd23e453ee87de66781c90a2d0fb9a66f7005a0cbbb6877fae5ceb97b57` | `pairs?tick=75`；`counters?tick=90`；`frame?tick=75`；`export`（CSV sha256 `548ca4d408a7783deebb7dc1f47724d5fa5fe75c0dd76da1ffbd07a8a148d685`） |
| C11 | B-Δ 补证 L3 | 恢复件＝`a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930` | 同 C6/C9 入口 |

两端端口与时刻/窗已在总表逐行给出；每条结论的原始字段（字节差、epoch、bucket、组容量、CSV 字节数）见对应 `manifest.json` 与 `signoff-ledger.csv`。

## 三、分班签署

### 3.1 夜班交接人（材料接收与初核）

- 已核对三件套齐全：两包各含有效封存件（`/api/verify` 200）、同标题后采录制、转发负载 CSV；篡改反证返回 400 且无部分写入。
- 已运行 `python3 -m cablequorum.verify`：11 组 OK；`python3 handover/scripts/rehearse.py`：230 项断言通过。
- 交接结论：**两包栏①均可复算；按本记录第一节三栏分别移交配置班与验收班，补证件随包附齐。**

签署（脱敏角色）：夜班值班长 **周值**（工号 `N-0717`）　签字：____________　日期：**2026-12-07 08:05**

复核：夜班复核工程师 **林复**（工号 `N-0722`）　签字：____________　日期：**2026-12-07 08:20**

### 3.2 配置班（依据栏②决定能否结束配置工单）

| 工单/包 | 栏②核验范围 | 配置班决定 |
| --- | --- | --- |
| 配置工单 `CFG-YQ-A`（包 A，计划新成员 w10/e10） | t=90 双端 ready、键对/速率一致、组 up/2 | **同意结束配置工单** |
| 配置工单 `CFG-HW-B`（包 B，计划 M1 w20/e20 + M2 w21/e21） | 主录制 t=75：M1 互认；M2 的 e21 无观测 | **不同意结束**，退回补 e21 观测（最小字段见手册 §5.5） |
| `CFG-HW-B` 补证代次（录制 `af80694a…`） | t=75 w21/e21 ready、组 3 成员 up | **同意结束（演练补证后）**；须知悉 3 成员下哈希落点重排，验收以新代次重算为准 |
| B-Δ 变体（录制 `09083bd2…`） | M1 的 e20 观测缺失，w20/e20 未互认 | 登记为同一工单的互认缺口，不得据变体材料结单 |

配置班班长（脱敏角色）：**沈构**（工号 `CFG-041`）　签字：____________　日期：**2026-12-07 09:10**

### 3.3 承载验收班（依据栏③决定能否交回承载验收）

| 验收对象 | 栏③级别 | 验收班决定（签署范围） |
| --- | --- | --- |
| 包 A 主材料 `yq-agree-a`（w10↔e10，[60,90]，录制 `8657ef9b…`） | L2（e10 跨代） | **不予完整签收**；可在记录中保留 w10 发送端 240.0 Mbps 与落点证据；待 e10 同代补证 |
| 包 A 补证（录制 `a90db7a9…`） | L3 | **同意交回承载验收**：方向 west→east `yq-agree-a`，成员 w10/e10，窗 [60,90]，双端 240.0 Mbps 对账 |
| 包 B 主材料 `hw-agree-b`（M1 w20↔e20，[60,90]，录制 `a0a4cf40…`） | L3 | **同意交回承载验收**，范围严格限定该方向/M1/该窗；M2 与其他流不在本验收结论内 |
| B-Δ 变体 w20 发送增量（录制 `09083bd2…`） | L1 | **仅签收端口增量事实**：w20 TX 260.0 Mbps（[60,90]，`hw-w20-g3`）；方向验收挂起，列明补 e20 观测 |
| B-Δ 补证（＝录制 `a0a4cf40…`） | L3 | **同意签完整方向验收**：补 e20 观测后互认、落点、双端计数与 CSV 全部闭合 |

承载验收班班长（脱敏角色）：**顾载**（工号 `ACC-018`）　签字：____________　日期：**2026-12-07 09:40**

### 3.4 接班人演练确认

接班人已按 [`HANDOVER.md`](../../HANDOVER.md) 第 2、4–6 节从干净工作区独立重放，并能口述：

1. 三栏分别由哪个班次使用、为什么同一包要分两种口径决定；
2. 包 A 的跨代窗口为何不出速率、最小补证是什么；
3. 包 B 为何验收班可以交回 M1 方向而配置班不能结整单；
4. B-Δ 中发送口增量最高只能签 L1，以及补 e20 观测（+必要时同代计数）后如何升到 L3。

接班人（脱敏角色）：**许接**（工号 `N-0731`）　签字：____________　日期：**2026-12-07 10:05**

---

## 四、归档说明

- 本记录与 `signoff-ledger.csv`、`evidence-table.md`、各包 `manifest.json` 构成演练签署包；任何材料字段变更后须重跑 `tools/build_materials.py` 与 `scripts/rehearse.py`，并换新记录编号重签。
- 真实夜班请复制 [`SIGNOFF-TEMPLATE.md`](SIGNOFF-TEMPLATE.md) 填写，签署人使用真实工号；本文件中的姓名/工号均为脱敏演练角色。
