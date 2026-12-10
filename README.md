# NetHelper

大模型驱动的 SDN 网络故障辅助排查系统。

当前版本是一个可演示的 MVP，已经打通：

```text
Web 页面
  → FastAPI 后端
  → Mininet 控制服务
  → OVS 端口故障注入
  → pingall 连通性检测
  → DeepSeek 故障分析
  → 页面展示与历史记录
```

> 系统只给出分析和建议，不自动执行 AI 生成的命令。

## 文档

- [文档索引](docs/README.md)
- [使用说明](docs/usage.md)
- [启动说明](docs/quickstart.md)
- [完整性验收手册](docs/manual.md)
- [验收标准](docs/ACCEPTANCE.md)

---

## 1. 当前功能

- 启动 Mininet 拓扑，支持在拓扑管理页增删改交换机、主机和链路；
- Web 页面手动断开/恢复交换机链路；
- Web 页面手动模拟主机不可达/恢复；
- 通过 `ovs-ofctl mod-port` 真实修改 OVS 端口状态；
- 自定义 Ryu App 替代 `simple_switch_13`，完成 L2 学习交换；
- 采集拓扑、链路状态、主机状态和主机连通性；
- Web 页面注入流表下发失败，由 OVS 返回 `OFPErrorMsg`；
- 自定义 Ryu App 把交换机连接、端口状态和 `OFPErrorMsg` 写成结构化事件；
- 将故障事件、拓扑、ping 结果、Ryu 日志和结构化事件送给 DeepSeek；
- 页面展示根因、置信度、证据、建议命令和验证方式；
- 独立“原始日志”页面，可切换 Ryu 原始日志与结构化事件，支持筛选和自动刷新；
- DeepSeek 调用失败时自动回退基于实际观测的规则分析，并明确标记为非大模型；
- 分析时保存证据快照（Ryu 日志绝对行号、结构化事件、拓扑与连通性），历史详情可回看；
- 建议命令显示风险等级；控制服务不可用时仍可降级分析；
- SQLite 保存故障事件和全部分析版本，支持分页、反馈和 JSON 导出；
- 分析默认复用事件当时的原始快照，“检查当前网络”重新采集并创建新记录；
- 模型输入移除注入标签，流表错误按时间、dpid 和 xid 关联；
- 主机和链路状态读取实际接口与 OVS 端口，注入状态单独记录。

---

## 2. 系统结构

```text
浏览器
  │
  ▼
FastAPI 后端  :8001
  │
  ├── SQLite: data/nethelper.db
  │
  └── Mininet 控制服务  :9000
          │
          ▼
      Mininet / OVS
          │
          ▼
      Ryu 控制器  :6653
          │
          ├── 自定义 Ryu App :8090（事件采集 + 流表错误注入）
          │
          └── Ryu GUI :8080
```

| 组件 | 端口 | 说明 |
|---|---|---|
| Ryu OpenFlow | 6653 | OpenFlow 控制器 |
| Ryu GUI | 8080 | 控制器拓扑视图，拓扑管理页内嵌 |
| Ryu App API | 8090 | 自定义 Ryu App 的事件接口与流表错误注入 |
| Mininet 控制服务 | 9000 | 启动拓扑，提供故障注入和 pingall |
| FastAPI 后端 | 8001 | 业务接口、DeepSeek 调用、历史记录 |
| Web 页面 | 8001 | 由 FastAPI 直接提供 |

---

## 3. 目录结构

