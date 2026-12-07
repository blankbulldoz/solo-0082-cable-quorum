# 合缆夜班交接手册 —— 三栏裁决与两包脱敏演练

> 仓库：`solo-0082-cable-quorum`（合缆 · 链路聚合检修工作台，模型版本 `cq-1`）
> 演练基线日期：2026-12-07　｜　运行要求：Python 3.10+，仅标准库，全程可离线
> 本手册配套材料全部为**合成脱敏数据**（设备/系统/端口名、RFC 5737 文档段 IP、本地管理位 MAC、虚构采集代），不含任何真实设备信息。
> 所有核验都**继续沿用仓库现有入口**：既有全组检查 `python3 -m cablequorum.verify`，以及 HTTP 入口 `POST /api/verify`、`POST /api/captures`、`GET /api/pairs|counters|frame|export`。本仓库新增的只有手册、材料和一个驱动这些入口的演练脚本，**没有改动核验内核**。

---

## 1. 夜班收到的三件套与三栏裁决

夜班交接通常同时收到同一作业标题下的三份材料：

| 来件 | 本演练文件 | 性质 | 对应核验入口 |
| --- | --- | --- | --- |
| 有效的检修封存件 | `packages/<包>/01-sealed-receipt.json` | 封存回执（含规范录制、候选策略、复算结果摘要与回执标识） | `POST /api/verify`（交接复算）、`GET /api/receipts/<id>` |
| 同标题的后采录制 | `packages/<包>/02-later-capture.json`（及 `variant-*`、`supplement/` 变体） | 割接后现场双端观测、流与计数采样 | `POST /api/captures` 后查 `pairs/frame/counters` |
| 一份转发的负载 CSV | `packages/<包>/03-forwarded-load.csv`（及变体 CSV） | 别人用同一导出入口生成的逐刻方向负载 | `GET /api/export?id=<后采标识>` 逐字节比对 |

**铁律：标题不是身份。** 两包内「封存件里的试算录制」与「同标题后采录制」标题完全相同，但规范化内容摘要（录制标识）不同；导入后 `/api/captures` 索引里会出现两条同标题记录，裁决一律按完整内容标识追溯（既有 `reopen` 检查的张力点：相同标题仍可能对应不同端口记录）。

签署记录用**三栏**分别记账，三栏互不替代：

| 栏 | 记录的问题 | 证据来源 | 谁用它做决定 |
| --- | --- | --- | --- |
| ① 原试算复算 | 封存件能否在干净工作区重算出**同一回执标识与结果摘要** | `POST /api/verify` 原样通过；`/api/compare` 复现试算行 | 两班共同的材料可信度前提 |
| ② 双端互认计划中的新成员 | 指定决策刻，新成员两端是否**互相指向、聚合键对一致、同速、双端同步且收/发资格齐备**（`pairs` 两端均 `ready`） | `GET /api/pairs?id=<后采>&tick=<决策刻>` | **配置班：决定能否结束配置工单** |
| ③ 约定方向指定窗口的实测流量 | 约定方向流在指定计数窗内，是否在新成员发送口见到**同代单调计数增量**，且模型哈希落点、双端计数与转发 CSV 相互对得上 | `GET /api/counters?...&tick=<窗末>`、`GET /api/frame`、`GET /api/export` | **验收班：决定能否交回承载验收** |

同一包材料必须能按两种口径**分别**作出决定：栏②只看双端配对状态（计数跨代不影响互认判定）；栏③只看约定方向与计数窗（计划里另一个成员是否互认，不扩大也不否定本方向的验收范围）。两班在 `signoff/signoff-record.md` 上分别签字，结论与最小补证逐条可追溯。

### 1.1 方向验收的四个签署级别（B-Δ 演练的标尺）

计数模块对「同端口上一个采样 → 当前采样」的自然窗口负责；首样本标 `first`，采集代变化标 `reset`，计数下降标 `decreased`，缺采样为 `missing`——这些状态都**不产生速率**。据此把栏③可签程度分为四级：

| 级别 | 含义 | 成立条件（全部可在现有视图复核） | 能签什么结论 |
| --- | --- | --- | --- |
| L0 | 不可签 | `first/missing/reset/decreased` | 只记录状态，不写速率、不签流量 |
| L1 | 发送端单口增量 | 约定发送端口在窗口两端**同采集代、单调**，`counters` 给出 `measured` 的 `tx_mbps` | 「某录制中某发送端口在 [a,b] 有 N Mbps 出站字节增量」——端口级实测事实 |
| L2 | 方向落点可签 | L1 之外：该成员双端 `ready`、获选组 `up` 且满足门槛、`frame` 把约定流按确定性摘要映射到该发送口（bucket/port 一致） | 「约定方向流在重放中落点为该新成员，且发送口实测增量与该出口相容」；仍缺对端计数对账 |
| L3 | 完整方向验收 | L2 之外：对端同代计数窗 `measured`，与发送端同窗增量可对账，转发 CSV 复算一致 | 可交回**限定方向、成员、窗口**的承载验收 |

注意：**端口计数是整口累计，负载 CSV 是按流的模型投影**，两者证据范围不同（`PROJECT_SPEC.md`：窗口不能按局部流量替代端口计数；复算预测与计数证据各有范围）。本演练中数值被设计成可对账，但真实班次不得要求逐流速率等于端口计数速率。

---

## 2. 从干净工作区开始（约 2 分钟）

