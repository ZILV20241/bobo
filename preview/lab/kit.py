from pathlib import Path
import io,sys
lab=Path(__file__).resolve().parent
repo=lab.parents[1]
sys.path.insert(0,str(repo/'platform'))
from src.bpo.extension_package import package
from zipfile import ZipFile,ZIP_DEFLATED
ext=ZipFile(io.BytesIO(package()))
with ZipFile(lab.parent/'BOBO-Plugin-0.9.2.zip','w',ZIP_DEFLATED) as z:
 for name in ext.namelist():z.writestr('extension/'+name,ext.read(name))
 for pat in ['server.py','src/bpo/*.py','config/projects/egg_duck.json','config/projects/speed_rush.json','config/qa_rubrics/boke.json','config/guard_rules/boke.json','config/service_voice.json']:
  for f in (repo/'platform').glob(pat):z.write(f,f.relative_to(repo).as_posix())
 for file in ('diagnostics.html','start.py'):z.write(lab/file,file)
 z.writestr('Start-Windows.cmd','@echo off\r\ncd /d "%~dp0"\r\npython -I -X utf8 start.py\r\nif errorlevel 1 pause\r\n')
 z.writestr('使用说明.txt',"""BOBO 0.9.2 本机联调测试包 · 请勿在正式客服账号启用
完整解压。Windows 需要 Python 3.11 或更高版本。双击 Start-Windows.cmd，保留窗口，浏览器自动打开接收记录页。
Chrome 或 Edge 的扩展管理页，在允许开发者模式的专用测试配置中加载已解压的 extension 文件夹。若公司策略禁用，请联系管理员，不要更改策略。
仅支持 boke.udesk.cn 与 bokecs.qiyukf.com 工作台。请先停用同一浏览器里的旧测试插件，防止重复计数。
仅在获得授权的测试坐席中打开插件侧栏，点击检查并补传。核对联调页的连接时间。使用模拟客户消息和测试草稿，不输入真实客户资料。
插件只检测、提醒和按需替换，不会自动发给客户。模型、OCR、飞书推送和正式库未接入。页面以本地时间统计，支持历史日期查询。
临时目录内可能含测试对话片段。使用 Ctrl+C 正常退出清理本地临时数据，强制关机可能留存。测试结束请停用并移除测试插件。
上报待传只存在本次浏览器会话，最多 30 分钟，每类队列 100 条。模拟管理看板不会自动读取联调页数据。
如果 8767 端口已占用，请不要接入已有生产服务。请用独立的测试环境。
""".encode('utf-8-sig'))