```text
nethelper/
├── backend/
│   ├── main.py                  # FastAPI 后端：接口、模型调用与历史保存
│   ├── diagnostics.py           # 证据筛选、规则降级与诊断约束
│   └── auth.py                  # 登录会话与权限校验
├── controller/
│   └── nethelper_app.py         # 自定义 Ryu App：学习交换 + 结构化事件 + 8090 接口
├── frontend/                    # 无构建静态页面
│   ├── index.html               # 故障分析
│   ├── topology.html            # 拓扑管理
│   ├── history.html             # 历史故障
│   ├── logs.html                # 原始日志
│   ├── account.html             # 个人中心
│   ├── admin.html               # 用户与反馈管理
│   ├── login.html               # 登录 / 注册
│   ├── about.html               # 关于
│   ├── app-v2.css               # 统一样式
│   ├── shell.js                 # 侧栏与页面外壳
│   └── auth.js                  # 登录状态与接口封装
├── mininet/
│   ├── topo.py                  # 默认拓扑定义
│   ├── control_service.py       # Mininet HTTP 控制服务、实际状态采集
│   └── topology_validation.py   # 无环拓扑与地址校验
├── tools/
│   ├── eval_scenarios.py        # 固定故障场景评测
│   └── scenarios.json           # 评测场景
├── tests/                       # 单测、工作流测试与浏览器冒烟
├── docs/                        # 使用、启动、验收与交付文档
├── data/                        # 运行时生成，不提交
├── logs/                        # 运行时生成，不提交
├── .env.example
├── .gitignore
├── requirements.txt
├── requirements-dev.txt
├── start.sh
├── stop.sh
└── README.md
```

---

## 4. 环境要求

- Ubuntu 22.04（虚拟机）
- Python 3.10+
- Ryu
- Mininet
- Open vSwitch
- DeepSeek API Key（没有 Key 时自动使用 Mock）

检查环境：

```bash
python3 --version
ryu-manager --version
mn --version
ovs-vsctl --version
systemctl is-active openvswitch-switch
```

如果 OVS 没有启动：

```bash
sudo systemctl start openvswitch-switch
sudo systemctl enable openvswitch-switch
```

---

## 5. 首次配置

### 5.1 安装后端依赖

```bash
python3 -m pip install --user -r requirements.txt
```

### 5.2 创建 `.env`

在 `~/nethelper` 根目录创建 `.env`：

```text
LLM_API_KEY=你的DeepSeek密钥
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
LLM_TIMEOUT=45
```

注意：

- `LLM_BASE_URL` 只写到 `/v1`；
- 不要把 `.env` 提交到 Git；
- 不要把密钥发到群里或截图里；
- 没有 Key 也可以启动，分析会回退到 Mock。

### 5.3 确认 `.gitignore`

```text
.env
logs/*.log
data/*.db
__pycache__/
*.pyc
.venv/
```

---

## 6. 启动系统

所有命令都在 Ubuntu 虚拟机中执行，不要在 Windows PowerShell 中运行。

### 终端 1：启动 Ryu

```bash
cd ~/nethelper
sudo mn -c
mkdir -p logs
PYTHONPATH=. ryu-manager --verbose --observe-links \
  controller.nethelper_app \
  ryu.app.gui_topology.gui_topology 2>&1 | tee logs/ryu_smoke.log
```

说明：

- `PYTHONPATH=.` 是为了让 Ryu 能找到 `controller/nethelper_app.py`；
- 自定义 App 负责 L2 学习交换，不再加载 `ryu.app.simple_switch_13`；
- 启动成功时会看到 `NetHelper event API on http://127.0.0.1:8090`。

这个终端会一直占用，不要关闭。

### 终端 2：启动 Mininet 控制服务

```bash
cd ~/nethelper
sudo python3 mininet/control_service.py
```

看到以下输出说明正常：

```text
[control] Mininet started
[control] HTTP API: http://127.0.0.1:9000
```

这个终端不要关闭。

### 终端 3：启动后端

```bash
cd ~/nethelper
python3 backend/main.py
```

看到以下输出说明正常：

```text
Uvicorn running on http://0.0.0.0:8001
Application startup complete.
```

这个终端不要关闭。

### 打开页面

在虚拟机内访问：

```text
http://127.0.0.1:8001/
```

在 Windows 主机浏览器访问：

```text
http://虚拟机IP:8001/
```

例如：

```text
http://<虚拟机IP>:8001/
```

不要用 `file://` 直接打开 `frontend/index.html`。

---

## 7. 页面使用流程

### 7.1 链路故障

1. “故障对象”选择“链路”，选择一条交换机链路，例如 `s1 - s2`；
2. 确认“所选对象当前状态”为接口正常，点击“断开此链路”；
3. 等待连通性下降；
4. 点击“分析当前故障”；
5. 查看根因、证据、建议命令；
6. 对象显示已断开后，操作按钮自动切换为“恢复此链路”，点击恢复；
7. 查看新的当前连通性；需要 AI 复核时点击“检查当前网络”，确认恢复。

