# 合缆 r008 · 组选举与方向分流改动 — 发布签字质量检查说明

本目录是为「合缆」组选举（`cablequorum/aggregation.py`、`pairing.py`）与方向分流
（`cablequorum/distribution.py`、`hashing.py`、`replay.py`）改动补的一套**独立、可重复**
质量检查。判定全部经过现有 HTTP 服务入口（`python3 -m cablequorum.server`，与 README
相同的启动方式），预期不取自被测代码的输出，而取自 `PROJECT_SPEC.md` 规则的独立重写。

- 日常一条命令：`bash qa/run.sh`（编译 → 现有 11 个健康工作流 → 本套件，全绿退出 0）
- 只跑签字套件：`python3 qa/release_check.py`（自动在临时数据目录启动真实服务子进程）
- 复查已运行的服务：`python3 qa/release_check.py --base-url http://127.0.0.1:8732`
- 机器可读逐项证据：`qa/last-signoff.json`（每次运行重写，已 gitignore）
- 失败重放包：`qa/.last-failure/REPLAY.md`（仅失败时生成，已 gitignore）

最近一次完整运行（2026-12-07，Python 3.11.2，无第三方依赖）：**2278 个证据项全部通过**；
其中小域 14 刻 841 个、yard 9 刻 695 个 granular 逐项比对点零失配，两个变异负控按预期
抓到植入缺陷。小域内容标识 `67a0e606546d865fb0c03aee56cccefad42abda4d5737024b9f7634749cb37f9`，
yard 内容标识 `e5d0cafeaad460d5e3ac3b1ef5f7ab79d651f6be6a56c3434d978ead734b4d84`，
多次运行保持不变（内容哈希寻址）。

---

## 1. 签字对象与检查边界

**签字对象**：双端资格 → 候选配对 → 组排名/门槛 → 按方向哈希映射到发送端端口 →
出口负载与超额归集这一条链路的当前基线行为（提交 `90bb3ef` 之上的工作区）。

**检查入口**：真实回环 HTTP 服务的 `POST /api/captures`、`GET /api/frame|pairs|loads|counters|timeline`、
`GET /`。套件自身不 import `cablequorum` 任何判定模块；只在「变异负控」阶段把
`cablequorum/` 复制到临时目录并打补丁，再以同一 CLI 入口启动**缺陷副本**验证断言有鉴别力。

**覆盖与不覆盖**：

| 范围 | 由谁签 |
| --- | --- |
| 小域四现象 + 双端资格逐项 + 组排名 + 方向绝对落点 + 容量守恒 + 前缀不变量 + 反例负控 | 本套件 `qa/release_check.py` |
| yard 真实录制的同链路 9 刻逐项对照 + 既有锚点（t9/t13/t29/t42） | 本套件 |
| 结构规范化、重排同 id、重复拒绝、404、计数窗口、检修对照、封存/交接复算、CSV 导出 | 现有健康检查 `python3 -m cablequorum.verify`（`qa/run.sh` 第 2 阶段，11/11） |
| 浏览器交互、静态页面资源 | 现有 verify 的 `GET /` 与本套件 `GET /` 首页断言；不做浏览器自动化 |
| 真实交换机/发包、现场哈希映射 | 模型外责任，`PROJECT_SPEC.md` 已声明「现场设备映射需要另行核实」 |

## 2. 我划定的输入范围

### 2.1 主输入：可读合成小域 `qa/domain-quorum.json`

刻意把评审要求的四个现象压进一个 24 秒、8 端口、4 条物理配对、2 个聚合组的最小可算域，
所有字段都是人可读的整数与字符串，没有隐藏状态：

