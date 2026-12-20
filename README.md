# 客服质检与接待分析中台

这是一个本地部署的客服质检系统，由 **Chrome / Edge 浏览器扩展** 和 **Python 本地中台** 两部分组成。系统对接 UDesk 与七鱼工作台，用于质检和运营分析。客服可以手动确认替换草稿内的错字，插件不会自动向顾客发消息。

**0.9.2 测试版** · [管理端离线预览](preview/BOBO.html) · [Windows 插件联调包](preview/BOBO-Plugin-0.9.2.zip) · [运行和验证说明](preview/README.md)

只想看界面时，下载上面的 HTML 文件，用 Edge 或 Chrome 双击打开即可。页面使用模拟数据，顶部可切换管理和员工视角。

[黑金版界面截图、部署说明和验证范围](docs/racing/README.md)

## 功能概览

- 浏览器扩展（MV3）
  - 在工作台页面只读采集顾客消息和客服草稿；
  - 发送前 / 发送后质检，A / B / C 分级与扣分；
  - 错别字、禁用词、产品术语、服务态度、未正确定位、安抚缺失等规则；
  - 顾客截图 OCR 证据、会话上下文隔离、动态质检配置；
  - 侧边栏只保留质检提示，不提供自动回复或自动发送。
- 本地中台
  - 账号、角色与权限（管理员 / 质检员 / 客服主管 / 一线客服）；
  - 实时质检监控、质检看板、质检整改与人工复核；
  - 接待分析：每日接待类型、类型占比、人员接待看板；
    - 人员接待看板按业务展示：接待量、首响、均响、绝对满意度；
    - 支持日期、平台（七鱼 / UD）、项目、小时筛选；
    - 绝对满意度 = 满意评价数 ÷ 接待量；
  - 客户之声 / VOC 分析、飞书摘要；
  - 知识库、知识抽取、回访闭环、规则草案；
  - 飞书通知、数字主管、每小时只读接待数据同步（可选）。

## 目录结构

```text
extension/            Chrome / Edge 扩展源码、测试与演示页
platform/
  server.py           中台 HTTP 服务（默认 8767 端口）
  src/bpo/            质检、接待分析、看板、VOC、知识库等业务模块
  web/                管理页面与人员接待看板页面
  config/             项目配置、质检规则、守卫规则与配置示例
  tests/              Python 单元测试
  tools/              初始化、导入与维护脚本
  adapters/           UDesk / 七鱼开放接口适配器
  automation/         只读接待数据抓取脚本
  userscript/         用户脚本
  kb/                 知识库目录说明（知识内容不随仓库分发）
setup.ps1             Windows 一键安装脚本（可选）
start.ps1             Windows 启动脚本（可选）
```

## 快速开始

环境要求：Python 3.10+（Web 服务只使用标准库）。Windows 脚本需要 PowerShell。

1. 创建首个管理员账号：

   ```powershell
   python platform/tools/create_admin.py --username admin --display-name 管理员
   ```

   命令会输出一次性临时密码，首次登录后系统会要求修改密码。

2. 启动中台：

   ```powershell
   python platform/server.py
   ```

   默认地址：`http://127.0.0.1:8767`。可通过环境变量 `BPO_PORT`、`BPO_HOST` 或命令行参数修改端口和监听地址。

3. 打开 `http://127.0.0.1:8767`，使用刚创建的管理员账号登录。

4. 加载浏览器扩展：

   - 打开 Chrome / Edge 的扩展管理页，开启「开发人员模式」；
   - 选择「加载解压缩的扩展」，指向本仓库的 `extension/` 目录；
   - 确认 `extension/data/deployment-config.js` 中的 `endpoint` 指向中台地址（默认 `http://127.0.0.1:8767`）；
   - 刷新 UDesk / 七鱼工作台页面。

Windows 也可以运行 `setup.ps1` 安装计划任务并配置模型密钥；脚本会在 `runtime/` 下保存本机加密密钥，该目录已被 `.gitignore` 忽略。

## 配置说明

仓库只提交配置模板，真实密钥和个人配置需要在本地创建：

| 本地文件（已忽略） | 模板 | 用途 |
| --- | --- | --- |
| `platform/config/llm.json` | `platform/config/llm.example.json` | 模型接口地址、模型名与 API Key |
| `platform/config/feishu_bot.json` | `platform/config/feishu_bot.example.json` | 飞书机器人 `app_id` / `app_secret` |
| `platform/config/external_login_accounts.json` | `platform/config/external_login_accounts.example.json` | 每小时自动同步接待数据时的只读账号配置 |
| `platform/config/accounts.seed.json` | 由 `tools/create_admin.py` 或 `tools/bootstrap_accounts.py` 生成 | 初始账号种子 |

其他可配置项：

- `platform/config/projects/*.json`：项目配置（项目名、渠道、SLA、人设与升级规则）；
- `platform/config/qa_rubrics/boke.json`：质检标准与扣分口径；
- `platform/config/guard_rules/boke.json`：发送前守卫规则与词库；
- `platform/config/service_voice.json`：客服沟通风格配置；
- `platform/kb/`：知识库数据目录，格式与维护规则见 `platform/kb/README.md`。

## 主要接口

中台启动后可访问：

- `GET /api/health`：健康检查；
- `GET /api/reception/analysis`：接待类型分析；
- `GET /api/reception/board`：按业务与人员聚合的接待看板（接待量、首响、均响、绝对满意度）；
- `GET /api/agent-metrics/summary`：插件侧人员响应与满意度汇总；
- `GET /api/board/summary`：质检运营看板；
- `GET /api/voc`：客户之声；
- `GET /api/state`：工作台状态；
- `POST /api/guard/check`、`POST /api/copilot/analyze`：发送前质检与质检分析；
- `POST /api/monitor/draft-events`、`POST /api/monitor/events`：扩展开草稿 / 已发送质检上报。

## 接待数据口径

- **接待量**：客户主动发起的新会话。七鱼排除关联 / 重复会话与无客户消息的会话；UD 排除客户消息数为 0 的会话；按平台会话 ID 去重。
- **首响**：有效会话中首次客服回复耗时的均值。
- **均响**：有效会话中平均客服回复耗时的均值。
- **绝对满意度**：满意评价数 ÷ 接待量；未评价、一般、不满意均不计为满意。
- 若某个平台导出缺少「满意度-服务评价」字段，页面会明确提示，该平台侧按 0 个满意计入满意度。

## 数据与安全

仓库不包含以下内容，并且已通过 `.gitignore` 防止误提交：

- 真实顾客对话、订单 / 充值数据、质检日志与 VOC 导出；
- 内部知识库原文、飞书聊天记录与截图；
- 账号数据库、初始账号种子、密码哈希；
- 模型 API Key、飞书 App Secret / Webhook、扩展签名私钥；
- 浏览器登录资料、运行日志与本地临时输出；
- 编译产物与第三方依赖目录。

请不要把真实数据写入上述配置文件后再提交到公开仓库；如需公开演示，请使用脱敏样例数据。

## 测试

```powershell
# Python 测试（部分用例依赖本地样例数据）
python -m unittest discover -s platform/tests -p "test_*.py"

# 扩展测试
node --test extension/tests/*.test.cjs
```

## 可选依赖

- 飞书机器人：`pip install -r requirements.txt`（`lark-oapi`）；
- 资料导入工具：`openpyxl`、`python-docx` 等按需安装；
- 每小时接待数据自动同步：Node.js + Playwright（浏览器自动化依赖本地环境配置）。
