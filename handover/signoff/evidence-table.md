# 演练证据表（由 handover/tools/build_materials.py 经现有核验内核计算）

标识均为 sha256 规范内容摘要前 12 位；完整值见各包 `manifest.json` 与 `signoff-ledger.csv`。

| 包/场景 | 栏 | 对象 | 裁决 | 级别 | 录制标识(后采) | 端口(西↔东) | 时刻/窗 | 关键实测 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A 砚桥跨代 / A-primary | ①原试算复算 | 检修封存件 | 可复算到同一结果 | receipt 校验通过 | `786ddd357fc2…` | — ↔ — | t=— / — |  |
| A 砚桥跨代 / A-primary | ②双端互认计划新成员 | 新成员 w10↔e10 | 是：双端 ready 且互指/键对/同速/同步全一致 | 互认成立 | `8657ef9be02c…` | YQ-WEST-A / w10 ↔ YQ-EAST-A / e10 | t=90 / [60,90] |  |
| A 砚桥跨代 / A-primary | ③约定方向实测流量 | yq-agree-a 西→东经 w10 | 部分成立：发送口 w10 同代增量 240.0 Mbps 且哈希落点 w10；对端 e10 窗口跨采集代无速率 | L2（发送端+落点，缺双端计数对账） | `8657ef9be02c…` | YQ-WEST-A / w10 ↔ YQ-EAST-A / e10 | t=90 / [60,90] | w10 TX 240.0（Δ900,000,000B，epoch yq-w10-gen1）；e10 reset（epoch yq-e10-gen1→gen2） |
| A 砚桥跨代 / A-supplement | ③约定方向实测流量（补证演练） | yq-agree-a 西→东经 w10 | 成立：e10 同代窗 RX 240.0 / TX 120.0，与 w10 双向增量对账 | L3 完整方向验收 | `a90db7a97247…` | YQ-WEST-A / w10 ↔ YQ-EAST-A / e10 | t=90 / [60,90] | w10 TX 240.0；e10 RX 240.0 / TX 120.0（同代 yq-e10-gen1） |
| B 河湾双成员 / B-main | ①原试算复算 | 检修封存件 | 可复算到同一结果 | receipt 校验通过 | `693922cef258…` | — ↔ — | t=— / — |  |
| B 河湾双成员 / B-main | ②双端互认计划新成员（M1） | M1 w20↔e20 | 是：双端 ready，键对 (21,32)/1000 互指一致 | 互认成立 | `a0a4cf40d82d…` | HW-WEST-B / w20 ↔ HW-EAST-B / e20 | t=75 / [60,90] |  |
| B 河湾双成员 / B-main | ②双端互认计划新成员（M2，计划内另一成员） | M2 w21↔e21 | 否：w21 全资格互指 e21，但 e21 全程无观测（w21=peer_unknown，e21=unseen） | 互认缺失（不可结整单） | `a0a4cf40d82d…` | HW-WEST-B / w21 ↔ HW-EAST-B / e21（无观测） | t=75 / — |  |
| B 河湾双成员 / B-main | ③约定方向实测流量（仅 M1 范围） | hw-agree-b 西→东经 w20 | 成立：双端观测互认 + w20/e20 同窗同代计数对账（260.0 Mbps）+ 哈希落点 w20 + 转发 CSV 复算一致 | L3 完整方向验收（限约定方向/M1/[60,90]） | `a0a4cf40d82d…` | HW-WEST-B / w20 ↔ HW-EAST-B / e20 | t=75 / [60,90] | w20 TX 260.0（Δ975,000,000B，hw-w20-g3）；e20 RX 260.0 / TX 140.0（hw-e20-g3） |
| B 河湾双成员 / B-supplement-m2 | ②双端互认计划新成员（M2 补证演练） | M2 w21↔e21 | 是：补入 e21 观测后双端 ready，获选组 3 成员 ≥ min_links=2 | 互认成立 | `af80694a83c4…` | HW-WEST-B / w21 ↔ HW-EAST-B / e21 | t=75 / — |  |
| B 河湾双成员 / B-variant-no-peer | ③约定出口缺对端观测（B-Δ） | hw-agree-b 约定出口 w20 的发送增量 | 仅能签 L1：w20 同代窗 TX 260.0 Mbps 是端口级实测增量；但 e20 无观测→w20=peer_unknown/e20=unseen，组 below_min(1<2)，约定流 blocked 无落点 | L1 发送端单口增量（不可签方向验收） | `09083bd23e45…` | HW-WEST-B / w20（约定出口/发送端） ↔ HW-EAST-B / e20（无观测） | t=75 / [60,90] | w20 TX 260.0（Δ975,000,000B，hw-w20-g3，measured）；e20 计数在但观测缺失，不能用于互认与方向归属 |
| B 河湾双成员 / B-variant-peer-restored | ③约定出口缺对端观测（补证演练） | hw-agree-b 西→东经 w20 | 成立：e20 观测补回后双端 ready、组 up(w01+w20)、流落点 w20、双端计数对账 | L3 完整方向验收 | `a0a4cf40d82d…` | HW-WEST-B / w20 ↔ HW-EAST-B / e20 | t=75 / [60,90] | w20 TX 260.0；e20 RX 260.0（hw-e20-g3） |