| 要素 | 设计 |
| --- | --- |
| 系统 | west=`qa-west`，east=`qa-east`（不同标识，互指校验可判定） |
| 配对（交叉命名） | G1 键对 `(100,200)`：`w1↔e3`、`w2↔e1`；G2 键对 `(101,201)`：`w3↔e2`、`w4↔e4`。速率均 1000，`min_links=2` |
| 东西端口顺序不同 | G1 西向按名排序为 `[w1(e3), w2(e1)]`，东向按名排序为 `[e1(w2), e3(w1)]`：**同一个 slot 0 在两侧指向不同物理线** |
| 两组合计容量并列 | t0 与 t12 两组都是 2×1000=**2000 并列**，按 `(键对,速率)` 元组稳定裁决 G1 `100:200:1000` 胜出 |
| 同刻两端更新 | t10 同批更新 `w1` 与 `e3`（同一根线的两端同时断载波）；t12 同批双端恢复；t16 同批更新 `w2`（西失步）与 `e2`（东断载波，跨两个组）；t18 同批双端恢复 |
| 流结束恰逢换组 | 4 条 G1 流 `ce-key-west/ce-mate-west/ce-key-east/ce-mate-east` 的 `end` 都恰为 **10**；t10 正是 G1→G2 换组刻。半开区间 `[start,end)` 下 t9 仍在 G1 承载，t10 既换组又已消失 |
| 其余流 | `span-west [0,22)`、`born-west [10,20)`（起点恰为换组刻）、`span-east [6,22)`（中途启动）、`night-east [14,20)`；8 条流速率 120–600，基线无超额（容量账另有 yard 的 230 超额对照） |
| 资格戏剧刻 | t16：`w2=waiting`、`e1=peer_waiting`、`e2=down`、`w3=peer_down`；两组各剩 1 成员 → 获选 G1 `below_min` → 4 条活动流全部 blocked；t18 恢复 |
| 计数 | w1 三代采样（首样/同代 0→4 得 200/150 Mbps/换代 t8 reset）、e1 窗口 2→6 得 125/62.5 Mbps、e3 同代小增量 |

检查刻矩阵 `[0,2,6,9,10,11,12,14,16,17,18,20,22,24]` 覆盖：初始并列、中途流启动、
换组前最后刻（9）、换组刻与次日（10/11）、并列回归（12）、below_min 双刻（16/17）、
恢复（18）、流结束边界（20/22/24）。

### 2.2 第二输入：`examples/yard.json`（项目自带真实形态录制）

不修改它，作为**跨录制锚点**：10 端口、5 条配对、2 组、6 流、12 采样，含 e04 t9 失步、
w02 t13 断载波、e02 t29 键冲突、t20 两组 2000 并列、t35 修复、t42 终点无流。
检查刻 `[0,9,12,13,20,26,29,35,42]` 全部是它的边界/戏剧刻，并把现有 `verify.py`
的硬编码锚点（t9 `e04=waiting/w01=peer_waiting`、t29 双键 `key_mismatch`、t0 10 个 ready、
t0 选 `17:27:1000`、t13 选 `18:28:1000`、t42 offered=0、导出含 t13 w04）作为冻结向量
重新经 HTTP 验证——独立 oracle 与既有健康检查对同一事实给出一致答案，构成第二意见。

### 2.3 输入范围的理由

小域负责「现象可构造、预期可手算、反例可复现」；yard 负责「规则在真实密度和既有
过渡序列上同样成立，且不与已签字的健康检查矛盾」。两者都通过同一个服务入口、同一个
独立 oracle 判定，避免「只在为测试定制的形状上通过」。

## 3. 预期从何得出（三层来源，互不循环）

1. **规格层**：`PROJECT_SPEC.md`「记录与计算」第 1–2 条原文规则——双方互指、对端键与
   实际一致、同速、两端同步并允许收发才成候选；按双端聚合键对和速率分组；组按总速率
   降序再以键对和速率稳定裁决；最少成员数只作用于获选组；流区间 `[start,end)`；按方向
   键经确定性摘要映射到**按发送端端口名排列**的获选列表；按发送端分别累计、各方向独立
   额定容量。
