# BOBO 客服运营中心 · 内部预览

下载 [BOBO.html](BOBO.html)（GitHub 文件页右上角的下载按钮），用 Edge 或 Chrome 打开。预览不需要 Python、网络或登录，也不读取中台数据。演示操作会保存在当前浏览器，请勿录入真实客户资料。

- **管理视角**可查看团队总览、接待、质检、待办和坐席表现。点「今日」选择任意历史单日或区间，最多 366 天。待办和复核独立筛选，默认展示全部日期，避免遗漏未结事项。
- **员工视角**可查看个人表现和待处理事项。视角切换仅用于体验，实际中台仍按账号权限控制。
- **插件试用**可输入模拟草稿，检查错别字、承诺和安抚提醒。离线试用仅执行本地规则，不发送消息。

## Windows 插件联调

使用 [0.9.2 测试包](BOBO-Plugin-0.9.2.zip)，完整解压后阅读包内的《使用说明》。需要 Python 3.11+ 和允许加载测试扩展的独立浏览器配置。双击 Start-Windows.cmd 启动临时接收页，按说明加载 extension 文件夹。仅限测试账号，务必先确认本机 8767 端口空闲。临时接收页与上面的模拟看板相互独立。测试后移除测试插件，使用 Ctrl+C 正常关闭服务。

## 重新构建和验证

从干净的源码副本进入 preview 目录，使用 Node.js 22+ 和 Python 3.11+。

```sh
npm ci
npm run build
npm test
python lab/kit.py
python lab/integration.py
```

构建会更新同目录下的 HTML 和联调包。集成测试用模拟的 Chrome 消息与存储接口、独立临时目录和本机 HTTP 服务，覆盖断线补传、事件去重和按日查询。正式工作台的页面采集和 Windows 真机仍需分别验收。

配套中台的 /api/service-today、/api/agent-metrics/summary、/api/monitor/summary 和 /api/quality/review/queue 接受 start 和 end 两个 YYYY-MM-DD 查询参数，按服务端本地日历统计，含首尾日期。例如 `?start=2026-01-01&end=2026-01-31`。

本次验证通过 90 项插件测试。中台原有 109 项测试中还有 32 项未通过，涉及模型、知识库、导入数据、飞书及质检流程等。此版本用于内部试用。
