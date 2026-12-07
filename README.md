# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

「关键流选组」页面向同一个检修时段的多份可能同时负载：值班员提交各负载中两侧在跑的流与速率，并给出两类承诺——带宽承诺（`critical` 关键流集合，比较每组在**任一份负载**下至少能通过多少关键流速率，取最差负载为保底）与点名承诺（`named` 指定流，优先保住最多条；每条流只有在它出现的每一份负载里都按发送端哈希落点、且同口不过额才算获承诺）。候选组仍按既有容量序排列，低于 `min_links` 的组不可接管；普通流造成同口过额同样判定关键流失守。最高分并列时保留基线当前仍合格的组，否则沿用容量稳定排序。页面给出每组逐负载、逐方向、逐流的通过/失守证据，可导出明细 CSV 与证据 JSON，并可一键跳到时间轴复核第 `at` 秒的组与流。

同一份输入下两种承诺会选出不同组的完整例子：录制 `examples/keyflow.json`（3 成员组 `12:22:1000`、2 成员组 `11:21:1000`、单成员门槛组 `13:23:1000`，第 10/18 秒还有成员中断与恢复的组变化）与请求 `examples/keyflow-choice.json`（`load-day`、`load-peak` 两份负载）。结果：带宽承诺选 `12:22:1000`（保底 900 Mbps 对 400 Mbps），点名承诺选 `11:21:1000`（3/3 对 2/3）；推翻带宽优先组点名承诺的证据是 `load-peak` 负载、东端发送方向、`kb-e2` 出口上点名流 `ne-2`（300 Mbps）与普通流 `op-e`（750 Mbps）同口 1050/1000、超额 50 Mbps。命令行可直接复演：`python3 -m cablequorum.commitment`（加 `--csv` 输出明细 CSV）。默认的容量排序与 `POST /api/compare` 检修对照策略保持不变。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`POST /api/commitment` 接受 `{"id":"…","at":<秒>,"plan":{…},"critical":[…],"named":[…],"bandwidth_target":<可选>,"scenarios":[{"id","title","flows":[…]}]}`，同时返回两种承诺的排序、选中组、同分裁决、逐组逐负载追踪与分歧推翻证据，结构见 `examples/keyflow-choice.json`；`POST /api/commitment/export` 用同一请求体返回组×负载×流的明细 CSV。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出录制方向负载 CSV。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查（含 `commitment` 工作流），也可单独运行 `python3 -m cablequorum.verify commitment`。正式自动化测试套件延后。
