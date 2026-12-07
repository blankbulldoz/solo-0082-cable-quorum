# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

「检修审批」页提供供电域掉电组合审批：一键载入 `examples/approval-case.json`（三号配线柜，三个供电域、两份标签分别为 `07-A`/`07-B` 的接线记录、八个断电组合），可登记供电域覆盖端口（同一端口允许被多个域重叠覆盖）、编辑接线链路与本批组合、输入现场标签值复核。试算给出每组合在每份接线记录下的放行/否决、直接放行与凭标签放行分类、每条许可覆盖的接线记录、首个失守刻、获选组、方向出口与现场供电域、最小失守组合的真子集核验，以及「`A` 失守 → 加断 `B` 切到 18:28 候补组恢复」的可复核见证；逐刻流落点和出口负载可展开核对，裁决可下载 JSON 或封存。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。审批接口为 `GET /api/approval/demo`（取演示申请单）、`POST /api/approval/evaluate`（或 `POST /api/approval`）与 `POST /api/approval/seal`，请求体为 `{"capture":{…},"application":{…},"observed_tag":"07-A"?}` 或 `{"id":"<录制标识>","application":{…}}`；封存裁决经 `GET /api/approvals` 与 `GET /api/approvals/<id>` 取回。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查，`python3 -m cablequorum.verify approval` 单独验收检修审批合同（真实 HTTP + 演示申请单）。正式自动化测试套件延后。