```bash
# 1) 进入仓库根目录（干净检出；本评测环境即 /workspace）
cd <仓库根目录>

# 2) 语法编译（.project-runtime.json 的 build_command）
python3 -m compileall -q cablequorum

# 3) 既有核验入口全组回归：应输出 11 行 “<workflow> OK”
python3 -m cablequorum.verify
```

第 3 步覆盖 `intake reopen pairing election timeline load counters trial seal handoff export`，其中 `handoff` 正是「封存件在另一个空数据目录复算并原子接收」的既有入口检查。**本演练不新增/不替换该入口。**

### 2.1 一键自动演练（推荐接班人先跑一遍）

```bash
python3 handover/scripts/rehearse.py            # 默认先跑 cablequorum.verify，再用临时干净数据目录走完全部场景
python3 handover/scripts/rehearse.py --skip-baseline   # 已跑过基线时只走材料演练
python3 handover/scripts/rehearse.py --data /tmp/cq-drill --keep-data   # 保留数据目录供翻看 SQLite
```

脚本启动真实回环 HTTP 服务，对 6 个后采场景逐一核对 `manifest.json` 中的标识、配对状态、计数测量、哈希落点与 CSV 字节，共 230 项断言，并校验 `signoff/signoff-ledger.csv` 收录全部标识。当前仓库实测结果：**`演练全部通过：230 项 API/证据断言 + 台账标识核对`**，进程退出码 0。

### 2.2 手动按步骤演练（本手册第 4–6 节）

开一个终端启动工作台，使用**全新空目录**模拟干净工作区：

```bash
cd <仓库根目录>
rm -rf /tmp/cq-handover-drill
python3 -m cablequorum.server --port 8732 --data /tmp/cq-handover-drill
# 另开一个终端执行第 4–6 节命令；先设置（后续代码块按同一 shell 顺序执行，变量可沿用）：
export BASE=http://127.0.0.1:8732
cd <仓库根目录>
```

下面的手动命令使用 `curl` 与 `jq`（本环境已自带；若无 `jq`，可直接跑 §2.1 的 `rehearse.py`，它只需 Python 标准库）。

也可以用浏览器打开 `http://127.0.0.1:8732`，在「交接件」页用「导入并复算」选择 `01-sealed-receipt.json`，再用顶部「导入录制」导入后采文件；配对/计数/承载/分流面板与下列 API 是同一批计算。

---

## 3. 脱敏材料包地图

```
HANDOVER.md                             # 本手册（仓库根目录）
handover/
├── README.md                           # 材料目录索引
├── scripts/rehearse.py                 # 一键演练与断言（只驱动现有 HTTP 入口）
├── tools/build_materials.py            # 材料确定性生成器（复用现有内核，可重跑）
├── signoff/
│   ├── signoff-record.md               # 本次演练已签署记录（三栏结论 + 签字栏）
│   ├── SIGNOFF-TEMPLATE.md            # 真实夜班空白签署模板
│   ├── signoff-ledger.csv              # 11 行机读台账（每结论一行，含全部完整标识）
│   └── evidence-table.md                # 生成器算出的证据表（与台账同源）
└── packages/
    ├── pkg-a-crossgen/                 # 包 A：栏②充分；一侧计数跨采集代
    │   ├── 01-sealed-receipt.json      #   检修封存件（栏①对象）
    │   ├── plan-input.json             #   原试算候选策略（供 /api/compare）
    │   ├── 02-later-capture.json       #   同标题后采录制（主证据）
    │   ├── 03-forwarded-load.csv       #   转发负载 CSV（后采录制导出）
    │   ├── manifest.json              #   全部计算证据与完整标识
    │   ├── README.md                  #   包 A 材料卡
    │   └── supplement/
    │       ├── 04-later-capture-samegen.json   # 最小补证：e10 同代边界读数
    │       └── 04-forwarded-load-samegen.csv
    └── pkg-b-dual-member/              # 包 B：约定方向 L3；计划另一成员缺互认
        ├── 01-sealed-receipt.json
        ├── plan-input.json
        ├── 02-later-capture.json
        ├── 03-forwarded-load.csv
        ├── manifest.json
        ├── README.md
        ├── supplement/
        │   └── 05-later-capture-m2-recognized.json   # 补 e21 观测 → M2 互认
        └── variant-no-peer/           # B-Δ：约定出口缺对端观测
            ├── 02-later-capture-no-peer.json
            ├── 03-forwarded-load-no-peer.csv
            └── supplement/
                ├── 04-later-capture-peer-restored.json  # 补 e20 观测 → 恢复 L3
                └── 04-forwarded-load-peer-restored.csv
```

两包的**栏①都可复算**；设计裁决矩阵：

| 包 | 栏① 原试算 | 栏② 双端互认计划新成员 | 栏③ 约定方向指定窗实测 | 配置班动作 | 验收班动作 |
| --- | --- | --- | --- | --- | --- |
| A 砚桥跨代 | ✅ 同一回执 | ✅ 新成员 `w10↔e10` 双端 ready（t=90） | ⚠️ L2：发送口 `w10` 240.0 Mbps 落点正确；对端 `e10` 窗 [60,90] 跨代 `reset` | **可结束配置工单** | 暂不签完整方向验收；补 e10 同代窗后升 L3 |
| B 河湾双成员 | ✅ 同一回执 | 分成员：M1 `w20↔e20` ✅；计划内 M2 `w21↔e21` ❌（`e21` 无观测） | ✅ L3（仅约定方向 M1 / `hw-agree-b` / [60,90]，260.0 Mbps 双端对账） | **整单不能结束**，补 e21 观测后可结 | **可交回该约定方向承载验收**（范围受限） |
| B-Δ 缺对端观测 | （沿用 B 封存件） | M1 在变体中也不互认 | ⛔ 仅 **L1**：`w20` 增量 260.0 Mbps 可签；组 `below_min`、流 blocked | 同见 M1 互认缺口 | 只签收发送口增量 L1 并挂起；补 e20 观测后 L3 |

