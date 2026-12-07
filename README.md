# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`POST /api/cutover` 接受 `{"id":"…","tick":…,"actions":[…],"key_flows":[…],"probes":[…]}` 的双端分开下发顺序规划，动作结构见 `examples/cutover-key-plan.json` 与 `examples/cutover-deadlock-plan.json`；返回最少累计关键流换口的稳定顺序、逐步配对/获选/分流证据，或覆盖全部合规顺序的不可行分类与死锁前沿。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。

顺序规划可离线演示并用独立全排列枚举交叉验证：

```bash
python3 -m cablequorum.cutover_demo
python3 -m cablequorum.verify cutover
```

`cutover_demo` 依次复算 `examples/cutover-key.json`（双端键切换：同一首尾下「逐对切换」全程安全、「先改全部西端键」在中途 `no_group`，规划器给出累计换口 6 次的唯一稳定最优序）与 `examples/cutover-deadlock.json`（90 个合规拓扑序全部被 `key_mismatch` 叠加关键流出口超额封死，并给出 6 个死锁前沿）。浏览器「切换顺序」页可一键载入这两份演示，也可对任意已导入录制选择交接时刻、录入两端可单独执行的端口动作、先后依赖和必须继续承载的关键流自行规划；原有「检修试算」单方案对照保持不变。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查（含 `cutover` HTTP 流程）。正式自动化测试套件延后，使用真实 HTTP 上的有界生产流程验收。
