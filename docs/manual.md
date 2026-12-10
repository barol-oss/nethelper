# NetHelper 项目完整性验收操作手册

版本日期：2026-11-04。适用于当前 FastAPI + Ryu + Mininet + Open vSwitch + DeepSeek 实现。

这是一份执行手册和记录模板，不代表下列真实环境测试已经通过。本次只新增文档，没有修改业务代码。此前本地 86 项自动化测试和浏览器流程通过；真实网络、真实模型、长时间稳定性仍按本手册实际验证。

## 1. 验收范围与执行顺序

| 顺序 | 验收内容 | 对应项目要求 | 建议时间 |
|---|---|---|---|
| A | 启动、版本、健康与正常基线 | 数据采集的前提 | 15～30 分钟 |
| B | 链路断开、主机不可达、流表错误及恢复 | 手动模拟故障 | 20～40 分钟 |
| C | AI 结论、原始日志、建议命令 | 大模型分析与 Web 展示 | 与 B 一起执行 |
| D | 历史、快照、版本、反馈、导出、重启持久化 | 历史保存 | 15～25 分钟 |
| E | 复合故障、外部断端口、服务故障、模型降级 | 异常处理 | 20～40 分钟 |
| F | 重复恢复、页面响应、多页面、长时间运行 | 稳定性与性能 | 30～60 分钟以上 |
| G | 13 场景真实模型评测 | 诊断效果 | 取决于模型响应速度 |
| H | 拓扑编辑与非法输入 | 已实现的扩展能力 | 15～25 分钟 |
| I | 结果汇总、证据归档、版本固定 | 可交付性 | 15 分钟 |

按 A → B/C → D → E → F → G → H → I 执行。每个独立故障用例结束后先恢复到正常基线，复合故障用例除外。G 会真实注入故障并调用模型，可能产生 API 费用；运行时不要同时手动操作网络。

## 2. 在哪里执行、哪些操作会修改网络

- 除非明确标注 Windows，本手册中的命令都在 **Ubuntu 虚拟机的 Bash 终端**执行，不在 Windows PowerShell、Mininet CLI 或 Python 交互窗口中执行。
- 准备 4 个终端：终端 1 跑 Ryu，终端 2 跑控制服务，终端 3 跑后端，终端 4 执行验收命令。
- 下面统一以 `~/nethelper` 为项目目录。若实际在桌面，如 `~/Desktop/nethelper-pro`，把所有 `cd ~/nethelper` 换成实际路径。不要在两个不同的项目副本中启动服务。
- 页面故障按钮、`/api/faults/trigger`、拓扑修改接口、评测脚本都会修改实验网络；日志、历史、状态接口不会修改接口配置，但连通性检测会发送 ping。
- AI 建议只展示、复制。验收时不要批量执行模型生成的修改命令。
- 修改拓扑和重启 Mininet 会重建实验网络。先保存原拓扑；不要在正在运行的 Mininet 上执行 `sudo mn -c`。

如果系统已经正常运行，可直接从第 4 节开始，不必再次启动一套服务。

## 3. 启动服务和记录环境

### 3.1 首次依赖检查

在终端 4 进入实际项目目录：

```bash
cd ~/nethelper
pwd
python3 --version
ryu-manager --version
mn --version
ovs-vsctl --version
command -v nsenter
command -v ping
command -v ip
systemctl is-active openvswitch-switch
```

预期：命令都能找到，OVS 服务为 `active`。缺少系统工具时再安装：

```bash
sudo apt-get update
sudo apt-get install -y curl util-linux iputils-ping iproute2
sudo systemctl start openvswitch-switch
```

后端依赖未安装时，在运行后端的 Python 环境执行：

```bash
python3 -m pip install -r requirements.txt
```

若系统提示 externally-managed-environment，使用现有虚拟环境，或创建后端专用环境后安装；不必重装已经可用的 Ryu/Mininet：

```bash
python3 -m venv .venv-backend
source .venv-backend/bin/activate
python -m pip install -r requirements.txt
```

使用此环境时终端 3 也要激活它。控制服务仍使用能导入 Mininet 的系统 Python，以 root 运行。

### 3.2 模型配置

在项目根目录用编辑器检查 `.env`，不要把真实密钥贴到验收报告中：

```bash
nano .env
```

内容格式：

```text
LLM_API_KEY=填写实际密钥
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
LLM_TIMEOUT=45
```

修改后重启后端。`configured=true` 仅说明存在密钥，实际调用成功还必须看分析返回 `source=llm`。

### 3.3 启动三个服务

以下是停机状态下的启动步骤。若旧服务仍在运行，在其原终端按 Ctrl+C 停止；不要重复启动。

终端 1：确认旧控制服务已退出后，才进行 Mininet 清理并启动 Ryu。

```bash
cd ~/nethelper
sudo mn -c
mkdir -p logs
PYTHONPATH=. ryu-manager --verbose --observe-links \
  controller.nethelper_app \
  ryu.app.gui_topology.gui_topology 2>&1 | tee logs/ryu_smoke.log
```

预期：出现自定义 API `127.0.0.1:8090` 的启动信息。不要额外加载 `simple_switch_13`。

终端 2：

```bash
cd ~/nethelper
sudo python3 -u mininet/control_service.py 2>&1 | tee logs/control_acceptance.log
```

预期：`Mininet started` 和 `HTTP API: http://127.0.0.1:9000`。

终端 3：如使用后端专用虚拟环境，先激活，再运行。

```bash
cd ~/nethelper
python3 -u backend/main.py 2>&1 | tee logs/backend_acceptance.log
```

预期：后端监听 `0.0.0.0:8001`。三个终端都保持打开。

### 3.4 端口和只读自检

终端 4：

```bash
cd ~/nethelper
sudo ss -lntp | grep -E '6653|8001|8080|8090|9000'
python3 tools/check_environment.py
```

预期：6653 为 OpenFlow，8001 为后端，8080 为 Ryu GUI，8090 为自定义 Ryu API，9000 为控制服务。自检中 mininet、ryu、logs 正常，Ryu datapaths 包含 1、2、3。

