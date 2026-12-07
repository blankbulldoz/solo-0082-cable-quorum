# 合缆

在浏览器复核双端链路聚合的成员资格、方向流落点与端口计数，再试算检修窗口并封存交接证据。

```bash
python3 -m cablequorum.server --port 8732 --data .cable-quorum-data
```

访问 `http://127.0.0.1:8732`。选择「载入演示录制」或导入与 `examples/yard.json` 同结构的 JSON。轨迹包含端口配对中断、候补组接管、采样复位和结束时间碰到流停止。检修页可装入演示候选，随后选择时间点核对两侧组和分流结果。交接页可封存、下载 JSON、重新导入复算，也可下载对应录制的方向负载 CSV。

Python 3.10 或更高版本，无第三方依赖。数据写入 `--data` 指定目录。使用 Ctrl+C 退出。服务器只监听回环地址；模型输入和演示数据可完全离线运行。运行机制和边界见 `PROJECT_SPEC.md`。

HTTP 路径以 `/api/` 开头。`POST /api/captures` 保存录制，`GET /api/captures` 返回索引，`GET /api/captures/<id>` 读取规范内容。`GET /api/<视图>?id=<id>&tick=<秒>` 可读取 `timeline`、`pairs`、`frame`、`loads` 和 `counters`。`POST /api/compare` 与 `POST /api/seal` 接受 `{"id":"…","plan":{…}}`，候选结构见 `examples/outage.json`。`GET /api/receipts` 列出封存件，`GET /api/receipts/<id>` 下载，`POST /api/verify` 导入复算，`GET /api/export?id=<id>` 导出 CSV。

### 哈希模式离线核验（接班核验入口）

录制里填写的双向哈希只是交接抄录，不能当作结论。打开「哈希核验」页，选择已保存录制（或一键载入 `examples/attribution-task.json` 换组演示任务），逐条录入可信出口记录的时刻、发送端、流与实见出口：

- 对每条记录分别计算 L2/L3/L4 在当刻获选组发送端有序成员上的桶位与预测出口，列出能解释观测的模式和每个被排除模式的桶位、预测值与排除依据；
- 三类结论分开标注：`缺测`（记录未带回出口，不约束候选）、`模式之间分不开`（多个模式在该点落到同一出口）、`矛盾`（时刻不在流 `[start,end)` 活动区间、获选组 `no_group/below_min`，或实见出口不属于当刻获选组成员、乃至三种模式无一可解释）；
- 两端候选按方向独立做笛卡尔积，输出 3×3 组合矩阵、抄录模式的存活/排除/唯一确认状态和报告指纹。

补查点只能来自值班员给出的菜单（`menu`：`{id,slot,tick,side,flow}`，`slot` 为采集时段，同一时段只能接一侧）。探针共两次采集，接口 `POST /api/attribution` 同时给出两种交接安排：

- **班前排定两次（固定）**：枚举两个不同时段菜单点的全部联合读数分支，按 `(最坏分支残余组合数, -当班唯一确认的原组合数, 标识序)` 选优，并给全部分支的收缩结果与备选排序；
- **看完首条再定末段（自适应）**：先选首探点，对每种首条读数在预留末时段（`campaign.final_slot`）的两侧候选项中按同一规则选末探点，输出决策树、每种末读的残余组合和必须留下班的分支。

同一份输入也可在命令行复算（默认文本报告；`--json` 输出完整报告，指纹与 HTTP 一致）：

```bash
python3 -m cablequorum.attribution demo
python3 -m cablequorum.attribution demo --task examples/attribution-task.json --json
python3 -m cablequorum.demo_task --write examples/attribution-task.json   # 确定性重建演示包
python3 -m cablequorum.verify attribution                                 # 真实 HTTP 有界验收
```

换组演示录制在 t=20s 把获选组从 `100:200`（w01–w03/e01–e03）切到 `110:210`（w11–w13/e11–e13）：换组前四条可信记录上三模式全部撞同一出口（无区分机会）；换组后首探 `q-first-w` 的两种读数使自适应策略把末时段 `s-final` 分别接到西端 `q-final-w`（首读 `w11`，模式格 `{l2,l3}`）或东端 `q-final-e`（首读 `w12`，唯一指向 `l4`）。前者当班只能锁定西端、东端 3 种组合留下班；后者末读 `e11` 可唯一确认 `(west=l4,east=l2)`。固定安排则选择 `q-final-w`（t=40 西端完美三分）+ `q-post-e`（t=44 东端完美三分），任意读数下最坏残余均为 1、9 个原组合全部可在当班确认。

构建与逐工作流检查见 `.project-runtime.json`，可用 `python3 -m cablequorum.verify` 执行全组有界检查。正式自动化测试套件延后。
