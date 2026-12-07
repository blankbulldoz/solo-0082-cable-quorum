# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查。正式自动化测试套件延后。

## 发布签字质量检查（组选举与分流）

`qa/` 提供独立、可重复的发布签字套件：`qa/domain-quorum.json` 是人工划定的小域录制（含东西端口顺序不同、两组合计容量并列、同刻两端更新、流结束恰逢换组四个现象），`qa/oracle.py` 是不依赖产品代码的规格预言机，`qa/expectations.json` 是带 blake2b 摘要的冻结落点表。套件通过真实 HTTP 服务入口逐项核对双端资格、组排名和方向出口，并做未来输入变异的前缀一致性差分与两个反例（错向端口但容量合法、未来改动暴露早刻污染）的变异负控。

```bash
bash qa/run.sh                 # 一条命令：编译 + cablequorum.verify 11 项健康检查 + qa/release_check.py
python3 qa/release_check.py     # 只跑签字套件（自动起临时服务；--base-url 可复查已运行服务）
```

方法、输入范围、预期来源、签字依据与失败重放（录制/时刻/端点/断言）见 `qa/SIGNOFF.md`；失败时生成 `qa/.last-failure/REPLAY.md`。