---

## 4. 包 A 演练：双端互认充分，但一侧计数跨采集代

包 A 作业标题（封存录制与后采录制相同）：**`砚桥枢纽·新成员入组交接演练`**；脱敏端点系统 `YQ-WEST-A`（西）/ `YQ-EAST-A`（东）；计划新成员为 `YQ-WEST-A / w10` ↔ `YQ-EAST-A / e10`，聚合键对 `17:27`、速率 1000 Mbps，与旧锚点 `w01↔e01` 同组 `17:27:1000`。决策刻 **t=90**，指定计数窗 **[60,90]**（30 秒），约定方向流 `yq-agree-a`（west→east，240 Mbps，l4 摘要）。

### 4.1 栏①：复算检修封存件

```bash
A=handover/packages/pkg-a-crossgen
VERIFY_A=$(curl -s -X POST "$BASE/api/verify" -H 'Content-Type: application/json' \
  --data-binary @$A/01-sealed-receipt.json)
echo "$VERIFY_A" | jq .
RA=$(echo "$VERIFY_A" | jq -r .id)
CA=$(echo "$VERIFY_A" | jq -r .capture_id)
```

预期（与 `manifest.json` 完全一致）：

```json
{
  "capture_id": "995581a5d83379d0fae45afcf89f4fc27797806995100f23bb0c950d797d19b9",
  "id": "786ddd357fc29835defcfbe1b2b88a97ce59e3591c475c1d756f3850d23eee81"
}
```

- `POST /api/verify` 内部做 `capture.normalize → policy.normalize → receipts.seal` 全量重算并要求与来件**逐结构相等**；通过即栏①「可复算到同一结果」，回执标识 `RA=786ddd357…eee81`、封存录制标识 `CA=995581a5…19b9`、结果摘要 `result_id=6f5f553397c57e2c989968e2ce0d263d31bd0a1ce9106338a418c318627c4d7f`。
- 取回归档：`curl -s "$BASE/api/receipts/$RA" | jq .` 与文件逐结构一致；`curl -s "$BASE/api/captures" | jq` 可见回执已把封存录制原子写入。
- 篡改反证（可选）：`jq '.plan.min_links=3' $A/01-sealed-receipt.json > /tmp/forged-a.json` 后再 `POST /api/verify` 必须返回 **HTTP 400 `交接件的录制、策略或复算摘要不一致`**，且 `/api/receipts` 不新增记录（既有 handoff 张力点：完整失败、不留部分写入）。

原试算内容也可直接复现：封存候选把旧锚点 `w01` 设为半开限用区间 `[10,30)`（见 `plan-input.json`）。用封存录制标识试算：

```bash
jq --arg id "$CA" '{id:$id, plan:.}' $A/plan-input.json > /tmp/compare-a-req.json
curl -s -X POST "$BASE/api/compare" -H 'Content-Type: application/json' \
  --data-binary @/tmp/compare-a-req.json | jq '[.[] | select(.tick==10)]'
```

预期 t=10 行：基准 `up / 17:27:1000 / 2 成员 / blocked=0`；候选 `below_min / 仅 1 成员（w10）/ blocked=510`，三条活动流全部由转发变 blocked（`yq-agree-a` 原落点 `w10`、`yq-anchor-a` 原落点 `w01`、`yq-return-a` 原落点 `e01`）。t=0、30、40 两行基准与候选一致——这正是封存件里 `result_id` 所摘要的那次原试算。

### 4.2 导入同标题后采录制（拿到栏②③的现场证据标识）

```bash
LA=$(curl -s -X POST "$BASE/api/captures" -H 'Content-Type: application/json' \
  --data-binary @$A/02-later-capture.json | jq -r .id)
echo "$LA"
# 预期：8657ef9be02c82d9c6e800ade9d63b30ad52dcaba41a1f4bffd3d01e7b8e5ded
curl -s "$BASE/api/captures" | jq -r '.[] | "\(.id[0:16])  \(.title)"'
# 同标题两条：8657ef9be02c82d9（后采）与 995581a5d83379d0（封存内嵌试算录制）
```

### 4.3 栏②：配置班核对双端互认（决定能否结配置工单）

```bash
curl -s "$BASE/api/pairs?id=$LA&tick=90" | jq -r \
  '.[] | select(.port=="w10" or .port=="e10") | "\(.side)/\(.port): \(.status) peer=\(.observed.peer_port) key=\(.observed.key) peer_key=\(.observed.peer_key) speed=\(.observed.speed)"'
```

预期（t=90 同刻双端更新先全部应用再求值）：

```
west/w10: ready  peer=e10 key=17 peer_key=27 speed=1000
east/e10: ready  peer=w10 key=27 peer_key=17 speed=1000
```

配对规则逐项满足：双方载波/同步/`collect`(接收资格)/`distribute`(发送资格) 均真；`peer_system` 互指为对方系统；`peer_port` 互指；键对 `17↔27` 与速率 1000 一致。同组旧锚 `w01/e01` 也为 `ready`，获选组 `17:27:1000` 有 2 成员 ≥ `min_links=2`，`frame` t=90 `aggregate.status=up`。

