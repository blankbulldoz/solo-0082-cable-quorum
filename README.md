# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

## 夜班交接演练

仓库附带可从干净工作区按步骤演练的交接手册 [`HANDOVER.md`](HANDOVER.md) 与脱敏材料包 [`handover/`](handover/README.md)：两包合成材料分别覆盖「双端互认充分但一侧计数跨采集代」与「约定方向可双端核验、计划另一成员缺互认」，并在第二包加练「约定出口缺少对端观测时发送端口增量只能签 L1、补什么才能签完整方向验收」。三栏裁决（原试算复算 / 双端互认 / 约定方向实测流量）、逐条标识与最小补证见 `handover/signoff/signoff-record.md`。

```bash
python3 handover/scripts/rehearse.py          # 沿用 cablequorum.verify 与现有 /api 入口，230 项断言走完全部场景
python3 handover/tools/build_materials.py     # 如需按现有内核重新生成脱敏材料与台账
```

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查。正式自动化测试套件延后。