链路和主机都只展示一个状态操作按钮：正常时提供故障注入，断开时提供恢复。状态未知时只提供重新检测，避免盲目断开。按钮以实际观测状态切换，不以最近一次点击或历史记录判断。

左侧“当前网络连通性”只显示最近一次当前检测，不会被历史分析覆盖；历史丢包率位于对应分析的“证据快照”内。点击“刷新网络状态与丢包率”只重新检测，不调用模型或创建历史。点击“检查当前网络”会创建新记录并分析。恢复时会设置两端 Linux 接口与 OVS 端口并验证实际状态；端口变化会清理本控制器在相关端口上学习的流表，保留 table-miss 和其他应用流表。探测失败时在总时间预算内重试一次，并保留首次结果。

OVS 端口状态按独立区块解析，`LOCAL` 本地端口关闭不会覆盖业务端口状态。恢复确认只采集目标链路的端口；若命令失败，页面会保留控制服务的具体错误、失败接口和退出码。升级后需重启 Mininet 控制服务和后端，再刷新页面，详细验收见 [虚拟机验收](docs/ACCEPTANCE.md)。

首页先加载对象和历史，连通性在后台检测，不再等待全网 ping 后才解锁页面。探测通过 `nsenter` 启动独立进程，最多并行 8 条通路，使用 6 秒探测预算；超出预算的通路保留为未检测。拓扑轮询使用短暂缓存，网络检测占锁时立即返回忙碌标记，不排队重复采集。读取与操作都有页面超时提示；操作超时后需重新检测，不能据此判断网络没有改变。

后端网络操作最多等待锁 2 秒；已有操作或检测尚未完成时返回 HTTP 409，明确提示稍后再试，不创建新的故障记录。接口修改和主机状态读取也使用带超时的独立进程，避免 Mininet 持久 shell 无响应导致一直占锁。

### 7.2 主机不可达

1. “故障对象”选择“主机”；
2. 选择一台主机，例如 `h1`；
3. 点击“主机不可达”；
4. 点击“分析当前故障”，故障类型应判断为 `host_unreachable`；
5. 点击“恢复主机”，再分析一次确认恢复。

### 7.3 流表下发失败

1. “故障对象”选择“流表”；
2. 选择目标交换机，例如 `s1`；
3. 点击“注入流表错误”；
4. 后端会调用 Ryu App 的 `POST /flow/error`，向该交换机下发一个 match 不满足前置条件的 FlowMod（`ip_proto=6` 但缺少 `eth_type`）；
5. OVS 拒绝该 FlowMod，返回 `OFPErrorMsg`，通常是 `OFPET_BAD_MATCH / OFPBMC_BAD_PREREQ`；
6. 点击“分析当前故障”，故障类型应判断为 `flow_error`；
7. 在“原始日志”页切换到“结构化事件”可以查看 `ofp_error` 记录。

> 流表错误不会影响现有连通性，`pingall` 结果仍然是全部可达，这是预期现象。

### 7.4 原始日志

1. 点击顶部导航“原始日志”；
2. “控制器日志”下拉框选择 `Ryu 原始日志` 或 `结构化事件`；
3. 选择显示行数和关键字；
4. 勾选“自动刷新”可持续查看控制器输出；
5. 日志页只读，不会执行任何命令。

页面右上角的分析来源：

- `DeepSeek`：大模型调用成功；
- `规则降级（非大模型）`：大模型调用失败，系统根据实际状态和错误事件降级判断；API 的 `source` 保留 `mock` 以兼容旧版本。

> 连通性条数按当前拓扑的主机数量计算，不同拓扑下总数会变化，以页面显示为准。

### 7.5 历史与证据快照

1. 页面底部“历史故障”点击任意一行，会加载该事件最近一次分析；可分页查询、切换分析版本；
2. 分析结论下方展开“证据快照”，可以看到分析时使用的 Ryu 日志（行号 | 内容）、结构化事件（行号 | JSON），以及当时的主机状态、故障链路和连通性；
3. 日志行号是文件内的绝对行号，可以直接用 `sed -n '1234p' logs/ryu_smoke.log` 复核；
4. 没有快照的旧分析不会显示该区块。
5. 再次点击“分析当前故障”使用事件原始快照，不会混入今天的网络状态。旧事件没有任何快照时返回明确提示；请点“检查当前网络”生成新记录。
6. 可以填写实际原因并评价“有帮助 / 判断有误 / 不够明确”，反馈保存在对应分析版本。
7. “导出事件记录”下载事件、原始证据、全部分析版本与反馈。