浏览器打开 `http://127.0.0.1:8001/`。Windows 浏览器访问时用 `http://虚拟机IP:8001/`，虚拟机 IP 可用 `hostname -I` 查看。9000 和 8090 默认只监听虚拟机回环地址，直接控制命令仍在虚拟机执行。

## 4. 建立本次验收证据目录和命令助手

以下整段在终端 4 执行一次。之后的命令复用 `OUT`、`nh_get`、`nh_post`、`nh_value`；换终端后需要重新设置。证据保存到 `logs/acceptance-日期时间/`，不覆盖上次验收。

```bash
cd ~/nethelper
export NH_BASE=http://127.0.0.1:8001
export OUT="$PWD/logs/acceptance-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
printf '%s\n' "$OUT"

nh_request() {
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import json, os, sys, time
from pathlib import Path
import requests
method, path, payload, filename = sys.argv[1:]
out = Path(os.environ['OUT']) / filename
out.parent.mkdir(parents=True, exist_ok=True)
started = time.monotonic()
try:
    response = requests.request(method, os.environ['NH_BASE'] + path,
        json=json.loads(payload) if method == 'POST' else None, timeout=(5, 190))
    elapsed = round(time.monotonic() - started, 3)
    try:
        data = response.json()
    except ValueError:
        data = {'raw_response': response.text}
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    out.with_suffix(out.suffix + '.meta.json').write_text(json.dumps({
        'method': method, 'path': path, 'http_status': response.status_code,
        'elapsed_seconds': elapsed}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{method} {path}: HTTP {response.status_code}, {elapsed}s -> {out}')
    print(json.dumps(data, ensure_ascii=False, indent=2))
    response.raise_for_status()
    if data.get('ok') is False or (isinstance(data.get('control'), dict) and data['control'].get('ok') is False):
        raise SystemExit('未通过：响应包含 ok=false，请检查已保存的错误信息。')
    if data.get('status') in ('uncertain', 'unconfirmed'):
        raise SystemExit('未通过：操作结果未确认，请核查实际状态，不要连续重复提交。')
except requests.RequestException as exc:
    out.with_suffix(out.suffix + '.error.txt').write_text(str(exc), encoding='utf-8')
    raise SystemExit(f'请求失败：{exc}；先检查服务/实际状态，再继续。')
PY
}
nh_get() { nh_request GET "$1" '{}' "$2"; }
nh_post() { nh_request POST "$1" "$2" "$3"; }
nh_value() {
  python3 - "$OUT/$1" "$2" <<'PY'
import json, sys
from pathlib import Path
value = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
for key in sys.argv[2].split('.'):
    value = value[key]
print(value)
PY
}

python3 --version > "$OUT/python-version.txt" 2>&1
ovs-ofctl --version > "$OUT/ovs-version.txt" 2>&1
mn --version > "$OUT/mininet-version.txt" 2>&1
ryu-manager --version > "$OUT/ryu-version.txt" 2>&1
python3 -m pip freeze > "$OUT/python-packages.txt"
git rev-parse HEAD > "$OUT/git-head.txt" 2>&1
git status --short > "$OUT/git-status.txt" 2>&1
```

助手会同时保存完整 JSON 和 `.meta.json` 耗时记录。命令出错后先停止当前用例；不要因为后面还有命令就全部粘贴执行。助手显示 HTTP 200 也不等于模型诊断正确，仍需核对预期字段。

## 5. A：保存拓扑、恢复默认基线

### A01 保存原拓扑

```bash
nh_get /api/topology/spec original-topology.json
python3 - "$OUT/original-topology.json" "$OUT/original-spec.json" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
Path(sys.argv[2]).write_text(json.dumps(data['spec'], ensure_ascii=False, indent=2), encoding='utf-8')
PY
```

### A02 设置默认拓扑

这一步重建网络，但不删除历史数据库。完成 A01 后再执行：

```bash
nh_post /api/topology/rebuild \
  '{"switches":[{"name":"s1"},{"name":"s2"},{"name":"s3"}],"hosts":[{"name":"h1","ip":"10.0.0.1/8"},{"name":"h2","ip":"10.0.0.2/8"},{"name":"h3","ip":"10.0.0.3/8"}],"links":[{"src":"h1","dst":"s1"},{"src":"h2","dst":"s2"},{"src":"h3","dst":"s3"},{"src":"s1","dst":"s2"},{"src":"s2","dst":"s3"}]}' \
  default-rebuild.json
```

等待控制器重新连接后，逐条执行：

```bash
nh_get /api/health/details health.json
nh_get /api/topology topology-baseline.json
nh_get /api/network/state baseline.json
```

通过条件：

- 三台交换机 `connected=true`；三台主机是 `10.0.0.1/8`、`.2/8`、`.3/8` 对应地址（状态接口可能只返回不带前缀的 IP）。
- 5 条链路都是 `up`，没有未知接口和采集告警。若拓扑返回 `busy=true`，稍后重新读取；忙碌缓存不能作为新观测。
- `ping.complete=true`、`received=6`、`total=6`、`dropped_percent=0`、`errors=0`。
- 如果出现此前的 `192.2.3.1`，说明实际运行的配置/副本未按本步骤更新；先排查地址，不带着异常基线测恢复。

若首次控制器尚未连接，等待几秒重新采集，保留首次失败结果；不要反复重建直到偶然成功再只报告成功。

### A03 创建正常检查与真实 AI 分析

```bash
nh_post /api/faults/trigger '{"type":"observe","src":"","dst":""}' baseline-event.json
BASELINE_EVENT=$(nh_value baseline-event.json event_id)
nh_post /api/analyze "{\"event_id\":$BASELINE_EVENT,\"mode\":\"original\"}" baseline-analysis.json
```

预期：`analysis.fault_type=normal`，`source=llm`，有证据和检查建议。若 `source=mock`，数据/页面链路可继续验收，但真实大模型能力此项未通过，需查看 `llm_error`。

## 6. B/C：三类故障及分析

### B01 链路 s1—s2 断开与恢复

