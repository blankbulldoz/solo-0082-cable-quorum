# 包 B · 河湾双新成员割接（约定方向 L3，计划另一成员缺互认；附 B-Δ 缺对端观测）

- 作业标题（封存录制与后采录制相同）：`河湾汇聚·双新成员割接交接`
- 脱敏端点：西 `HW-WEST-B` ↔ 东 `HW-EAST-B`
- 计划新成员（同组键对 `21:32`，1000 Mbps，组 `21:32:1000`）：
  - **M1（约定方向）**：`w20` ↔ `e20`；约定流 `hw-agree-b`（west→east，260 Mbps，l4）；决策 t=**75**，计数窗 **[60,90]**。
  - **M2（计划内另一成员）**：`w21` ↔ `e21`；主后采录制中 `e21` 全程无观测。

## 文件与标识

| 文件 | 角色 | 关键标识/值 |
| --- | --- | --- |
| `01-sealed-receipt.json` | 检修封存件（两场景共用，栏①） | receipt `693922cef258e85a9f0b53d4eb39c2c05130e793a2f6e01660219a1d6e1c4ccc`；封存录制 `773873a7cb24cc7ec3600f56783de4ddbb81908910982f490b268744aee7acfa`；result `1918fc0535d346b21eeed0039687db47d0331d01d6803ade0c57286f94e156ea` |
| `plan-input.json` | 原试算候选：限用旧锚 `w01` `[15,45)`，min_links=2 | t=15 候选组由 3 成员压到 w20/w21 两成员仍 up/2000，流重排 |
| `02-later-capture.json` | 后采主录制（M1 全证据；M2 缺 e21） | capture `a0a4cf40d82d1aff0aa1e746c6f21d1537ca779138f5408f2efb0e97e3d90930` |
| `03-forwarded-load.csv` | 转发负载 CSV（799 B） | sha256 `dbe3f03df6f1920a3a09ab7ffcfb3eb7a1eb4e4930f346b8df8ce3db975bce29` |
| `manifest.json` | 4 个场景的全部计算证据 | — |
| `supplement/05-later-capture-m2-recognized.json` | 补 e21 的 t=0/t=75 观测 → M2 互认 | capture `af80694a83c418baf0d88f2d228d523bbe4b9c51fcf55fc6d5651932c1bbc5cc`；组 3 成员；约定流按模 3 重落 `w21 bucket=2` |
| `variant-no-peer/02-later-capture-no-peer.json` | **B-Δ**：删除 e20 全部观测（计数保留） | capture `09083bd23e453ee87de66781c90a2d0fb9a66f7005a0cbbb6877fae5ceb97b57` |
| `variant-no-peer/03-forwarded-load-no-peer.csv` | B-Δ 转发 CSV（167 B，仅 below_min 空行） | sha256 `548ca4d408a7783deebb7dc1f47724d5fa5fe75c0dd76da1ffbd07a8a148d685` |
| `variant-no-peer/supplement/04-later-capture-peer-restored.json` | B-Δ 最小补证：补回 e20 观测 | 规范化内容与主录制相同 → capture `a0a4cf40…0930`（同一标识） |
| `variant-no-peer/supplement/04-forwarded-load-peer-restored.csv` | 补证导出 | sha 同主 CSV `dbe3f03d…` |

## 裁决（两种口径分别决定）

- **栏① 通过**：`/api/verify` 复算同一回执；原试算 `/api/compare` 可复现。
- **栏②（配置工单口径）**：
  - 主录制 t=75：M1 `w20/e20` 双 `ready`；M2 `w21=peer_unknown`、`e21=unseen` → **整个配置工单不能结束**。
  - 最小补证：`e21` 的 t=0/t=75 观测（`key=32, peer_system=HW-WEST-B, peer_port=w21, peer_key=21, speed=1000`，四资格真）。补证件核验后三对 ready、组 3 成员 → 可结单；注意落点随成员集重排。
- **栏③（承载验收口径）**：
  - 主录制就约定方向 M1 达 **L3**：w20 TX 260.0 与 e20 RX 260.0 同窗同代对账（epoch `hw-w20-g3`/`hw-e20-g3`，Δ975,000,000 B/30 s），`hw-agree-b→w20 bucket=1`，CSV 一致 → **验收班可交回该方向承载验收，范围限定 M1/[60,90]**；M2 缺口不扩大也不否定该结论。
  - **B-Δ**：e20 观测缺失时 `w20=peer_unknown/e20=unseen`、组 `below_min`（1<2）、流 blocked；但 w20 计数窗仍 `measured TX=260.0` → **发送端口增量最高只可签 L1**；补 e20 观测（其同代计数已齐）后恢复 L3。

手工命令见 `HANDOVER.md` §5–6；自动断言见 `python3 handover/scripts/rehearse.py`。