---

## 8. API 说明

### 8.1 后端接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/health/details` | 检查 Mininet、Ryu 连接、日志文件和模型配置；不调用模型 |
| GET | `/api/topology` | 查询当前拓扑与链路/主机状态 |
| GET | `/api/pingall` | 执行主机连通性检查 |
| GET | `/api/state` | 当前拓扑、连通性、最近事件与最近分析；`?include_network=false` 只加载历史，不等待网络检测 |
| GET | `/api/topology/spec` | 查询拓扑定义（拓扑管理页使用） |
| POST | `/api/topology/rebuild` | 按给定定义重建拓扑 |
| POST | `/api/hosts` | 添加主机 |
| POST | `/api/hosts/remove` | 删除主机 |
| POST | `/api/hosts/update` | 修改主机 IP |
| POST | `/api/switches` | 添加交换机 |
| POST | `/api/switches/remove` | 删除交换机 |
| POST | `/api/links` | 添加链路 |
| POST | `/api/links/remove` | 删除链路 |
| POST | `/api/faults/trigger` | 触发链路/主机/流表故障或恢复 |
| POST | `/api/analyze` | 对指定故障事件发起分析，返回分析结果和证据快照 |
| GET | `/api/history` | 查询历史记录（每个事件只返回最新分析） |
| GET | `/api/history/{event_id}` | 查询单个历史事件及其最近一次分析（含证据快照） |
| GET | `/api/history/{event_id}/export` | 导出原始快照和全部分析版本 |
| GET | `/api/analyses/{analysis_id}` | 查询指定分析版本 |
| POST | `/api/analyses/{analysis_id}/feedback` | 保存人工评价与说明 |
| GET | `/api/logs` | 查询 Ryu 原始日志或结构化事件尾部 |

另提供 `/`、`/topology`、`/logs`、`/ryu`、`/app.css` 静态页面路由。

`/api/history` 支持 `limit`（1–200）和 `offset`，返回 `total`。`/api/analyze` 默认 `mode="original"`；显式 `mode="live"` 可采集当前证据并保存为当前事件的一个新分析版本，页面推荐使用“检查当前网络”生成独立事件。`/api/faults/trigger` 的 `type="observe"` 只读采集，不修改网络。

触发链路断开：

```bash
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"type":"link_down","src":"s1","dst":"s2"}' \
  http://127.0.0.1:8001/api/faults/trigger | python3 -m json.tool
```

返回中的 `event_id` 用于后续分析。

发起分析：

```bash
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"event_id":1}' \
  http://127.0.0.1:8001/api/analyze | python3 -m json.tool
```

恢复链路：

```bash
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"type":"link_up","src":"s1","dst":"s2"}' \
  http://127.0.0.1:8001/api/faults/trigger | python3 -m json.tool
```

主机不可达：

```bash
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"type":"host_down","src":"h1"}' \
  http://127.0.0.1:8001/api/faults/trigger | python3 -m json.tool
```

恢复主机：

```bash
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"type":"host_up","src":"h1"}' \
  http://127.0.0.1:8001/api/faults/trigger | python3 -m json.tool
```

注入流表错误（`src` 是交换机名，后端会自动查 dpid）：

```bash
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"type":"flow_error","src":"s1"}' \
  http://127.0.0.1:8001/api/faults/trigger | python3 -m json.tool
```

查看 Ryu 原始日志：

```bash
curl -s "http://127.0.0.1:8001/api/logs?source=ryu&lines=200" | python3 -m json.tool
```

查看结构化事件：

```bash
curl -s "http://127.0.0.1:8001/api/logs?source=events&lines=50" | python3 -m json.tool
```

查看历史：

```bash
curl -s http://127.0.0.1:8001/api/history | python3 -m json.tool
```