**栏②结论（包 A）：是。计划新成员 w10↔e10 已在现场双端互认。配置班可据此结束该配置工单**（计数代问题属于验收证据，不回退互认事实）。

### 4.4 栏③：验收班核对指定窗口实测流量（发现跨采集代）

```bash
# 窗口起点 t=60：两端新成员首样本 status=first（无前态，不产速率）
curl -s "$BASE/api/counters?id=$LA&tick=60" | jq -c '.[] | select(.port=="w10" or .port=="e10") | {port,status,epoch}'
# 窗口末 t=90：同一自然窗 [60,90] 的差分结果
curl -s "$BASE/api/counters?id=$LA&tick=90" | jq -c '.[] | select(.port=="w10" or .port=="e10") | {port,status,window,epoch,tx_bytes,rx_bytes,tx_mbps,rx_mbps}'
# 模型落点
curl -s "$BASE/api/frame?id=$LA&tick=90" | jq '{agg:.aggregate|{status,group:.selected.id,members:(.selected.members|length)}, agree:(.flows[]|select(.id=="yq-agree-a")|{status,port,peer,bucket})}'
# 转发 CSV 复算比对
curl -s "$BASE/api/export?id=$LA" | cmp - $A/03-forwarded-load.csv && echo "转发 CSV 与重导出版逐字节一致"
```

预期关键值：

| 证据 | t=60 | t=90（窗 [60,90]） |
| --- | --- | --- |
| 西端 `w10`（约定方向发送口） | `first`，epoch `yq-w10-gen1` | `measured`，同代 `yq-w10-gen1`，TX Δ **900,000,000 B** → **240.0 Mbps**，RX Δ 450,000,000 B → 120.0 Mbps |
| 东端 `e10`（对端） | `first`，epoch `yq-e10-gen1` | **`reset`**：前样本代 `yq-e10-gen1`、本样本代 `yq-e10-gen2`（采集代理升级/计数复位），窗口 `[60,90]`，**不输出任何速率** |

`frame@90` 预期：`agg={status:"up", group:"17:27:1000", members:2}`；约定流 `yq-agree-a={status:"forwarded", port:"w10", peer:"e10", bucket:1}`（west 成员按端口名排序 `w01,w10`，l4 摘要模 2 得槽 1）；导出 CSV t=90 行含 `90,up,west,w10,e10,240,1000,0,yq-agree-a`，与来件 `03-forwarded-load.csv`（sha256 `38c781fe9e8d…f49f7`，645 B）逐字节一致。

**栏③结论（包 A 主材料）：L2，不能签完整方向验收。** 能签的是：「后采录制 `8657ef9b…e5ded` 中，约定出口 `YQ-WEST-A/w10` 在计数窗 [60,90] 同代 TX 增量 240.0 Mbps，且重放把 `yq-agree-a` 确定性落到 w10」。缺口是**对端 `e10` 一侧计数跨采集代**，[60,90] 窗无有效区间增量，无法做双端计数对账（L3 缺一）。

**其余结论所缺的最小补证**（二选一，均为最小集）：
1. 提供 `e10` 在**同一采集代**内覆盖边界 60/90 的成对累计采样（本包 `supplement/04-later-capture-samegen.json` 示范了从采集归档取回 `yq-e10-gen1` 的 t=90 边界读数：TX=1,150,000,000、RX=6,900,000,000，窗内 ΔTX 450,000,000→120.0、ΔRX 900,000,000→**240.0**，与 w10 TX 同窗同值对账）；或
2. 提供换代台账（`yq-e10-gen1→gen2` 的时刻与复位说明）并在新一代内补一对覆盖验收观察点的同代采样窗（如 [90,120]），由双端书面确认验收窗顺延。

补证演练：

```bash
AS=$(curl -s -X POST "$BASE/api/captures" -H 'Content-Type: application/json' \
  --data-binary @$A/supplement/04-later-capture-samegen.json | jq -r .id)
echo "$AS"   # a90db7a97247d9f1fba6bee52f5b62b0d15d50af2635c205a88e42e3db89d68c
curl -s "$BASE/api/counters?id=$AS&tick=90" | jq -c '.[] | select(.port=="e10") | {port,status,window,epoch,tx_mbps,rx_mbps}'
# 预期：e10 measured / [60,90] / yq-e10-gen1 / tx_mbps=120 / rx_mbps=240
```

补证录制是**新的内容标识** `a90db7a9…d68c`（材料只增不改）；导入后栏③升级为 **L3**，验收班可就 `yq-agree-a` 方向、w10↔e10、[60,90] 交回承载验收。注意补计数不改变负载投影，补证 CSV 与主包转发 CSV 的 sha256 相同（投影层不变）——这正说明两类证据各自独立。

---

## 5. 包 B 演练：约定方向可双端核验，计划中另一个成员仍缺互认

包 B 标题：**`河湾汇聚·双新成员割接交接`**；端点 `HW-WEST-B` / `HW-EAST-B`；计划一次加入两个新成员，同属键对 `21:32`、1000 Mbps 组 `21:32:1000`：