页面操作：选择“链路” → `s1 - s2` → “断开此链路”；完成后只有一个状态按钮，变为“恢复此链路”。点击“分析所选记录”，核对结论和证据。为保存可复核 JSON，建议本轮改用下面的 API 命令完成同一流程，不要先在页面断开后又重复执行断开。

```bash
nh_post /api/faults/trigger '{"type":"link_down","src":"s1","dst":"s2"}' link12-down.json
LINK12_EVENT=$(nh_value link12-down.json event_id)
nh_post /api/analyze "{\"event_id\":$LINK12_EVENT}" link12-analysis.json
sudo ovs-ofctl -O OpenFlow13 dump-ports-desc s1 > "$OUT/link12-down-s1-ports.txt"
sudo ovs-ofctl -O OpenFlow13 dump-ports-desc s2 > "$OUT/link12-down-s2-ports.txt"
```

断开通过条件：目标链路 `down`，默认拓扑只有 h2↔h3 可达，即 `2/6`、约 `66.67%` 丢包；`complete=true`。AI 应诊断 `link_down`，定位 s1、s2，并引用真实端口/连通性证据。

恢复：

```bash
nh_post /api/faults/trigger '{"type":"link_up","src":"s1","dst":"s2"}' link12-up.json
nh_get /api/network/state link12-after.json
nh_get "/api/history/$LINK12_EVENT" link12-history-after.json
```

恢复通过条件：目标链路 `up`、`status=restored`，当前 `6/6`、`0%` 丢包，原断链事件 `status=resolved` 并有恢复关联。页面按钮变回“断开此链路”。再调用恢复一次应成功且保持正常：

```bash
nh_post /api/faults/trigger '{"type":"link_up","src":"s1","dst":"s2"}' link12-repeat-up.json
```

**LOCAL 误判专项检查：**正常时保存三台交换机端口，业务接口应为 `config: 0`、无 `LINK_DOWN`；`LOCAL(s1)` 等本地端口允许关闭，不应让任何业务链路显示 down。

```bash
sudo ovs-ofctl -O OpenFlow13 dump-ports-desc s1 > "$OUT/normal-s1-ports.txt"
sudo ovs-ofctl -O OpenFlow13 dump-ports-desc s2 > "$OUT/normal-s2-ports.txt"
sudo ovs-ofctl -O OpenFlow13 dump-ports-desc s3 > "$OUT/normal-s3-ports.txt"
nh_get /api/topology local-parser-check.json
```

### B02 链路 s2—s3

```bash
nh_post /api/faults/trigger '{"type":"link_down","src":"s2","dst":"s3"}' link23-down.json
LINK23_EVENT=$(nh_value link23-down.json event_id)
nh_post /api/analyze "{\"event_id\":$LINK23_EVENT}" link23-analysis.json
nh_post /api/faults/trigger '{"type":"link_up","src":"s2","dst":"s3"}' link23-up.json
nh_get /api/network/state link23-after.json
```

预期：断开时仅 h1↔h2 可达，`2/6`；诊断 `link_down`、定位 s2/s3；恢复 `6/6`。故障之间没有先后残留。

### B03 主机不可达与恢复

```bash
nh_post /api/faults/trigger '{"type":"host_down","src":"h1"}' host1-down.json
HOST1_EVENT=$(nh_value host1-down.json event_id)
nh_post /api/analyze "{\"event_id\":$HOST1_EVENT}" host1-analysis.json
nh_post /api/faults/trigger '{"type":"host_up","src":"h1"}' host1-up.json
nh_get /api/network/state host1-after.json
```

预期：h1 down，h2↔h3 保持可达，`2/6`；诊断 `host_unreachable`、定位 h1；建议检查 h1 接入接口/地址/路由。恢复后 `6/6`，页面单按钮在“模拟主机不可达”和“恢复此主机”之间切换。

再将上述命令中的 h1 替换成 h2、h3，各测一遍，并把文件名前缀改为 host2、host3。每台测试前后均确认 `6/6`。

### B04 流表下发错误

```bash
nh_post /api/faults/trigger '{"type":"flow_error","src":"s1"}' flow1-trigger.json
FLOW1_EVENT=$(nh_value flow1-trigger.json event_id)
nh_post /api/analyze "{\"event_id\":$FLOW1_EVENT}" flow1-analysis.json
nh_get '/api/logs?source=events&lines=200' flow1-events.json
nh_get /api/network/state flow1-after.json
```

通过条件：

- `control.confirmed=true`，有匹配本次 `dpid/xid` 的 `ofp_error`。
- 目前注入的是缺少 `eth_type` 前置条件的 `ip_proto=6` match，通常为 `OFPET_BAD_MATCH / OFPBMC_BAD_PREREQ`。
- AI 为 `flow_error`，定位 s1，说明错误字段/前置条件；不能凭空说物理链路断开。
- 正常转发表仍可工作，通常保持 `6/6`。**此故障不要求丢包，也没有“恢复流表”按钮：非法规则被拒绝，不需要删除正常流表。**

将 s1 改为 s2、s3 各测一次。之后创建新检查并分析，旧错误不能干扰新事件：

```bash
nh_post /api/faults/trigger '{"type":"observe","src":"","dst":""}' after-flow-event.json
AFTER_FLOW_EVENT=$(nh_value after-flow-event.json event_id)
nh_post /api/analyze "{\"event_id\":$AFTER_FLOW_EVENT}" after-flow-analysis.json
```

预期：新事件 `normal`；旧 flow 事件重新分析仍应能解释旧错误。

### C01 原始日志与 Web 展示

浏览器打开 `/logs`：分别选择“Ryu 原始日志”和“结构化事件”，切换 100/200 行、搜索 `port_status` 或 `ofp_error`、勾选自动刷新。切换回首页和拓扑页，页面应能显示。

保存接口证据：

```bash
nh_get '/api/logs?source=ryu&lines=200' raw-log.json
nh_get '/api/logs?source=events&lines=200' structured-log.json
nh_get '/api/logs?source=events&lines=200&keyword=ofp_error' filtered-log.json
```