### 8.2 Mininet 控制服务接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 控制服务健康检查 |
| GET | `/topology` | 查询拓扑、链路状态和主机状态 |
| GET | `/pingall` | 执行主机连通性检查 |
| GET | `/snapshot` | 在同一个网络锁内采集连通性与实际端口状态 |
| POST | `/link/down` | 断开交换机链路 |
| POST | `/link/up` | 恢复交换机链路 |
| POST | `/host/down` | 模拟主机不可达 |
| POST | `/host/up` | 恢复主机 |
| GET | `/debug/h1` | 查看 h1 的网卡、路由和 ping 输出 |

直接测试控制服务：

```bash
curl -s http://127.0.0.1:9000/pingall | python3 -m json.tool
```

### 8.3 自定义 Ryu App 接口（8090）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 查看 Ryu App 是否正常、当前在线的 dpid |
| POST | `/flow/error` | 向指定 dpid 下发会被 OVS 拒绝的 FlowMod |

直接测试：

```bash
curl -s http://127.0.0.1:8090/health | python3 -m json.tool

curl -s -X POST -H "Content-Type: application/json" \
  -d '{"dpid":1}' \
  http://127.0.0.1:8090/flow/error | python3 -m json.tool
```

正常返回包含 `xid` 和 `match: "ip_proto=6"`。随后应能在 `logs/ryu_events.jsonl` 中看到 `ofp_error` 事件。

---

## 9. 拓扑说明

下面以默认拓扑为例。实际启动时会读取 `data/topology.json`，如果你在拓扑管理页改过拓扑，以页面显示为准；点“恢复默认拓扑”可以回到下面的 3 交换机 + 3 主机。

```text
h1 ── s1 ── s2 ── s3 ── h3
              │
             h2
```

| 主机 | 接入交换机 | 地址 |
|---|---|---|
| h1 | s1 | 10.0.0.1/8 |
| h2 | s2 | 10.0.0.2/8 |
| h3 | s3 | 10.0.0.3/8 |

断开 `s1-s2` 后：

- h1 被隔离；
- h2 和 h3 仍然可以通信；
- 6 条通路中应有 2 条成功，`received = 2`。

主机不可达 `h1` 后：

- 所有与 h1 相关的通路失败；
- h2 和 h3 之间仍然可以通信；
- 主机状态会在拓扑接口的 `hosts[].status` 中显示为 `down`。

向 `s1` 注入流表错误后：

- OVS 拒绝该 FlowMod，Ryu 收到 `OFPErrorMsg`；
- 结构化事件中出现 `flow_error_inject` 和 `ofp_error`；
- 现有连通性不受影响，`pingall` 仍应全部可达。

---

## 10. 常见问题

### 10.1 `ModuleNotFoundError: No module named 'fastapi'`

```bash
python3 -m pip install --user -r requirements.txt
```

### 10.2 `Address already in use`

查看端口：

```bash
sudo ss -lntp | grep -E '6653|8001|8080|8090|9000'
```

找到旧进程后结束它：

```bash
sudo kill PID
```

### 10.3 `Error creating interface pair ... File exists`

上一次 Mininet 没有清理干净：

```bash
sudo mn -c
```

确认没有同时运行 `topo.py` 和 `control_service.py`。

### 10.4 `LLM_API_KEY is not configured`

确认 `.env` 在项目根目录（与 `backend/`、`mininet/` 同级）：

```text
~/nethelper/.env
```

并且第一行是：

```text
LLM_API_KEY=sk-...
```

修改 `.env` 后必须重启后端。

### 10.5 页面显示 `source: "mock"`

说明 DeepSeek 调用失败，但系统已回退 Mock。

查看返回中的 `llm_error`：

- `HTTP 401`：Key 错误；
- `HTTP 402`：余额不足；
- `HTTP 429`：请求过快或额度限制；
- `HTTP 404`：地址或模型名错误；
- `timeout`：网络慢或模型响应慢。

### 10.6 断开后 `pingall` 还是 6/6

检查两个地方：

1. `control_service.py` 的 `set_link_status` 是否调用了 `ovs-ofctl mod-port`；
2. ping 是否以实际进程退出码判断成功，而不是仅匹配 `0% packet loss`：

```python
ok = result.returncode == 0
```

`100% packet loss` 里面包含 `0% packet loss`，直接用 `in` 判断会误判。