- **M1（约定方向成员）**：`HW-WEST-B / w20` ↔ `HW-EAST-B / e20`；约定流 `hw-agree-b`（west→east，260 Mbps，l4），指定决策刻 **t=75**、计数窗 **[60,90]**。
- **M2（计划内另一个成员）**：`HW-WEST-B / w21` ↔ `HW-EAST-B / e21`。后采录制里 `w21` 在 t=0/t=75 都提交了全资格、互指 e21 的观测，但 **`e21` 全程没有任何观测批次**。

### 5.1 栏①复算与原试算

```bash
B=handover/packages/pkg-b-dual-member
VB=$(curl -s -X POST "$BASE/api/verify" -H 'Content-Type: application/json' \
  --data-binary @$B/01-sealed-receipt.json)
echo "$VB" | jq -c .
# 预期：{"capture_id":"773873a7…acfa","id":"693922ce…4ccc"}
```

包 B 封存回执 `693922cef258e85a9f0b53d4eb39c2c05130e793a2f6e01660219a1d6e1c4ccc`；封存录制 `773873a7cb24cc7ec3600f56783de4ddbb81908910982f490b268744aee7acfa`；结果摘要 `1918fc0535d346b21eeed0039687db47d0331d01d6803ade0c57286f94e156ea`。

其原试算候选（`plan-input.json`）在限用旧锚 `w01` 的 `[15,45)` 窗内把组从 3 成员压到 `w20,w21` 两成员（仍 ≥ `min_links=2`，`up/21:32:1000/容量 2000`），并发生流重排（`hw-anchor-b` w01→w20、`hw-return-b` e20→e21）；t=45 边界恢复。试算设计本身假定**两个新成员都在**——这与现场 M2 尚未互认形成交接班必须显式记录的差距。

### 5.2 导入后采主录制，分成员读栏②

```bash
LB=$(curl -s -X POST "$BASE/api/captures" -H 'Content-Type: application/json' \
  --data-binary @$B/02-later-capture.json | jq -r .id)
echo "$LB"   # a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930
curl -s "$BASE/api/pairs?id=$LB&tick=75" | jq -r \
  '.[] | select(.port|test("w2[01]|e2[01]")) | "\(.side)/\(.port): \(.status)"'
```

预期：

```
east/e20: ready      # M1 对端已承认
west/w20: ready      # M1 本端全资格
east/e21: unseen     # M2 对端从未提交观测
west/w21: peer_unknown   # M2 本端指着 e21，但最新状态里没有 e21
```

（`assess` 顺序：本端资格齐备后查 `latest[("east","e21")]`，缺失即 `peer_unknown`；`e21` 自身在库存中但无观测，证据行状态 `unseen`。本端 `w21` 即使计数正常也不能替代对端声明。）

### 5.3 栏③：M1 约定方向的双端观测 + 计数 + 落点 + CSV

```bash
curl -s "$BASE/api/counters?id=$LB&tick=90" | jq -c \
  '.[] | select(.port=="w20" or .port=="e20") | {port,status,window,epoch,tx_mbps,rx_mbps}'
curl -s "$BASE/api/frame?id=$LB&tick=75" | jq -c \
  '{agg:.aggregate|{status,group:.selected.id,members:(.selected.members|length)},
    agree:(.flows[]|select(.id=="hw-agree-b")|{status,port,peer,bucket})}'
curl -s "$BASE/api/export?id=$LB" | cmp - $B/03-forwarded-load.csv && echo "B 转发 CSV 逐字节一致"
```

预期：

- `w20`（发送口，epoch `hw-w20-g3`）窗 [60,90] `measured`：TX Δ975,000,000 B → **260.0 Mbps**，RX 140.0 Mbps；
- `e20`（对端，同代 `hw-e20-g3`）同窗 `measured`：**RX 260.0 Mbps**（与 w20 TX 逐字节同增量对账），TX 140.0 Mbps；
- `frame@75`：组 `up / 21:32:1000 / 成员 2`（候选仅旧锚 w01 与 M1 w20；w21 不是候选）；`hw-agree-b → forwarded port=w20 peer=e20 bucket=1`（候选西端口序 `w01,w20`，模 2 槽 1）；
- 转发 CSV（sha256 `dbe3f03d…75bce29`，799 B）与重导出逐字节一致，t=75/90 行均有 `…,west,w20,e20,260,1000,0,hw-agree-b`。

**栏③结论（包 B 主材料，就约定方向而言）：L3 成立。** 验收班可以**交回 `hw-agree-b` 西→东方向、成员 `w20↔e20`、计数窗 [60,90] 的承载验收**，签署范围必须写明这三个限定。

**栏②结论（包 B 整单口径）：否。** 计划包含 M1+M2 两个新成员，M2 的 `e21` 缺观测、双端未互认。**配置班不能结束整个割接配置工单**——即使 M1 的方向已经可以验收（两班口径分离正是本演练的要点：验收一个已核验方向，不等于配置单全部成员就绪）。

**其余结论所缺的最小补证**：仅需 `HW-EAST-B / e21` 在决策刻 t=75（并补 t=0 基线批次）的端口观测，字段与 w21 声明严丝合缝：`carrier/sync/collect/distribute=true`、`speed=1000`、`key=32`、`peer_system=HW-WEST-B`、`peer_port=w21`、`peer_key=21`。本包 `supplement/05-later-capture-m2-recognized.json` 即该补证：