预期：日志可读，快照中有行号和事件时间；筛选只影响展示，不修改日志。

### C02 建议命令的人工可用性

对链路、主机、流表三份分析逐项检查：根因、证据、定位对象、建议命令、验证步骤是否一致；命令中的设备和接口是否存在，复制后文本是否完整。

仅执行人工确认过的只读命令，例如：

```bash
sudo ovs-vsctl show
sudo ovs-ofctl -O OpenFlow13 dump-ports-desc s1
sudo ovs-ofctl -O OpenFlow13 dump-flows s1
```

主机命令需先获取当前 PID，不能沿用重启前的 PID：

```bash
nh_get /api/topology host-command-topology.json
H1_PID=$(python3 - "$OUT/host-command-topology.json" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text())
print(next(h['pid'] for h in data['topology']['hosts'] if h['name'] == 'h1'))
PY
)
sudo nsenter -t "$H1_PID" -n ip -br addr
sudo nsenter -t "$H1_PID" -n ip route
```

通过条件：命令与环境相符；页面显示风险级别；点击分析、复制、反馈不会自动执行建议命令。若建议命令不适用，在反馈中明确记录，不能只凭诊断类型正确就认定建议可用。

## 7. D：历史、快照、版本、反馈和持久化

### D01 旧快照不被恢复后的正常状态覆盖

复用 B01 的 `LINK12_EVENT`，此时全网应正常：

```bash
nh_post /api/analyze "{\"event_id\":$LINK12_EVENT,\"mode\":\"original\"}" link12-analysis-again.json
nh_get /api/network/state current-versus-history.json
nh_get "/api/history/$LINK12_EVENT" link12-versions.json
```

预期：旧事件分析仍使用断链时快照（2/6），当前状态保持 6/6。页面打开旧历史、切换分析版本、刷新整页，都不能把旧丢包率写到“当前网络连通性”。重新分析产生一个新版本；历史列表按事件展示，不应把每个分析版本误当成独立故障。

### D02 保存反馈、切换版本和导出

```bash
ANALYSIS_ID=$(nh_value link12-analysis-again.json analysis_id)
nh_post "/api/analyses/$ANALYSIS_ID/feedback" \
  '{"rating":"helpful","comment":"验收：已核对 s1-s2 端口及断链快照，恢复后旧证据保持不变。"}' \
  feedback.json
nh_get "/api/analyses/$ANALYSIS_ID" analysis-with-feedback.json
nh_get "/api/history/$LINK12_EVENT/export" link12-export.json
nh_get '/api/history?limit=2&offset=0' history-page1.json
nh_get '/api/history?limit=2&offset=2' history-page2.json
```

预期：反馈在对应版本持久保存；导出包含 event、initial_snapshot、versions、analyses、exported_at；分页 total 一致、记录不重复。页面也测试“有帮助”“判断有误”“不够明确”和“导出事件记录”。手工截图至少保存正常、断链、恢复、旧快照、流表错误五张。

### D03 后端重启后历史仍在

先记下记录数量：

```bash
nh_get '/api/history?limit=1' history-before-restart.json
```

只在终端 3 按 Ctrl+C，重启后端，不删除 `data/nethelper.db`，不重启 Mininet：

```bash
cd ~/nethelper
python3 -u backend/main.py 2>&1 | tee -a logs/backend_acceptance.log
```

终端 4：

```bash
nh_get '/api/history?limit=1' history-after-restart.json
nh_get "/api/history/$LINK12_EVENT/export" export-after-restart.json
```

预期：数量、原事件、分析版本、反馈均保留。页面刷新也能读取。若丢失，先检查是否从另一个项目副本启动或设置了不同的 `NETHELPER_DB_PATH`。

## 8. E：复合故障和异常处理

### E01 两条链路都断开，只恢复其中一条

```bash
nh_post /api/faults/trigger '{"type":"link_down","src":"s1","dst":"s2"}' mixed-link12-down.json
nh_post /api/faults/trigger '{"type":"link_down","src":"s2","dst":"s3"}' mixed-link23-down.json
nh_post /api/faults/trigger '{"type":"link_up","src":"s1","dst":"s2"}' mixed-only12-up.json
nh_get /api/network/state mixed-only12-state.json
nh_post /api/faults/trigger '{"type":"link_up","src":"s2","dst":"s3"}' mixed-all-up.json
```

预期：都断时 0/6；只恢复 s1-s2 后 2/6、另一条仍 down，并提示全网仍有失败通路；全部恢复后 6/6。不能只恢复一个目标就把全网标成正常。

### E02 主机和链路同时故障

```bash
nh_post /api/faults/trigger '{"type":"host_down","src":"h3"}' mixed-host3-down.json
nh_post /api/faults/trigger '{"type":"link_down","src":"s1","dst":"s2"}' mixed-host-link.json
MIXED_EVENT=$(nh_value mixed-host-link.json event_id)
nh_post /api/analyze "{\"event_id\":$MIXED_EVENT}" mixed-analysis.json
nh_post /api/faults/trigger '{"type":"link_up","src":"s1","dst":"s2"}' mixed-link-recovery.json
nh_post /api/faults/trigger '{"type":"host_up","src":"h3"}' mixed-host-recovery.json
nh_get /api/network/state mixed-final.json
```

预期：分析覆盖 h3 接入异常和 s1-s2 断链，不能确认正常；现有固定评测对此场景期望 `unknown`，定位设备 h3、s1、s2。恢复单项时另一项仍保留，最终 6/6。

### E03 外部故障：不依赖注入标记也能发现

仅在默认拓扑确认接口名后，人工关闭一个 OpenFlow 端口：

```bash
sudo ovs-ofctl -O OpenFlow13 mod-port s1 s1-eth2 down
nh_post /api/faults/trigger '{"type":"observe","src":"","dst":""}' external-fault-event.json
EXTERNAL_EVENT=$(nh_value external-fault-event.json event_id)
nh_post /api/analyze "{\"event_id\":$EXTERNAL_EVENT}" external-fault-analysis.json
sudo ovs-ofctl -O OpenFlow13 mod-port s1 s1-eth2 up
nh_get /api/network/state external-fault-restored.json
```