2. **独立预言机**：`qa/oracle.py` 用标准库（`hashlib.blake2b`）从上述规则重新实现
   `prefix_latest / assess / resolve / elect / bucket / distribute / counter_view`，
   **不 import `cablequorum` 任何模块**。哈希契约按基线实现中冻结的参数复算：
   blake2b-8、`person=b'CableQuorum-v1'`、NUL 连接字段（l4=`src,dst,protocol,sport,dport`）、
   大端整数对成员数取模。
3. **人工冻结向量**：`qa/expectations.json` 把关键落点的**哈希输入串、16 位摘要、bucket、
   预期端口/对端**连同选举与资格锚点固化为受版本控制的文件。套件先验证冻结摘要与 oracle
   重算一致（防誊错），再验证 HTTP 实际响应与冻结向量一致。评审可脱离套件用一行命令
   人工复算任一摘要，例如 `ce-key-west`：

   ```bash
   python3 -I -c "import hashlib;k='192.0.2.10\x00198.51.100.10\x00tcp\x0040000\x00443'.encode();d=hashlib.blake2b(k,digest_size=8,person=b'CableQuorum-v1').digest();print(d.hex(), int.from_bytes(d,'big')%2)"
   # 727642805891a082 0  -> slot0 -> 西向列表 [w1/e3, w2/e1] -> w1
   ```

   该摘要值在设计期由独立草稿脚本（直接调 `hashlib` 的另一份小实现）算出，与 `oracle.py`
   和 HTTP 结果三方相同。

## 4. 评审第一件事：逐项核对了什么（确认清单）

套件对每个检查刻拉取 `/api/frame`（并显式再走 `/api/pairs`、`/api/loads`、`/api/counters`），
与预言机逐字段比对；全量比对点写入 `qa/last-signoff.json`（stage 以 `oracle-frame/t<刻>`
开头，每条含 `ok/expected/actual/basis`）。维度如下：

- **双端资格（每刻 × 每端口）**：8（小域）/10（yard）个端口的 `status`
  （ready/down/waiting/peer_unknown/peer_down/peer_waiting/peer_mismatch/key_mismatch/
  speed_mismatch/isolated/unseen）全部一致；同时比对证据里回显的 `observed` 观测对象
  （含 tick 与全部声明字段），确保「先全部应用同刻批次、再求值」和前缀状态正确。
  关键逐项锚点已在 `expectations.json` 的 `pair_vectors` 中固化（如小域 t16 的
  `w2=waiting / e1=peer_waiting / e2=down / w3=peer_down`；yard t9/t29 锚点）。
- **组排名（每刻）**：完整 `aggregate` 规范一致——`status`（no_group/below_min/up）、
  `selected.id/capacity/members`、`groups` 的**完整有序列表**（id、capacity、成员配对）。
  重点裁决表：

  | 录制 | 刻 | 排名顺序（容量） | 获选 / 状态 | 裁决依据 |
  | --- | --- | --- | --- | --- |
  | 小域 | 0,9 | `100:200:1000`(2000,2) → `101:201:1000`(2000,2) | G1 / up | 容量并列，键元组小者胜 |
  | 小域 | 10,11 | `101:201:1000`(2000,2) → `100:200:1000`(1000,1) | G2 / up | 同刻双端断 w1/e3，G1 掉一员 |
  | 小域 | 12 | G1(2000,2) → G2(2000,2) | G1 / up | 双端恢复，并列再裁决回 G1 |
  | 小域 | 16,17 | `100:200:1000`(1000,1) → `101:201:1000`(1000,1) | G1 / **below_min** | 同刻跨组各残 1，门槛 2 |
  | 小域 | 18–24 | G1(2000,2) → G2(2000,2) | G1 / up | 同刻双端恢复 |
  | yard | 0 | `17:27:1000`(3000,3) → `18:28:1000`(2000,2) | G17 / up | 容量优先 |
  | yard | 13 | `18:28:1000`(2000,2) → `17:27:1000`(1000,1) | G18 / up | e04 失步+w02 断，G17 仅 w03 |
  | yard | 20 | `17:27:1000`(2000,2) → `18:28:1000`(2000,2) | G17 / up | 并列键裁决（新覆盖的并列时刻） |
  | yard | 29 | G17(2000,2)… | G17 / up | e02 键冲突剔除 w02 配对 |
  | yard | 42 | G17(3000,3) | G17 / up，活动流 0 | 终点语义 |