```bash
LM2=$(curl -s -X POST "$BASE/api/captures" -H 'Content-Type: application/json' \
  --data-binary @$B/supplement/05-later-capture-m2-recognized.json | jq -r .id)
echo "$LM2"   # af80694a83c418baf0d88f2d228d523bbe4b9c51fcf55fc6d5651932c1bbc5cc
curl -s "$BASE/api/pairs?id=$LM2&tick=75" | jq -r '.[] | select(.port=="w21" or .port=="e21") | "\(.side)/\(.port): \(.status)"'
curl -s "$BASE/api/frame?id=$LM2&tick=75" | jq -c '.aggregate|{status,group:.selected.id,members:(.selected.members|length)}'
# 预期：w21/e21 均 ready；组 up/21:32:1000/members=3
```

补证后三对成员同组，门槛满足，配置班可结单。**注意一个必须向接班人讲明的连锁现象**：成员数从 2 变 3 后，同一 `hw-agree-b` 在 l4 摘要模 3 下落点变为 `w21`（bucket=2，`frame` 可查），CSV 也会重算（补证录制导出 1089 B，sha `440184a7…f370e`）。哈希落点是成员集合的函数，补证改变证据代次后必须以新标识的重放结果重新签署落点，不能沿用旧录制的 w20 结论。

---

## 6. B-Δ 加练：约定出口缺少对端观测时，发送口增量能签到哪一级

在包 B 内再取一个变体 `variant-no-peer/02-later-capture-no-peer.json`：它与 B 主录制同源，但**约定方向 M1 的对端 `e20` 观测批次全部删除**（`e20` 的计数采样仍保留，用于区分「缺观测」与「缺计数」两种缺口）。

```bash
LN=$(curl -s -X POST "$BASE/api/captures" -H 'Content-Type: application/json' \
  --data-binary @$B/variant-no-peer/02-later-capture-no-peer.json | jq -r .id)
echo "$LN"   # 09083bd23e453ee87de66781c90a2d0fb9a66f7005a0cbbb6877fae5ceb97b57
echo "--- 双端配对 @75 ---"
curl -s "$BASE/api/pairs?id=$LN&tick=75" | jq -r '.[] | select(.port=="w20" or .port=="e20") | "\(.side)/\(.port): \(.status)"'
echo "--- 发送口计数 @90 ---"
curl -s "$BASE/api/counters?id=$LN&tick=90" | jq -c '.[] | select(.port=="w20") | {port,status,window,epoch,tx_bytes,tx_mbps}'
echo "--- 帧 @75 ---"
curl -s "$BASE/api/frame?id=$LN&tick=75" | jq -c '{agg:.aggregate|{status,members:(.selected.members|length)}, agree:(.flows[]|select(.id=="hw-agree-b")|{status,port,bucket})}'
echo "--- 变体转发 CSV ---"
curl -s "$BASE/api/export?id=$LN" | tee /tmp/np.csv
cmp /tmp/np.csv $B/variant-no-peer/03-forwarded-load-no-peer.csv && echo "B-Δ CSV 逐字节一致"
```

预期输出：

```
east/e20: unseen
west/w20: peer_unknown
{"port":"w20","status":"measured","window":[60,90],"epoch":"hw-w20-g3","tx_bytes":975000000,"tx_mbps":260.0}
{"agg":{"status":"below_min","members":1},"agree":{"status":"blocked","port":null,"bucket":null}}
```

变体 CSV（167 B，sha `548ca4d4…b97b57`）在每个边界刻只有一行 `below_min,,,,,,,` 空承载行（tick 0/60/75/90/150）。

### 6.1 接班人应当能读出的签署边界

- **还能签的最高级别 = L1（发送端单口增量）**：`w20` 自己的累计计数器在 [60,90] 同代（`hw-w20-g3`）单调增长 975,000,000 B，`counters` 视图给出 `measured tx_mbps=260.0`。这是不依赖对端观测的端口级实测事实，可写入交接记录，溯源到变体录制标识 `09083bd2…97b57`、端口 `HW-WEST-B/w20`、窗口 `[60,90]`、采集代与原始字节差。
- **签不下去的部分**：
  1. `e20` 没有端口观测 → `w20` 判 `peer_unknown`、`e20` 判 `unseen`，该缆对**不组成候选成员**，栏②互认不成立；
  2. 候选只剩旧锚 `w01` 一对，组 `21:32:1000` 成员数 1 < `min_links=2` → `below_min`，`hw-agree-b` 在帧中 `blocked`、无端口无桶；因此**无法用工作台把这 260 Mbps 归属为「约定方向流经计划新成员 w20 的实测承载」（L2 不成立）**；
  3. `e20` 虽保留了同代计数（RX 260.0），但计数采样不携带配对声明，**不能替代对端端口观测**来证明「这个 e20 就是 w20 互指的那个对端、键对/速率一致」，双端对账链缺了身份环节（L3 不成立）；
  4. 变体转发 CSV 只剩 `below_min` 空行，也不能反过来证明方向承载。
- 记录措辞模板：「已签收 `w20` 在 [60,90] 的 L1 端口发送增量 260.0 Mbps；约定方向验收挂起，待补对端观测。」

### 6.2 补什么才能签完整方向验收（最小补证）

只需补 **`HW-EAST-B / e20` 的端口观测批次**（t=0 基线 + t=75 决策刻），字段与 w20 完全互指一致：

```json
{"tick":75,"side":"east","port":"e20","carrier":true,"sync":true,"collect":true,"distribute":true,
 "speed":1000,"key":32,"peer_system":"HW-WEST-B","peer_port":"w20","peer_key":21}
```

