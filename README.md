# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

录制与检修候选可设 `recover_wait`（恢复等待秒数，默认 0）：低于门槛或换组当刻停止承载，同一获选组需连续达标满该时长才恢复分流，等待到期即使无新观测也在时间轴生效。`examples/recovery.json` 演示短暂返稳、无观测到期与到期同刻掉链，可配合 `examples/holddown.json` 候选在检修页对照。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查。正式自动化测试套件延后。