预期：没有通过故障按钮注入也能观察到 down 和定位断链；不能仅靠 `injected_status` 判断。无论中间分析是否成功，都执行端口恢复并确认 6/6。

### E04 停止控制服务时，不能伪报正常

1. 先确认正常并保存一个故障历史的导出。
2. 在终端 2 按 Ctrl+C 停止控制服务，不运行 `mn -c`。
3. 页面点击“刷新网络状态与丢包率”，再查看旧历史。
4. 可在终端 4 保存：

```bash
nh_get /api/health/details control-stopped-health.json
nh_get /api/network/state control-stopped-state.json
nh_post /api/analyze "{\"event_id\":$LINK12_EVENT}" history-with-control-stopped.json
```

预期：当前状态有服务不可用/采集缺失告警，不显示正常 6/6；旧事件可基于原始快照分析（模型也不可用时可明确降级）。HTTP 200 但 `available=false` 仍属于采集失败，不能当成功。

5. 按第 3 节在终端 2 重启控制服务，等待控制器连接；它会重建网络，再确认基线。

### E05 模型不可用时明确降级（不修改真实密钥）

终端 3 停止后端，临时用无效密钥启动；只影响这个后端进程，不改 `.env`：

```bash
cd ~/nethelper
LLM_API_KEY=nethelper-invalid-acceptance-key python3 -u backend/main.py \
  2>&1 | tee logs/backend_invalid_key.log
```

终端 4 分析已有事件：

```bash
nh_post /api/analyze "{\"event_id\":$LINK12_EVENT}" invalid-key-analysis.json
```

预期：`source=mock`，页面明确“规则降级（非大模型）”，保留 `llm_error`；不能把此结果计入真实模型准确率。一般为 401；网络本身异常时也可能是其他调用错误，应按实际记录。

完成后终端 3 按 Ctrl+C，用第 3 节正常命令重启后端；确认没有残留的无效密钥环境变量，再分析同一事件，恢复 `source=llm`。原降级版本应仍保留。

### E06 Ryu 停止与恢复

在网络正常时，终端 1 按 Ctrl+C 停止 Ryu，再执行：

```bash
nh_get /api/health/details ryu-stopped-health.json
nh_get /api/network/state ryu-stopped-state.json
```

预期：健康异常，交换机控制器连接最终显示 false；已有转发表可能继续转发，所以 **ping 仍通不代表 Ryu 正常**。不要要求停止控制器后立即 100% 丢包。

随后在终端 1 使用第 3 节 Ryu 命令重启，**不要执行其中的 `sudo mn -c`**，并把 `tee logs/ryu_smoke.log` 改为 `tee -a logs/ryu_smoke.log`，保留本轮早先的原始日志。等待三台交换机重新连接，保存 health 和 state，确认恢复正常。

## 9. F：恢复稳定性和页面性能

### F01 两条链路、三台主机各 10 轮

前提：默认拓扑、6/6、不要同时运行模型评测或在页面点击网络操作。下面脚本共 100 次故障/恢复请求，不调用模型；每个目标 10 轮，每次请求保存 JSON 和耗时。失败立即停止，最后尝试恢复所有目标。执行前确保终端 4 的 `OUT` 仍存在。

```bash
python3 - <<'PY'
import json, os, time
from pathlib import Path
import requests

base = os.environ['NH_BASE']
out = Path(os.environ['OUT']) / 'cycles'
out.mkdir(exist_ok=True)
targets = [('link', 's1', 's2'), ('link', 's2', 's3'),
           ('host', 'h1', ''), ('host', 'h2', ''), ('host', 'h3', '')]
timings = []

def action(kind, src, dst, direction, filename, verify=True):
    started = time.monotonic()
    response = requests.post(base + '/api/faults/trigger', json={
        'type': kind + '_' + direction, 'src': src, 'dst': dst}, timeout=(5, 75))
    data = response.json()
    elapsed = round(time.monotonic() - started, 3)
    (out / filename).write_text(json.dumps({'elapsed_seconds': elapsed,
        'http_status': response.status_code, 'response': data}, ensure_ascii=False, indent=2), encoding='utf-8')
    response.raise_for_status()
    if not data.get('control', {}).get('ok') or data.get('status') in ('uncertain', 'unconfirmed'):
        raise RuntimeError(f'{filename}: operation not confirmed')
    if verify:
        ping = data.get('ping', {})
        expected = 2 if direction == 'down' else 6
        if not ping.get('complete') or ping.get('received') != expected or ping.get('total') != 6:
            raise RuntimeError(f'{filename}: expected {expected}/6, got {ping}')
        topo = data.get('topology', {})
        target = (next(h for h in topo['hosts'] if h['name'] == src) if kind == 'host'
                  else next(l for l in topo['links'] if {l['src'], l['dst']} == {src, dst}))
        if target['status'] != direction:
            raise RuntimeError(f'{filename}: unexpected target status {target}')
        timings.append({'kind': kind, 'target': src + '-' + dst,
                        'direction': direction, 'elapsed_seconds': elapsed})
        print(filename, 'PASS', elapsed, 's', flush=True)

try:
    for kind, src, dst in targets:
        for cycle in range(1, 11):
            for direction in ('down', 'up'):
                action(kind, src, dst, direction, f'{kind}-{src}-{dst}-{cycle:02d}-{direction}.json')
finally:
    cleanup_errors = []
    for kind, src, dst in targets:
        try:
            action(kind, src, dst, 'up', f'cleanup-{kind}-{src}-{dst}.json', verify=False)
        except Exception as exc:
            cleanup_errors.append(str(exc))
    (out / 'summary.json').write_text(json.dumps({'successful_operations': len(timings),
        'operations': timings, 'cleanup_errors': cleanup_errors}, ensure_ascii=False, indent=2), encoding='utf-8')
    if cleanup_errors:
        print('清理失败，必须人工核查：', cleanup_errors)
PY
```