`e20` 的同代 RX 计数窗在变体里本就齐全（`hw-e20-g3`，[60,90] RX Δ975,000,000 B = 260.0 Mbps），所以观测补齐后无需再补计数。演练补证件 `variant-no-peer/supplement/04-later-capture-peer-restored.json` 正是这一操作：

```bash
LR=$(curl -s -X POST "$BASE/api/captures" -H 'Content-Type: application/json' \
  --data-binary @$B/variant-no-peer/supplement/04-later-capture-peer-restored.json | jq -r .id)
echo "$LR"   # a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930
curl -s "$BASE/api/pairs?id=$LR&tick=75" | jq -r '.[] | select(.port=="w20" or .port=="e20") | "\(.side)/\(.port): \(.status)"'
# 预期 w20/e20 均 ready；该补证规范化内容与包 B 主录制相同 → 同一标识 a0a4cf40…0930
```

补回后：双端 ready → 组 `up`（w01+w20 两成员）→ `hw-agree-b` 恢复 `forwarded→w20 bucket=1` → w20 TX 与 e20 RX 同窗 260.0 Mbps 对账 → CSV 与 B 主包转发件同 sha。**B-Δ 由此从 L1 升到 L3，可签完整方向验收。** 若现场连 e20 计数也缺失，则最小补证还要再加一对 e20 同代采样（窗口边界 60/90），即回到包 A 补证的做法。

---

## 7. 逐条结论溯源清单（标识 / 端口 / 时刻窗 / 最小补证）

完整 64 位标识同时见 `signoff/signoff-ledger.csv` 与各 `manifest.json`。

1. **C1 包A 栏①（通过）**：封存件 `01-sealed-receipt.json`，回执 `786ddd357fc29835defcfbe1b2b88a97ce59e3591c475c1d756f3850d23eee81`；内嵌试算录制 `995581a5d83379d0fae45afcf89f4fc27797806995100f23bb0c950d797d19b9`；结果摘要 `6f5f553397c57e2c989968e2ce0d263d31bd0a1ce9106338a418c318627c4d7f`；入口 `POST /api/verify`（200 且 id 相同）、`POST /api/compare` t=10 复现 below_min/blocked 510。缺补证：无。
2. **C2 包A 栏②（通过，配置班结单依据）**：后采录制 `8657ef9be02c82d9c6e800ade9d63b30ad52dcaba41a1f4bffd3d01e7b8e5ded`；端口 `YQ-WEST-A/w10` ↔ `YQ-EAST-A/e10`；时刻 **t=90**；入口 `GET /api/pairs?tick=90` 两端 `ready`（键 17↔27，1000 Mbps）。缺补证：无。
3. **C3 包A 栏③主材料（L2，验收挂起）**：同一后采录制；端口同上；计数窗 **[60,90]**（采样刻 60→90）；`w10` epoch `yq-w10-gen1` measured TX 240.0 Mbps（Δ900,000,000 B），落点 `yq-agree-b→w10 bucket=1`（`frame@90`，组 `17:27:1000` up/2 成员）；`e10` epoch `yq-e10-gen1→gen2` 窗口 `reset` 无速率。入口 `GET /api/counters?tick=90`、`/api/frame?tick=90`、`/api/export`（CSV sha `38c781fe…f49f7` 一致）。**最小补证**：e10 同代 [60,90] 成对采样或换代台账+新一代同代窗（示范件 `supplement/04-…samegen.json`，新标识 `a90db7a97247d9f1fba6bee52f5b62b0d15d50af2635c205a88e42e3db89d68c`，补后 e10 RX=240.0 → C4）。
4. **C4 包A 栏③补证后（L3）**：补证录制 `a90db7a97247d9f1fba6bee52f5b62b0d15d50af2635c205a88e42e3db89d68c`；w10↔e10；窗 [60,90]；e10 measured 同代 `yq-e10-gen1` RX 240.0/TX 120.0，与 w10 TX/RX 对账；入口同上。缺补证：无（演练范围内）。
5. **C5 包B 栏①（通过）**：回执 `693922cef258e85a9f0b53d4eb39c2c05130e793a2f6e01660219a1d6e1c4ccc`；内嵌试算录制 `773873a7cb24cc7ec3600f56783de4ddbb81908910982f490b268744aee7acfa`；结果摘要 `1918fc0535d346b21eeed0039687db47d0331d01d6803ade0c57286f94e156ea`；`/api/verify` 通过；`/api/compare` t=15 复现限用 w01 后两新成员组 up/2000 与重排。缺补证：无。
6. **C6 包B 栏②-M1（通过）**：后采主录制 `a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930`；`HW-WEST-B/w20` ↔ `HW-EAST-B/e20`；t=75；`pairs` 双 `ready`（键 21↔32，1000）。缺补证：无。
7. **C7 包B 栏②-M2（不通过，配置工单不可结）**：同一录制；`HW-WEST-B/w21`（t=0/75 均全资格互指 e21）↔ `HW-EAST-B/e21`（**无任何观测**）；t=75；`pairs` = `w21 peer_unknown`、`e21 unseen`。**最小补证**：e21 的 t=0+t=75 观测批次（字段见 5.5）；示范补证件 `supplement/05-…m2-recognized.json` → 新标识 `af80694a83c418baf0d88f2d228d523bbe4b9c51fcf55fc6d5651932c1bbc5cc`，t=75 两端 ready、组 3 成员 up（C8）。
8. **C8 包B M2 补证后栏②（通过，配置班可结单）**：录制 `af80694a…c5cc`；w21↔e21 t=75 双 ready；组 `21:32:1000` members=3。连带：约定流按 3 成员重落 `w21 bucket=2`（新证据代次的落点以该录制 frame 为准）。
9. **C9 包B 栏③-M1（L3，验收班交回约定方向）**：主录制 `a0a4cf40…0930`；w20↔e20；决策 t=75、计数窗 [60,90]；w20 `hw-w20-g3` TX 260.0（Δ975,000,000 B），e20 `hw-e20-g3` RX 260.0/TX 140.0；`frame@75` 组 up/2、`hw-agree-b→w20 bucket=1`；CSV sha `dbe3f03d…75bce29` 一致。范围限定：仅 `hw-agree-b` 方向、M1、[60,90]；M2 缺口属栏②，不影响本方向已核验事实，但配置整单另行挂起。缺补证：就本方向无。
10. **C10 B-Δ 栏③变体（仅 L1）**：变体录制 `09083bd23e453ee87de66781c90a2d0fb9a66f7005a0cbbb6877fae5ceb97b57`；约定出口 `HW-WEST-B/w20` ↔ 对端 `HW-EAST-B/e20`（**观测缺失**，计数仍在）；t=75 配对 `w20 peer_unknown/e20 unseen`，组 `below_min` members=1，`hw-agree-b blocked/port=null`；窗 [60,90] w20 measured TX 260.0（L1 可签）；变体 CSV sha `548ca4d4…b97b57` 仅 below_min 空行。**最小补证**：e20 的 t=0/t=75 观测批次（若 e20 计数也缺则再加同代 [60,90] 采样）；示范件 `variant-no-peer/supplement/04-…peer-restored.json`。
11. **C11 B-Δ 补证后（L3）**：补证录制规范化内容与 C9 主录制同一标识 `a0a4cf40…0930`（同材料同摘要）；e20 恢复 ready，组 up/2，`hw-agree-b→w20 bucket=1`，双端 260.0 对账，CSV 回到 sha `dbe3f03d…`。完整方向验收可签。