- **方向出口（每条活动流 × 每刻）**：`status/port/peer/bucket` 四字段逐流一致；
  冻结向量给出绝对落点，例如小域 t2：

  | 流 | 方向/模式 | 摘要 bucket | 正确出口（发送端→对端） | 该列表的排序依据 |
  | --- | --- | --- | --- | --- |
  | ce-key-west (600) | west/l4 | `72764280…` mod2=0 | **w1 → e3** | 西向名序 `[w1,w2]` |
  | ce-mate-west (300) | west/l4 | `6beb7a00…` mod2=1 | w2 → e1 | 同上 |
  | span-west (200) | west/l4 | `708f0fd7…` mod2=0 | w1 → e3 | 同上 |
  | ce-key-east (600) | east/l3 | `8cb6335c…` mod2=0 | **e1 → w2** | 东向名序 `[e1,e3]`（与西向 slot0 不同线） |
  | ce-mate-east (300) | east/l3 | `dd320c31…` mod2=1 | e3 → w1 | 同上 |

  换组后的重投影也逐项核对：t10 起 `span-west/born-west` 落 G2 西向 `w3→e2`、
  `span-east` 落 `e2→w3`；t16 全部 blocked 且 `loads=[]`；t18 回到 G1 落点。
  yard 侧同样核对了 count 随成员数变化导致的改模（如 `receipt-east` 摘要
  `6dd5d9c9…` 在 t0 count=3 落 e02，t9 成员变 2 后 mod2=0 落 e01，并与
  `backup-east` 同口形成 e01=1230/容量 1000/**excess 230** 的真实过载表示）。

- **容量与守恒（仅靠 HTTP 载荷即成立）**：每个负载行 `rate == 其 flows 速率之和`、
  每条流的 `port` 必须等于归集它的负载行端口、`excess == max(0, rate-capacity)`；
  每个方向「转发流速率合计 == 负载行速率合计」；非 up 时所有活动流 blocked 且
  负载表为空。小域基线全部 excess=0；yard t9/t13 的 excess=230 被精确复算。

- **计数（冒烟 + 冻结向量）**：小域 w1 t4 `measured window=[0,4] tx=200.0/rx=150.0`、
  t8 `reset`；e1 t6 `125.0/62.5`；t2 w1 `missing`。计数深窗/换代/下降/环绕由
  `verify counters` 继续覆盖。

## 5. 评审第二件事：改掉未到时刻的输入，哪些早先公开结果必然一致

### 5.1 命题与机制

重放语义是**前缀式**的：查询刻 T 时，观测只应用 `tick ≤ T` 的批次（同刻批次整体
`latest.update` 后才求值）；流活性由 `start ≤ T < end` 决定；计数差分链按端口时间序
只引用前一样本。因此对任意早刻 T，**凡是生效时刻严格晚于 T 的输入改动，都不得改变
T 的公开结果**。套件把这条性质做成对真实服务的差分实验，而不是读代码推断。

### 5.2 变异矩阵（基录制 D 与三个未来变异分别导入同一服务，得到不同内容 id）

| 变异 | 改动（只动未来） | 比较的早刻 T | timeline 早行 cutoff |
| --- | --- | --- | --- |
| V1 `future-obs-t18` | t18 的 `west/w2` 观测 `sync:true→false`（该批在 D 中是恢复批） | 0,2,6,9,10,11,12,14,16,17（均 <18） | tick<18 的行 |
| V2 `future-flow-add-t20` | 新增流 `late-probe [20,24) 420Mbps` | 0,2,9,14,16,18,19（均 <20，新流不活跃） | tick<20 的行 |
| V3 `future-flow-end-edit` | `span-west` 的 end `22→23`（速率/哈希字段不动） | 0,2,9,14,16,18,20,21（均 <22，活性不变） | tick<22 的行 |

每个 (变异, T) 都比较 `GET /api/frame` 整帧规范 JSON 以及 `/api/pairs`、`/api/loads`、
`/api/counters` 三个分视图；timeline 比较 cutoff 之前的全部汇总行。**103 个前缀断言
全部一致**。V3 在 T=22 如期出现差异（旧 end=22 使流在 t22 不活跃，新 end=23 仍活跃），
反向证明差分矩阵的时刻边界是有效力的。

**可以签字的「必然一致」清单**：在上述 cutoff 之内，基录制与未来变异录制的
frame（含资格证据回显、选举、全部流落点、负载、计数）、三个分视图、timeline 早行
逐字节（规范序列化后）相同。注意这是有范围的结论：T 到达变异生效刻之后的结果当然
允许且应当变化（套件也核对了 V1 在 t18 后、V3 在 t22 的变化方向）。

## 6. 「绝对落点」与「跨录制一致性」各凭什么能签

- **绝对落点凭什么签**：一个端口名结论要同时过三关——(a) `expectations.json` 中
  带 blake2b 摘要和输入串的冻结值（设计期手算/独立草稿算出，评审可一行复算）；
  (b) `qa/oracle.py` 从规格独立重算的 bucket/排序/归集；(c) 运行中真实 HTTP 服务
  返回的实际 `port/peer/bucket`。三者任一不符即失败并给出 expected/actual。此外
  同一刻重复 GET 规范一致（5 个重复点全过），录制 id 等于 `sha256(规范内容)`
  （`canonical.identifier` 独立重算一致），说明落点不是某次运行的偶然状态。
- **跨录制一致性凭什么签**：(1) 小域与 yard 由**同一个独立预言机、同一套 HTTP 断言**
  判定，规则解释只有一份且来自规格；(2) yard 的关键事实与既有 `cablequorum.verify`
  健康锚点互相印证（两套独立检查对 t9/t13/t29/t42 的结论相同）；(3) 两类录制各自做
  「四类行全部逆序重导 → 同一内容 id → 同刻帧规范一致」，证明结果只由规范内容决定、
  与行序/导入批次无关；(4) 前缀不变量在两个形状上的方法同样适用（小域矩阵 + yard
  锚点），内容寻址存储之间互不污染（每次运行用全新临时 SQLite 数据目录）。

## 7. 两个可复查的反例场景（套件内置为变异负控）

### CE-1 · 关键流被算到错误方向端口，但容量仍然合法

- **录制/时刻/流**：`qa/domain-quorum.json`，`tick=2`，关键流 `ce-key-west`
  （west 向 l4，600 Mbps，摘要 `727642805891a082`，bucket 0）。
- **正确行为（服务实际返回，已冻结）**：西向获选 G1 成员按发送端名排序
  `[w1↔e3, w2↔e1]`，slot0 → **w1**。t2 西向负载：`w1=800`（ce-key-west 600 +
  span-west 200）、`w2=300`（ce-mate-west），excess 全 0。
- **缺陷规则**：分流列表误按**对端侧端口名**排序（产品里对应把
  `sorted(..., key=lambda pair: pair[side])` 错成 `pair[OTHER[side]]`）。
  缺陷西向序变为 `[w2↔e1, w1↔e3]`，同一 bucket0 的关键流被算到 **w2**；
  三条西向流整体交换：缺陷负载 `w2=800`（key+span）、`w1=300`。
  东向同构：`ce-key-east` 正确落 `e1`，缺陷落 `e3`（缺陷负载 e3=600、e1=300）。
- **为什么容量检查抓不到**：缺陷投影下所有出口 `rate ≤ capacity=1000`，
  `excess` 全为 0（t2 最大负载 800；即使在 t9 带上 span-east，东向被错置的 e3
  也只有 850）。容量/超额守恒只能证明「账平、不超载」，不能证明「哈希槽位对应的
  发送端端口正确」；只有逐流冻结落点断言能抓。
- **套件如何复查**：`release_check.py` 的 `mutation-teeth/CE1` 把 `cablequorum/`
  复制到临时目录、对 `distribution.py` 植入该一行排序缺陷、用同一 CLI 启动变异服务器，
  再跑同一套 oracle 对照。运行结果（本次）：断言如预期抓到
  `flow ce-key-west.port expected='w1' actual='w2'`，且变异服务 `/api/loads`
  所有行 excess=0 —— 负控通过，证明签字断言对该缺陷有鉴别力。
- **人工复查**：`bash qa/run.sh` 看 `mutation-teeth/CE1` 两行；或按第 9 节起服务后
  手动 `curl /api/frame?id=<domain id>&tick=2` 核对 `ce-key-west.port=w1`，
  再用 `qa/oracle.py` 的 `ordering='peer'` 投影复现 w2 错置与合法容量表
  （`python3 -I -c "import sys;sys.path.insert(0,'qa');import oracle as O,json;r=O.load_recording('qa/domain-quorum.json');f=O.predicted_frame(r,2,ordering='peer');print([(a['id'],a['port']) for a in f['flows']]);print([(x['port'],x['rate'],x['excess']) for x in f['loads']])"`）。

### CE-2 · 只有改动未来输入后，才暴露较早时刻被污染

- **基录制 D**：小域在 t10/t12 断开又恢复 pair A、t16/t18 跨组降级又恢复；**t18 恢复
  批次把 w2/e2 还原为 t0 声明**，所以录制终态（t24）与 t0 初始状态完全相同。
- **未来变异 V1**（`qa/.generated/domain-future-v1.json`，失败束中也有副本）：
  仅把 t18 的 `west/w2` 观测改为 `sync=false`，t2 及以前的输入一字未动。
- **必须保持的公开结果**：真实（正确前缀重放）服务上 `D@t2` 与 `V1@t2` 的整帧及三个
  分视图规范 JSON 完全一致：获选 `100:200:1000/up`，8 端口全 ready，
  `ce-key-west→w1`。这正是前缀不变量矩阵中 `future-obs-t18 @t2` 的断言。
- **污染型缺陷模型**（共享游标/全量索引/未来批次覆盖一类重放错误）：在正常前缀状态
  上再覆盖「全录制最大刻批次」。作用于 **D@t2** 时，覆盖进来的 t18 批次与 t0 状态
  语义相同（w2/e2 都已恢复），所以选举/落点与正确结果一致——**缺陷在基线上潜伏，
  单跑 D 的任何检查都看不到**（仅有证据回显 `observed.tick=18` 这类时间戳痕迹，
  细粒度 canonical 对照可识别）。作用于 **V1@t2** 时，被提前的 t18 `w2 sync=false`
  使 `w2=waiting、e1=peer_waiting`，G1 只剩 w1/e3 一个成员，排名变为
  G2(2 成员,2000) 优先 → **t2 的早期公开结果被污染成 `101:201:1000` 获选、
  流改落 G2 端口**；此时 D@t2 与 V1@t2 的前缀差分立即失败。
- **套件如何复查**：`ce2-control` 两条断言先用独立泄漏预言机证明「D 上潜伏、V1 上
  暴露」的反例结构；`mutation-teeth/CE2` 再把 `replay.py` 植入「每轮强制叠加最大刻
  观测批次」的缺陷并启动真实变异 HTTP 服务，验证：(1) 变异服务器在 D@t2 的**决策项**
  零失配（潜伏；仅 2 个 `observed.tick` 回显差异）；(2) 导入 V1 后 t2 前缀差分不等，
  选中组从 `100:200:1000` 翻成 `101:201:1000`。本次运行三条 CE2 负控全部按预期通过。
- **人工复查**：运行套件后查看 `qa/.generated/domain-future-v1.json`；起服务分别
  POST `qa/domain-quorum.json` 与该变异文件，取两个 id，比较
  `curl '/api/frame?id=<D>&tick=2'` 与 `curl '/api/frame?id=<V1>&tick=2'`
  （正确服务下应逐字节同构；若某实现发生未来污染，两者的 `aggregate.selected.id`
  会不同）。

## 8. 日常运行、失败重放与健康检查

```bash
cd /workspace
bash qa/run.sh                 # 一条命令：compileall + cablequorum.verify（11 工作流）+ 签字套件
```

`qa/run.sh` 也接受透传参数，例如 `bash qa/run.sh --no-teeth`（跳过变异服务器）或
`python3 qa/release_check.py --base-url http://127.0.0.1:8732` 复查手工起的服务。

失败时套件退出码为 1，并写出 `qa/.last-failure/REPLAY.md`，其中包含：

1. 一条命令复跑方式与手动起服务/导入/查询的 curl 模板；
2. 失败表：阶段、检查项、**预期值、实际值、断言依据**（规格条款/预言机/冻结向量）；
3. 所需录制副本（`domain-quorum.json`、`yard.json`、`expectations.json` 与
   V1/V2/V3 未来变异录制）；
4. 每个失败项对应的**录制标识、时刻 tick、HTTP 端点**（报告 `qa/last-signoff.json`
   含全部 2278 项的 expected/actual/basis 与两个 capture id）。

重放某个失败项的最小路径：

```bash
python3 -m cablequorum.server --port 8732 --data /tmp/cq-replay-data
curl -s -X POST localhost:8732/api/captures -H 'Content-Type: application/json' \
  --data @qa/domain-quorum.json          # 返回 {"id":"67a0e606…"}（内容哈希，稳定）
curl -s 'localhost:8732/api/frame?id=67a0e606546d865fb0c03aee56cccefad42abda4d5737024b9f7634749cb37f9&tick=16'
curl -s 'localhost:8732/api/pairs?id=…&tick=16'
curl -s 'localhost:8732/api/loads?id=…&tick=2'
```

现有健康检查不受影响且仍是发布闸门的一部分：`python3 -m compileall -q cablequorum`
与 `python3 -m cablequorum.verify`（intake/reopen/pairing/election/timeline/load/
counters/trial/seal/handoff/export 共 11 项）在本次工作区全部 OK；README 记载的
手工启动命令 `python3 -m cablequorum.server --port 8732 --data .cable-quorum-data`
与 `http://127.0.0.1:8732` 入口保持可用（套件的 `--base-url` 模式已对该启动方式实测通过）。

## 9. 签字结论

- 约定小域内，**双端资格（逐端口逐刻含证据回显）、组排名（完整有序组表与门槛状态）、
  方向出口（逐流 bucket/端口/对端与负载守恒）已逐项核对**，证据见
  `qa/last-signoff.json` 与本文件第 4 节裁决表。
- 对「未到时刻的观测或流」的三类未来变异，**早于变异生效刻的公开 frame/pairs/loads/
  counters/timeline 结果在真实服务上规范一致**；CE-2 反例证明该断言对未来污染类缺陷
  有鉴别力（缺陷在基线潜伏、未来改动后暴露）。
- CE-1 反例证明逐流落点断言能抓住「容量合法但方向端口错误」的分流缺陷；CE-1/CE-2
  均通过临时变异包 + 真实 HTTP 服务的负控复现。
- 运行方式一条命令、零第三方依赖、输入为仓库内可读 JSON 或 examples 录制、失败产物
  自带录制/时刻/断言依据，可由任意复查者独立重放。

**建议签字范围**：r008 合缆组选举与方向分流改动在上述小域与 yard 锚点上的
资格判定、排名裁决、绝对落点、容量归集与时间前缀一致性；计数深窗与封存交接等仍以
`cablequorum.verify` 11 工作流的通过为签据。