通过条件：100 次正式请求全部成功、每次断开 2/6、恢复 6/6，无清理失败。即使清理成功，前面的正式用例失败也不能记作通过。最后再执行：

```bash
nh_get /api/network/state cycles-final-state.json
```

### F02 首页不等待全网检测才显示对象

1. 页面断开 s1-s2，等待本次操作结束。
2. 浏览器 F12 → Network，勾选 Disable cache，刷新首页。
3. 查看 `/api/state?include_network=false`、`/api/topology`、`/api/network/state`。
4. 预期：对象、历史先可用，连通性在后台更新；后台检测时可查看历史、选择对象，不是整页禁用。
5. 恢复链路，打开旧历史，当前丢包率不能变回旧值；切换页面和刷新至少 5 次。

建议本机 VM 的验收目标：对象/历史通常 3 秒内可操作；默认拓扑普通故障请求通常 10 秒内完成。**这些是验收目标，不是代码保证值。**记录实际耗时和异常请求；VM 资源不足时说明配置并复测，不能只写“感觉快”。

### F03 多页面和忙碌提示

打开首页 A 与拓扑页 B。A 刷新网络时观察 B 的 Network：轮询如果碰到网络锁，应快速返回 `busy=true`，保留已显示对象，不能堆积大量 pending 请求。

在终端 4 可逐条计时，不要高频并发压测：

```bash
curl -sS --max-time 15 -o "$OUT/light-state.json" \
  -w 'light state total=%{time_total}s HTTP=%{http_code}\n' \
  "$NH_BASE/api/state?include_network=false"
curl -sS --max-time 15 -o "$OUT/timed-topology.json" \
  -w 'topology total=%{time_total}s HTTP=%{http_code}\n' "$NH_BASE/api/topology"
```

已有网络操作时新请求可能返回 409，表示未接受新的网络操作，不是注入成功。等待当前检测结束再试；不能要求不同页面的网络修改同时执行。

### F04 无响应、超时和旧请求

可用浏览器 F12 的 Network request blocking 临时阻止 `/api/network/state`，刷新页面或点击刷新按钮，观察错误提示和按钮能否恢复；解除阻止后重新检测。请求阻止主要验证网络失败处理，**不等于验证完整的超时路径**；超时和迟到旧响应路径由第 12 节浏览器自动化专门覆盖。

预期：失败有明确提示，页面不永久锁住；操作超时不被当作“网络没有变化”，先重新检测再决定是否重试。

### F05 30 分钟连续运行

默认正常网络下执行，期间人工每 5 分钟切换历史、日志、拓扑页面，观察浏览器 Console 是否报错。脚本每 30 秒左右采集一次，共 60 次，不调用模型；检测耗时会使总时长超过 30 分钟。

```bash
python3 - <<'PY'
import json, os, time
from pathlib import Path
import requests
out = Path(os.environ['OUT']) / 'soak'
out.mkdir(exist_ok=True)
results = []
for index in range(60):
    started = time.monotonic()
    try:
        r = requests.get(os.environ['NH_BASE'] + '/api/network/state', timeout=(5, 45))
        r.raise_for_status()
        data = r.json()
        p = data.get('ping', {})
        healthy = (p.get('complete') and p.get('received') == 6 and p.get('total') == 6
                   and not data.get('warnings') and all(l.get('status') == 'up'
                   for l in data.get('topology', {}).get('links', [])))
        record = {'index': index + 1, 'healthy': bool(healthy), 'response': data}
    except Exception as exc:
        record = {'index': index + 1, 'healthy': False, 'error': str(exc)}
    record['elapsed_seconds'] = round(time.monotonic() - started, 3)
    results.append(record)
    (out / f'{index + 1:02d}.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    print(record['index'], 'PASS' if record['healthy'] else 'FAIL', record['elapsed_seconds'], flush=True)
    if index < 59:
        time.sleep(30)
(out / 'summary.json').write_text(json.dumps({'total': len(results),
    'passed': sum(r['healthy'] for r in results)}, indent=2), encoding='utf-8')
PY
```

通过条件：60/60 正常采集、无服务崩溃、无永久禁用控件、无持续积压。若期间手动注入故障，脚本预期的 6/6 就不成立，必须另开一轮干净测试，不能算系统随机失败或把该轮当全通过。

## 10. G：真实模型 13 场景评测

### G01 先只校验计划

默认拓扑、服务正常、真实密钥可用；停止 F05、关闭多余自动检测页，避免锁冲突。

```bash
python3 tools/eval_scenarios.py --dry-run
nh_get /api/network/state before-evaluation.json
```

预期：场景文件 13 项校验通过，当前 6/6。`--dry-run` 不调用模型、不注入故障，也不证明真实场景通过。

### G02 执行真实评测并保留退出码

```bash
set -o pipefail
python3 tools/eval_scenarios.py --out "$OUT/eval-report-1.json" \
  2>&1 | tee "$OUT/eval-console-1.txt"
EVAL_EXIT=$?
printf '%s\n' "$EVAL_EXIT" > "$OUT/eval-exit-1.txt"
nh_get /api/network/state after-evaluation.json
```

预期：报告有 13 个完整结果，无清理失败，评测后恢复 6/6。脚本退出码非 0 必须解释，不直接改为 0 或删除失败样例。

读取报告重点字段：

```bash
python3 - "$OUT/eval-report-1.json" <<'PY'
import json, sys
from pathlib import Path
r = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
keys = ['total', 'planned_total', 'passed', 'failed', 'errors', 'fallback',
        'llm_coverage', 'llm_accuracy', 'device_accuracy', 'mean_llm_duration_ms']
print(json.dumps({k: r.get(k) for k in keys}, ensure_ascii=False, indent=2))
for item in r.get('results', []):
    if item.get('status') != 'pass' or not item.get('device_match', True):
        print('需要复核：', item['name'], item.get('status'), item.get('predicted'),
              '设备匹配=', item.get('device_match'), item.get('error') or item.get('llm_error'))
PY
```

