# NetHelper 队友使用说明

这是供协作使用的独立项目副本。保留当前源码、前端、依赖清单、测试、评测脚本和验收操作手册。

## 初始状态

- 没有复制原项目的个人运行拓扑；`data/topology.json` 从 `mininet/topo.py` 的默认定义重新生成，为 s1—s2—s3 和 h1、h2、h3，地址为 10.0.0.1/8 至 10.0.0.3/8。
- 保留 `tools/scenarios.json`，这是通用测试用例，不是个人故障数据。上述两个 JSON 是项目配置和测试资源。
- 没有 SQLite 数据库、历史故障、模型回答、反馈、日志、评测结果、截图、个人 Word 报告或 Git 历史。
- 没有 `.env` 或实际 API 密钥；仅提供 `LLM_API_KEY` 为空的 `.env.example`。
- OVS 解析测试样本保留端口状态和输出格式，MAC 已替换成示例地址。
- 启动后系统会在本机重新生成数据库和日志，历史从空白开始。

## 首次使用

运行环境为 Ubuntu 虚拟机。Ryu、Mininet、Open vSwitch 的安装和环境检查按主 README 执行。本目录可以放在 `~/nethelper`，与 README 的命令路径一致。

```bash
cd ~/nethelper
python3 -m pip install --user -r requirements.txt
cp .env.example .env
nano .env
```

在自己的 `.env` 中填自己的 DeepSeek Key；不填也能启动，分析使用规则降级，页面会标明分析来源。不要把填写后的 `.env` 发给他人。

分别打开三个终端，先进入项目根目录，再按以下顺序运行：

终端 1：

```bash
cd ~/nethelper
mkdir -p logs
PYTHONPATH=. ryu-manager --verbose --observe-links \
  controller.nethelper_app \
  ryu.app.gui_topology.gui_topology 2>&1 | tee logs/ryu_smoke.log
```

终端 2：

```bash
cd ~/nethelper
sudo python3 mininet/control_service.py
```

终端 3：

```bash
cd ~/nethelper
python3 backend/main.py
```

浏览器打开 http://127.0.0.1:8001/ 。完整安装、停止与清理方法见 `README.md`；详细验收步骤见 `docs/项目完整性验收操作手册.md`。

## 离线检查

```bash
python3 -m pip install --user -r requirements-dev.txt
python3 -B -m unittest discover -s tests -v
python3 -B tools/eval_scenarios.py --dry-run
```

初始默认拓扑文件随本副本提供；运行期间的拓扑编辑只影响本副本。`.gitignore` 忽略本地拓扑状态、凭据与运行数据，避免之后误提交。如果以后从 Git 获取源码且缺少该文件，可在运行离线测试前重新生成默认配置：

```bash
python3 - <<'PY'
import ast
import json
from pathlib import Path
source = ast.parse(Path("mininet/topo.py").read_text(encoding="utf-8"))
node = next(n for n in source.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "DEFAULT_TOPOLOGY" for t in n.targets))
Path("data").mkdir(exist_ok=True)
Path("data/topology.json").write_text(
    json.dumps(ast.literal_eval(node.value), ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8")
PY
```

后续如果再转发项目，请重新排除 `.env`、`data` 中的个人状态和数据库、`logs`、截图及导出的故障记录，不能直接把使用过的目录当成干净副本。