### 10.7 原始日志页面为空

确认 Ryu 启动命令是否用了 `tee`：

```bash
PYTHONPATH=. ryu-manager --verbose --observe-links \
  controller.nethelper_app \
  ryu.app.gui_topology.gui_topology 2>&1 | tee logs/ryu_smoke.log
```

再检查：

```bash
ls -l ~/nethelper/logs/ryu_smoke.log
curl -s "http://127.0.0.1:8001/api/logs?source=ryu&lines=50"
```

### 10.8 主机不可达后 `pingall` 还是全通

检查主机接入端口和主机网卡是否都 down：

```bash
sudo ovs-vsctl show
sudo ovs-ofctl dump-ports s1
```

如果页面显示主机状态仍是 `up`，确认控制服务调用的是 `/host/down`，而不是只改了前端选择。

### 10.9 `py_compile` 报 `Permission denied: __pycache__`

这是写缓存文件的权限问题，不是语法错误。可以用：

```bash
python3 - <<'PY'
from pathlib import Path

path = Path("mininet/control_service.py")
compile(path.read_text(encoding="utf-8"), str(path), "exec")
print("syntax ok")
PY
```

### 10.10 流表错误注入失败

先确认 Ryu App 的 8090 接口：

```bash
curl -s http://127.0.0.1:8090/health
```

- 连接失败：Ryu 没有加载 `controller.nethelper_app`，或启动时缺少 `PYTHONPATH=.`；
- 返回 `datapaths` 为空：Mininet 还没有连上控制器，先等几秒再试；
- 返回 `datapath not connected`：`dpid` 与当前拓扑不匹配，检查拓扑接口里的 `switches[].dpid`；
- 注入成功但事件页没有 `ofp_error`：`logs/ryu_events.jsonl` 是否有写权限，以及日志页来源是否切到“结构化事件”。

也可以直接查看事件文件：

```bash
tail -n 20 ~/nethelper/logs/ryu_events.jsonl
```

---

## 11. 当前限制

- 故障类型覆盖链路断开/恢复、主机不可达/恢复和流表下发失败；
- 流表错误注入固定使用不满足前置条件的 match（`ip_proto=6` 缺少 `eth_type`），只产生 `OFPET_BAD_MATCH / OFPBMC_BAD_PREREQ`，没有覆盖其他错误码；
- 结构化事件只记录交换机连接/断开、端口状态、`OFPErrorMsg` 和注入记录，没有记录全部 PacketIn；
- 事件日志超过 5 MB 会自动轮转为 `ryu_events.jsonl.1`，只保留一份备份；
- 原始日志按文件尾部读取，单次最多 1000 行、512 KB，超出部分会被截断；
- 历史保存事件原始快照、全部分析版本、模型来源、耗时、失败原因、待补充信息、定位设备和人工反馈；
- 原始日志保存事件开始后尾部最多 80 行；结构化日志从尾部最多 1000 行中按时间过滤后保存最多 80 条；流表错误额外按 dpid/xid 关联。超出读取窗口或日志轮转可能造成证据缺失；
- 控制服务不可用时仍可分析，但只能基于故障事件和控制器日志，缺少实时拓扑和 ping 证据；
- 已提供 13 个固定场景及自定义拓扑自动场景，真实准确率需在 VM 上实际运行后统计；
- 自建 SVG 拓扑图展示主机、交换机、链路与观测状态；内嵌 Ryu GUI 只展示其自身发现的交换机和链路；
- 当前学习交换控制器只支持无环拓扑、每个主机单接入、最多 12 台交换机与 12 台主机；不支持环路防护；
- 拓扑重建后，之前未结束的故障标记为“拓扑重建前记录”，不会伪称已通过恢复验证；原始证据仍保留；
- 连通性探测最多并行 8 条通路，探测预算为 6 秒，单次子进程受剩余预算约束；状态采集耗时另计。预算不足或执行错误时返回 `complete=false` 和未检测条数，不把未检测当作成功；`duration_ms` 是探测阶段耗时；
- 证据不足、采集缺失或存在相互矛盾的观测时，系统不能确认“正常”；置信度只表示分析估计，并非经过校准的概率。

---

## 12. 下一步计划