解释：`llm_coverage` 是真实模型覆盖率；`llm_accuracy` 是成功模型样本中的类型准确率；`device_accuracy` 是定位设备集合准确率；规则回退不算模型通过。报告 `passed` 的实现主要按模型来源和故障类型判断，**不能替代逐项检查 device_match 和命令可用性**。

建议先完整跑一轮，定位失败原因；正式效果报告再执行 3 轮，分别改成 eval-report-2/3 和对应 console 文件名，全部保留。不要覆盖第 1 轮只留下最好结果。

建议内部交付目标（需团队明确认可，不是原题规定）：基础采集/操作/恢复全部通过；3 轮模型覆盖率 ≥95%、类型准确率 ≥90%，设备定位和建议可用性单列。每轮 13 例样本很小，某一轮 1 例错就是 12/13≈92.3%，2 例错就是 11/13≈84.6%；小样本不能宣称模型普遍准确。

若使用自定义拓扑，改为 `--auto`；但基线连通性计数也要按主机数量重算，不能沿用本手册默认 6 条。

## 11. H：拓扑编辑和输入校验

这些是已有扩展功能，建议在核心场景验收之后测试；每次编辑可能重建整个网络，旧故障会标记为拓扑重建前记录。

### H01 添加、改 IP、删除主机

```bash
nh_post /api/hosts '{"name":"h4","ip":"10.0.0.4/8","switch":"s1"}' topology-add-h4.json
nh_get /api/network/state topology-four-hosts.json
nh_post /api/hosts/update '{"name":"h4","ip":"10.0.0.44/8"}' topology-update-h4.json
nh_get /api/topology topology-h4-new-ip.json
nh_post /api/hosts/remove '{"name":"h4"}' topology-remove-h4.json
nh_get /api/network/state topology-three-hosts.json
```

预期：4 主机正常时 12/12，改 IP 生效，删除后 6/6；页面对象和拓扑图同步。首次重建后允许等待控制器连接，但需要记录实际等待情况。

### H02 交换机和链路

```bash
nh_post /api/switches '{"name":"s4"}' topology-add-s4.json
nh_post /api/links '{"src":"s3","dst":"s4"}' topology-connect-s4.json
nh_get /api/topology topology-s4-connected.json
nh_post /api/links/remove '{"src":"s3","dst":"s4"}' topology-disconnect-s4.json
nh_post /api/switches/remove '{"name":"s4"}' topology-remove-s4.json
```

预期：对象增删准确，原三主机仍可正常工作。空交换机的无主机连接不应被误称主机通信故障。

### H03 非法输入必须拒绝且不破坏原拓扑

下面是故意失败的请求，用 curl 记录 HTTP 状态；**不要要求返回 200**：

```bash
curl -sS --max-time 30 -o "$OUT/reject-cycle.json" -w 'cycle HTTP=%{http_code}\n' \
  -H 'Content-Type: application/json' -d '{"src":"s1","dst":"s3"}' "$NH_BASE/api/links"
curl -sS --max-time 30 -o "$OUT/reject-duplicate-ip.json" -w 'IP HTTP=%{http_code}\n' \
  -H 'Content-Type: application/json' \
  -d '{"name":"h4","ip":"10.0.0.1/24","switch":"s1"}' "$NH_BASE/api/hosts"
curl -sS --max-time 30 -o "$OUT/reject-self-link.json" -w 'self HTTP=%{http_code}\n' \
  -H 'Content-Type: application/json' -d '{"src":"s1","dst":"s1"}' "$NH_BASE/api/links"
nh_get /api/network/state after-rejected-edits.json
```

预期：前三个为 400/422 等明确客户端错误，有可读原因；不能把这类输入错误变成 500。原拓扑不变，正常网络仍 6/6。还可测试重复名称、重复链路、未知节点和非法名称。

## 12. 离线自动化和浏览器流程验证

可以在独立测试环境执行，不要求真实 Ryu/Mininet/模型。不要把这些通过当作第 5～11 节实际验收的替代品。

```bash
python3 -m venv .venv-test
source .venv-test/bin/activate
python -m pip install -r requirements-dev.txt
python -B -m unittest discover -s tests
python -m playwright install chromium
python -B tests/browser_smoke.py
deactivate
```

Linux 浏览器若缺系统库，按 Playwright 输出安装所需系统依赖，再重试。Windows 开发机可用已安装的 Edge，按现有 Python 环境安装 requirements-dev 后运行相同两个测试命令。

当前预期：86 项测试通过；浏览器输出 `browser_workflows=passed`、`page_errors=[]`，包含慢响应、超时解锁、旧响应保护、恢复、历史、反馈等流程。测试用临时数据库和替代网络服务，不会验证真实 OpenFlow 交互。

浏览器测试会生成或覆盖 `.screenshots/analysis-review.png`。正常使用项目网页不会自动截图；验收现场截图需手工保存。

## 13. 常见失败如何定位和恢复现场

| 现象 | 先看什么 | 下一步 |
|---|---|---|
| 恢复后仍 2/6 | 全部链路、主机状态、其他未恢复故障 | 逐一恢复；不要清空所有流表 |
| 业务端口 LIVE，页面 down | 三台端口输出、`/api/topology` 是否 busy、运行版本 | 确认已部署 LOCAL 解析修复并重启控制服务 |
| 地址不同网段 | 当前主机 IP、掩码、路由 | 按 A02 恢复默认拓扑或人工正确配置 |
| 500/502 | 保存的完整 JSON、control.error、控制服务终端 | 根据具体接口、退出码、stderr 定位 |
| 409 | 是否有其他网络检测/操作 | 等待结束，停止重复刷新；本次修改未被接受 |
| 页面加载很慢 | Network 中轻量 state 与网络检测各自耗时 | 确认新前端、新后端均部署，强制刷新，查看 ping.duration_ms |
| ping complete=false | warnings、errors、untested 和每条 output | 区分未检测、命令失败与真实丢包，不能宣称正常 |
| source=mock | llm_error、模型来源、当前后端环境 | 排查密钥、余额、网络、模型地址；恢复后重测 |
| 流表错误后仍 6/6 | confirmed、对应 dpid/xid、ofp_error | 这是可能的正常结果，非法 FlowMod 不一定影响旧转发 |
| 重启后历史消失 | 项目目录、DB_PATH、是否删库 | 使用原目录/数据库；不要重建空库掩盖问题 |

