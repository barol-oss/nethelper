# 交付说明

NetHelper 交付说明（可继续修改）
================================

一、快速启动
   cd ~/nethelper-2
   chmod +x start.sh stop.sh
   ./start.sh      # 需要输入一次 sudo 密码，等待约 30-60 秒
   ./stop.sh       # 停止三个服务并清理网络

二、包内内容
- 后端：backend/（FastAPI、诊断、认证）
- 控制器：controller/nethelper_app.py（自定义 Ryu 应用）
- 网络控制：mininet/（Mininet 控制服务、拓扑与校验）
- 前端：frontend/（5 个页面、app-v2.css、shell.js、auth.js）
- 文档：README.md、使用说明.md、启动说明.txt、docs/
- 工具与测试：tools/、tests/
- 一键脚本：start.sh、stop.sh
- 依赖：requirements.txt、requirements-dev.txt、.env.example

三、已排除（避免泄露与污染）
- .env（API Key）
- data/nethelper.db（账号与历史）
- data/topology.json（个人拓扑）
- logs/（运行日志）
- __pycache__、*.pyc、*.bak.*

四、首次使用
1) python3 -m pip install --user -r requirements.txt
2) cp .env.example .env，填入 DeepSeek Key
3) ./start.sh
4) 浏览器打开 http://虚拟机IP:8001/
   首次注册的账号自动成为管理员。

五、端口
6653 Ryu / 8080 Ryu GUI / 8090 自定义 API / 9000 控制服务 / 8001 后端
不能与旧版本同时运行；没有 Key 也能启动，分析会走规则降级。

六、后续修改提示
- 前端统一样式在 frontend/app-v2.css，页面外壳由 shell.js 注入；
- 新增页面需同时在后端注册路由，并在 shell.js 的导航与标题映射中登记；
- 修改 .env 后必须重启后端；
- 拓扑数据按账号保存在 user_topology 表，登录时恢复。