1. 在 Ubuntu VM 上完成真实 Ryu / OVS / DeepSeek 验收，保存实际评测报告与演示录像；
2. 根据失败样例扩充诊断场景，覆盖更多 OpenFlow 错误码与控制器断连；
3. 进一步完善日志轮转归档、证据索引与模型输出的证据引用校验；
4. 根据人工反馈评估建议命令的可用性，整理答辩所需的失败样例与效果对比。

---

## 13. 打包给队友

不要打包 `.env`、日志、数据库和 `__pycache__`。

```bash
cd ~
zip -r nethelper-code.zip nethelper \
  -x "nethelper/.env" \
     "nethelper/logs/*" \
     "nethelper/data/*.db" \
     "*/__pycache__/*" \
     "*.pyc" \
     "*/.venv/*"
```

队友解压后：

```bash
cd nethelper
cp .env.example .env
# 在 .env 中填入自己的 DeepSeek Key
python3 -m pip install --user -r requirements.txt
```

然后按第 6 节启动。

---

## 14. 安全说明

- 不要把 `.env` 提交到 Git；
- 不要把 API Key 发到群里；
- 不要截图包含完整 Key；
- AI 生成的命令只展示，不自动执行；
- 故障注入只用于本地实验环境。

---

## 15. 故障场景评测

三个服务都启动后，在项目根目录运行：

```bash
python3 tools/eval_scenarios.py
```

脚本按 `tools/scenarios.json` 依次执行 13 个场景，包含正常基线、链路故障、主机故障、流表错误、恢复后正常、旧错误干扰检查和复合故障：

- `setup`：直接调用 Mininet 控制服务，不写入业务历史；
- `trigger`：通过后端 `/api/faults/trigger` 触发故障，并记录 `event_id`；
- `analyze`：基于事件原始快照调用 `/api/analyze`，比对类型与定位设备；模型看不到人工注入类型和内部操作元信息；
- `cleanup`：直接调用控制服务恢复网络，避免影响后续场景。

评测前要求实际端口状态、控制器连接和连通性基线正常。终端打印 PASS/FAIL/FALLBACK，报告写入 `logs/eval_report.json`。报告分别统计真实模型覆盖率、类型准确率、设备定位准确率与平均模型耗时；没有真实模型结果时准确率为 `null`。规则降级不计为模型通过；分类失败、回退或清理失败都会返回非零退出码。清理失败会停止后续场景，避免污染结果。
只校验场景文件、不访问网络：

```bash
python3 tools/eval_scenarios.py --dry-run
```

可选参数：`--backend`、`--control`、`--scenarios`、`--out`、`--settle`、`--auto`。

如果当前拓扑不是默认的 3 交换机 3 主机，`scenarios.json` 里的节点名会和运行拓扑对不上，脚本会在开始前直接列出不匹配的节点并退出。此时用自动模式，按当前拓扑生成场景：

```bash
python3 tools/eval_scenarios.py --auto
```

自动模式从 `/api/topology` 读取节点和链路，按受支持的无环拓扑生成最多 13 个场景。`--settle` 用于在准备操作完成后、正式触发前等待；触发接口已立即保存证据快照，分析不会随等待改变该快照。

没有配置 DeepSeek Key 时分析会规则回退，API 的 `source` 显示 `mock`，报告明确标为 FALLBACK。

安装测试依赖并运行离线回归（不依赖真实 Mininet、Ryu 或模型）：

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m unittest discover -s tests
```

浏览器流程检查：Windows 使用已安装的 Microsoft Edge；Linux 首次运行先执行 `python3 -m playwright install chromium`，然后运行 `python3 tests/browser_smoke.py`。浏览器检查使用真实业务接口与临时数据库，替换外部网络服务，不验证真实 OpenFlow 交互。

启动三个服务后，可运行只读检查：

```bash
python3 tools/check_environment.py
```

Windows 主机检查 VM：`python tools/check_environment.py --services-only --backend http://虚拟机IP:8001`。

完整演示与异常验收步骤见 [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)。

故障操作响应超时会保存为“操作结果待核查”；故障执行成功但后续证据采集失败，也会保留事件和采集告警。不要把后续检测失败当成网络一定没有改变。恢复操作只有观察到目标接口恢复后，才关联并标记之前的故障为已恢复。
