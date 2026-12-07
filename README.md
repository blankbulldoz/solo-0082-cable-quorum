# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。

计数差值核验（工单证据）：在「端口复核」页底部的「计数差值核验」区选择一对端口、发送方向（西→东取西端 TX 与东端 RX，反向同理）和 `[start,end)` 整数秒时段，可再给告警切点 `cut` 与左右两段字节容差。`POST /api/reconcile`（或 `GET /api/reconcile?id=…&west=…&east=…&direction=west&start=…&end=…&cut=…&tol_left=…&tol_right=…`）用两端实际自然采样窗口的已知总量和端口速率上限，输出整段发送减接收的紧范围、各段范围与必超/可能超标记，并把「切点两侧必有一段超差」（`cut.disjunction.guaranteed`，整段下界大于两段容差之和或某段下界已越容差）与「能否指认具体段」（`cut.attribution`）分开。仅当所选端口对在区间内逐检查点连续就绪、两端自然窗口同代有效且覆盖区间时 `signable=true`；复位、同代下降、配对更换、缺锚样、样本超速率上限都会生成带影响范围和原始样本的 `issues`。`POST /api/reconcile-sign` 在可签署时生成内容寻址的差值核验签署件（模型 `cq-reconcile-1`），经 `GET /api/reconciliations` 与 `/api/reconciliations/<id>` 列表/下载，并可由 `POST /api/verify` 独立复算。一键演示按钮载入 `examples/reconcile-demo.json` 与 `examples/reconcile-preset.json`：两端采样边界错开（发送端 0/10/20，接收端 0/6/20）且接收端 `[6,20)` 窗口跨过切点 10，整段差值确定为 30,000,000 字节，两段容差各 10,000,000（和 20,000,000），故两侧必有一段超差，但左段范围 `[-10M,35M]`、右段 `[-5M,40M]` 均未整体越容差，无法指认具体段。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查（含 `reconcile` 错峰差值、切点合取与四类异常的真实 HTTP 验收），或 `python3 -m cablequorum.verify reconcile` 单独运行核验工作流。正式自动化测试套件延后。
