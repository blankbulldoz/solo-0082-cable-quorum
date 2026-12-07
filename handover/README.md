# handover/ —— 夜班交接演练材料包

本目录是根目录 [`HANDOVER.md`](../HANDOVER.md) 手册的配套材料：两包**合成脱敏**演练材料、
已填签署记录、空白模板、机读台账，以及只驱动现有核验入口的演练脚本与材料生成器。

## 一条命令演练

```bash
python3 handover/scripts/rehearse.py            # 先跑 cablequorum.verify，再走全部场景（230 项断言）
```

手动分步演练（起服务、curl、逐项读数）见 [`../HANDOVER.md`](../HANDOVER.md) 第 2、4–6 节。

## 目录

| 路径 | 作用 |
| --- | --- |
| `../HANDOVER.md` | 交接手册主文档：三栏裁决规则、L0–L3 签署级别、两包分步命令、逐条溯源清单 |
| `scripts/rehearse.py` | 一键演练：临时干净数据目录 + 真实 HTTP 入口，断言 manifest 全部证据与台账标识 |
| `tools/build_materials.py` | 材料确定性生成器：复用 `cablequorum` 规范化/封存/重放/CSV 内核，可重复生成 |
| `signoff/signoff-record.md` | 本次演练已填签署记录（三栏宽表、C1–C11 溯源、两班签字栏） |
| `signoff/SIGNOFF-TEMPLATE.md` | 真实夜班空白签署模板 |
| `signoff/signoff-ledger.csv` | 11 行机读台账，每结论一行，含完整标识、端口、时刻/窗、最小补证、班次决定 |
| `signoff/evidence-table.md` | 生成器产出的证据表（与台账同源，短标识版） |
| `packages/pkg-a-crossgen/` | 包 A：双端互认充分；一侧计数跨采集代（栏②可结单，栏③停 L2 待补证） |
| `packages/pkg-b-dual-member/` | 包 B：约定方向 L3 可验收；计划另一成员 M2 缺互认；含 B-Δ 缺对端观测变体与补证 |

## 材料与核验的关系

- 所有 JSON/CSV 均由 `tools/build_materials.py` 经仓库现有内核计算；标识是规范化内容的
  sha256，因此重复生成得到相同文件与 ID。
- 演练脚本**不实现新的核验规则**，只调用既有 HTTP 入口
  （`/api/verify`、`/api/captures`、`/api/pairs`、`/api/counters`、`/api/frame`、`/api/export`）
  并对照 `manifest.json` 断言；既有全组检查仍以 `python3 -m cablequorum.verify` 为准。
- 所有地址使用 RFC 5737 文档段（`192.0.2.0/24`、`198.51.100.0/24`、`2001:db8::/32`），
  MAC 为本地管理位合成值，系统/端口/人员均为虚构脱敏标识。