一次失败后的默认拓扑恢复命令，逐条检查结果：

```bash
nh_post /api/faults/trigger '{"type":"link_up","src":"s1","dst":"s2"}' cleanup-link12.json
nh_post /api/faults/trigger '{"type":"link_up","src":"s2","dst":"s3"}' cleanup-link23.json
nh_post /api/faults/trigger '{"type":"host_up","src":"h1"}' cleanup-h1.json
nh_post /api/faults/trigger '{"type":"host_up","src":"h2"}' cleanup-h2.json
nh_post /api/faults/trigger '{"type":"host_up","src":"h3"}' cleanup-h3.json
nh_get /api/network/state cleanup-final.json
```

如果服务已停止，先重启相应服务；如果拓扑已改变，不能盲用上述节点名。必须重建时，保存失败证据后再执行 A02；不要默认删库或清流表。

验收结束如需恢复最初自定义拓扑：

```bash
ORIGINAL_SPEC=$(cat "$OUT/original-spec.json")
nh_post /api/topology/rebuild "$ORIGINAL_SPEC" restore-original-topology.json
nh_get /api/network/state restored-original-state.json
```

原拓扑若本来存在地址问题或故障，恢复后不保证默认 6/6；这一步恢复的是最初拓扑配置，不恢复当时故障端口的开关状态。

## 14. 证据归档与结果表

### 14.1 保存最终状态和日志

```bash
nh_get /api/health/details final-health.json
nh_get /api/network/state final-state.json
nh_get '/api/history?limit=200' final-history.json
cp logs/ryu_smoke.log "$OUT/ryu_smoke.log"
sudo cp logs/ryu_events.jsonl "$OUT/ryu_events.jsonl"
cp logs/control_acceptance.log "$OUT/control.log"
cp logs/backend_acceptance.log "$OUT/backend.log"
```

日志不存在时该条复制会失败，先确认对应启动方式；不要创建空日志冒充采集成功。归档日志可能包含主机信息和模型错误响应，分享前人工检查。不要复制 `.env`。如需要数据库备份，使用 SQLite backup，不直接依赖运行中的裸文件复制：

```bash
python3 - "$OUT/nethelper-backup.db" <<'PY'
import sqlite3, sys
from pathlib import Path
source = sqlite3.connect(Path('data/nethelper.db').resolve().as_uri() + '?mode=ro', uri=True)
target = sqlite3.connect(sys.argv[1])
try:
    source.backup(target)
finally:
    target.close()
    source.close()
PY
```

若配置了自定义数据库路径，将脚本中的默认路径改成实际路径；这是内部验收备份，不随公开源码发布。

保存截图后，打包整个本轮证据目录：

```bash
tar -czf "$OUT.tar.gz" -C "$(dirname "$OUT")" "$(basename "$OUT")"
printf '证据目录：%s\n归档文件：%s.tar.gz\n' "$OUT" "$OUT"
```

### 14.2 可复制填写的验收记录

每项填写通过/失败/未测，不能留空后统一写“全部通过”。

| 编号 | 验收项 | 结果 | 实际数据/证据文件 | 问题与处理 |
|---|---|---|---|---|
| A01～A03 | 环境、采集、正常 6/6、真实模型基线 | 待测 | | |
| B01 | s1-s2 断开、恢复、重复恢复、LOCAL | 待测 | | |
| B02 | s2-s3 断开与恢复 | 待测 | | |
| B03 | h1/h2/h3 不可达与恢复 | 待测 | | |
| B04 | s1/s2/s3 FlowMod 错误与旧错误隔离 | 待测 | | |
| C01～C02 | 日志、页面、证据、建议命令、人工执行边界 | 待测 | | |
| D01～D03 | 快照、版本、反馈、导出、重启持久化 | 待测 | | |
| E01～E03 | 多故障、单项恢复、外部断端口 | 待测 | | |
| E04～E06 | 服务停止、模型失败、恢复后正常 | 待测 | | |
| F01 | 5 目标 × 10 轮，100 次正式操作 | 待测 | 成功次数 /100 | |
| F02～F04 | 首屏、多页面、忙碌、失败解锁 | 待测 | 加载/操作耗时 | |
| F05 | 连续 30 分钟，60 次状态采集 | 待测 | 正常次数 /60 | |
| G01～G02 | 13 场景，建议 3 轮真实模型评测 | 待测 | 覆盖率/类型/定位/耗时 | |
| H01～H03 | 拓扑编辑与非法输入 | 待测 | | |
| 第 12 节 | 离线 86 测试、浏览器流程 | 待测 | | |
| 第 14 节 | 证据归档、可复现版本 | 待测 | | |

### 14.3 怎样判定项目完整性通过

1. **五项功能完整性**：A～D 各项通过，三类故障真实产生、AI 能基于证据给建议、Web 可查看、历史可持久保存；真实模型不可用时不能把规则降级结果冒充模型能力。
2. **稳定性门槛**：F01/F05 无未解释失败，页面无永久无响应，操作和采集失败有明确结果；发生过的问题须有修复后复测记录。
3. **效果单独评价**：保留 G 的全部结果、失败样例和模型版本；报告模型覆盖率、类型准确率、设备定位及建议可用性，不能以自动化测试数量替代效果。
4. **交付可复现**：启动说明、实际环境版本、默认拓扑、测试记录、截图、评测报告齐全；当前源码和新增文件全部纳入版本管理，记录验收版本。
5. **边界如实说明**：支持小规模无环学习交换网络；当前流表错误只覆盖一种非法 match；完整操作耗时包含探测之外的采集和接口操作；未检测不等于正常；AI 命令不会自动执行。

未测项写“未测”，失败项写实际原因。满足上述条件后，可给出“原始五项需求完成，指定实验环境验收通过”的结论；不能据此宣称已支持生产网络、多厂商设备或所有故障类型。
