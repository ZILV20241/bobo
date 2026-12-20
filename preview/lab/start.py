"""BOBO local integration sandbox. Does not connect to cloud services."""
import os, sys, tempfile, shutil, time, secrets, webbrowser, urllib.parse
from pathlib import Path
from datetime import date
root=Path(__file__).resolve().parent
test=tempfile.TemporaryDirectory(prefix="BOBO-lab-")
base=Path(test.name)/'platform'
shutil.copytree(root/'platform',base)
for k in list(os.environ):
    if k.startswith(('BPO_', 'FEISHU', 'QA_', 'OPENAI_', 'DEEPSEEK_')):
        del os.environ[k]
sys.path.insert(0,str(base))
def isolate(event,args):
    if event in ('socket.connect','subprocess.Popen','os.system'):
        raise PermissionError('联调环境不启用外部服务')
sys.addaudithook(isolate)
import server as s
path='/lab/'+secrets.token_urlsafe(24)
last_ping=None
class Local(s.Handler):
    def log_message(self,*args):pass
    def allowed(self):
        origin=self.headers.get('Origin','')
        return (self.headers.get('X-BPO-Extension')==s.EXTENSION_ID and
            (not origin or origin.startswith('chrome-extension://')) and
            self.headers.get('Host') in {'127.0.0.1:8767','localhost:8767'})
    def do_GET(self):
        global last_ping
        url=urllib.parse.urlparse(self.path)
        if url.path==path and self.headers.get('Host')=='127.0.0.1:8767':
            params=urllib.parse.parse_qs(url.query,keep_blank_values=True)
            try:window=s.calendar_window(params)
            except (ValueError,OverflowError,OSError):return self._json({'error':'日期无效，请选择不超过 366 天的历史区间'},400)
            if window:
                return self._json(dict(ping=round(time.time()-last_ping) if last_ping else None,
                    **s.AGENT_METRICS.service_today(s.datetime.now().astimezone(),window=window),
                    sent=s.MONITOR.summary(window=window)['totals']['events'],
                    drafts=s.MONITOR.summary(window=window,state='draft')['totals']['events'],
                    review=s.quality_review.list_queue(window=window)['total']))
            content=(root/'diagnostics.html').read_text(encoding='utf8').replace('DATE_TODAY',date.today().isoformat()).encode()
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(content)))
            self._security_headers()
            self.end_headers()
            self.wfile.write(content)
            return
        if not self.allowed() or url.path not in ('/api/extension/ping','/api/extension/qc-standard'):
            return self._json({'error':'仅限本机测试插件'},403)
        if url.path.endswith('ping'):last_ping=time.time()
        super().do_GET()
    def do_POST(self):
        if not self.allowed() or self.path not in {'/api/agent-metrics/events','/api/monitor/events','/api/monitor/draft-events','/api/guard/check','/api/copilot/analyze','/api/frontline/brief'}:
            return self._json({'error':'测试环境未启用该功能'},403)
        super().do_POST()
with s.ThreadingHTTPServer(('127.0.0.1',8767),Local) as http:
    url='http://127.0.0.1:8767'+path
    print('BOBO 本地联调 · 仅限测试账号。按 Ctrl+C 停止。',url,flush=True)
    if sys.platform=='win32':
        try:os.startfile(url)
        except OSError:pass
    try:http.serve_forever()
    except KeyboardInterrupt:pass
test.cleanup()
