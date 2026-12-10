# 启动说明

﻿这是 NetHelper 当前版本的干净项目副本，包含源码、依赖、测试和验收文档。

本副本使用默认的 3 台交换机 + 3 台主机，不包含个人修改后的拓扑。
交换机为 s1—s2—s3；h1、h2、h3 分别连接对应交换机。
可以在“拓扑管理”页面修改，想恢复默认时点“恢复默认拓扑”即可。

本副本不包含 .env、个人数据库、历史记录、日志和截图。
队友需要创建自己的 .env 并填写自己的 DeepSeek Key。
数据库和日志会在运行时生成，历史记录从空白开始。

首次配置（在 Ubuntu 虚拟机中执行，系统依赖按 README 安装）：
cd ~/nethelper
python3 -m pip install --user -r requirements.txt
cp .env.example .env
nano .env

填写：
LLM_API_KEY=自己的DeepSeek密钥
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
LLM_TIMEOUT=45

已有 .env 时不要再次执行 cp，以免覆盖自己的配置。
不填 Key 也能启动，分析会使用规则降级，并标明分析来源。

当前端口：
- Ryu GUI：8080
- FastAPI：8001
- Mininet 控制服务：9000
- Ryu OpenFlow：6653
- NetHelper 自定义 Ryu API：8090

启动顺序（分别使用三个终端）：

1. Ryu + NetHelper 自定义应用 + Ryu GUI：
cd ~/nethelper
mkdir -p logs
PYTHONPATH=. ryu-manager --verbose --observe-links \
  controller.nethelper_app \
  ryu.app.gui_topology.gui_topology 2>&1 | tee logs/ryu_smoke.log

当前版本使用 controller.nethelper_app，不再加载 ryu.app.simple_switch_13，也不要同时加载两者。

2. 控制服务：
cd ~/nethelper
sudo python3 mininet/control_service.py

如需清理旧网络，先停止旧控制服务，再在本次启动前执行 sudo mn -c。
实验网络运行期间不要执行 sudo mn -c。

3. 后端：
cd ~/nethelper
python3 backend/main.py

三个终端保持运行。以上假设项目放在 ~/nethelper；目录不同时替换 cd 路径。

虚拟机内访问：
故障分析：http://127.0.0.1:8001/
拓扑管理：http://127.0.0.1:8001/topology
原始日志：http://127.0.0.1:8001/logs
Ryu GUI：http://127.0.0.1:8080/

从 Windows 访问时，将 127.0.0.1 换成 Ubuntu 虚拟机 IP，并确保网络和端口可达。

注意：
- 不要使用或转发别人的 .env 和 API Key。
- 默认网络正常时为 6/6 条有向通路连通；刚启动时可等待片刻后重新检测。
- 历史故障保留当时快照，恢复结果请看当前网络检测。
- 流表错误可能出现“已报错但仍能通信”，这是该实验的正常现象。
- Ryu GUI 未启动时，控制器拓扑视图不可用；完整演示请启动全部组件。
- data/topology.json 是本机拓扑配置，不要随便删除；tools/scenarios.json 是通用评测用例。
- AI 只提供人工排查建议，不自动执行建议命令。
- 使用后再次转发时，排除自己的 .env、数据库、个人拓扑、日志及故障导出记录。

详细安装：README.md
详细验收：docs/项目完整性验收操作手册.md