---

## 8. 浏览器操作路径（给不熟悉命令行的接班人）

1. `python3 -m cablequorum.server --port 8732 --data /tmp/cq-handover-drill` 后访问 `http://127.0.0.1:8732`。
2. 顶部「导入录制」选 `packages/<包>/02-later-capture.json`（B-Δ 选 `variant-no-peer/02-later-capture-no-peer.json`）；在「交接件」页点「导入并复算」选 `01-sealed-receipt.json`——成功提示「交接件复算一致，已打开关联录制」，即栏①通过（与 `POST /api/verify` 同入口）。
3. 用时间轴/配对面板选 t=90（A）或 t=75（B）读各端口状态；计数面板查窗末刻度看 `measured/reset/first` 与 Mbps；承载/分流面板看流落点与出口负载；「下载负载 CSV」与随包 `03-forwarded-load.csv` 用 `cmp` 或表格工具比对。
4. 补证文件同样用「导入录制」导入，标题相同、标识不同，面板会显示新代次证据。

---

## 9. 真实夜班如何使用这套记录

- 复制 `handover/signoff/SIGNOFF-TEMPLATE.md` 为本班记录，按三栏逐项填写；演练已填版本见 `handover/signoff/signoff-record.md`，机读台账见 `signoff-ledger.csv`（UTF-8 CSV，可用表格软件或 `python3 -c "import csv,sys; ..."` 打开）。
- **配置班签字条件**：栏②对**工单计划内全部新成员**逐对给出双端 `ready` 证据（或对未互认成员列明最小补证并保持工单开启）。包 A 可结；包 B 主材料不可结，M2 补证录制核验通过后可结。
- **验收班签字条件**：栏③按方向签署到对应级别。L1 只能签端口增量事实；L2 可签落点相容但须注明缺对端计数对账；**只有 L3 才可交回承载验收**，且签署文本必须写明录制标识、流/方向、两端端口、计数窗与速率。包 A 主材料停 L2；包 B M1 达 L3（范围受限）；B-Δ 停 L1，补证后 L3。
- 证据纪律：① 一切结论带内容标识，标题仅作检索；② 补证一律作为新录制/新标识导入，不改写原包；③ 跨代/复位/缺测不推算速率；④ 转发 CSV 必须能由当前入口重导出并逐字节一致；⑤ 封存件被篡改时 `/api/verify` 整体 400 且无部分写入，不得手工改台账「修补」回执。

## 10. 材料再生与自检

材料由 `handover/tools/build_materials.py` 调用仓库现有规范化、封存、重放与 CSV 渲染内核确定性生成（标识为规范化内容的 sha256，输入字段顺序不影响结果）：

```bash
python3 handover/tools/build_materials.py   # 重写 packages/ 与 signoff/ 台账、证据表
python3 handover/scripts/rehearse.py        # 重新走查并断言
python3 -m cablequorum.verify               # 既有 11 组核验入口保持全绿
```

若修改材料字段后重生成，手册与签署记录中的标识/数值须以新 `manifest.json` 与 `evidence-table.md` 为准并同步更新；`rehearse.py` 的 230 项断言会捕捉任何证据漂移。

## 11. 边界说明

本工作台模型使用已归一化观测与整数秒，**不访问交换机、不发包**；哈希摘要用于可重复试算，`PROJECT_SPEC.md` 明确「现场设备映射需要另行核实」。本手册的演练结论只证明材料包在现有模型与入口下的可复算性和证据级别划分；真实割接的设备配置、现场采样与业务验收仍按现场流程执行。
