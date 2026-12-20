import io,json,os,shutil,sys,threading,zipfile,tempfile,urllib.request as u,http.cookiejar,urllib.error
from datetime import date,timedelta
from pathlib import Path
import subprocess
lab=Path(__file__).resolve().parent
root=lab.parents[1]
tmp=tempfile.TemporaryDirectory()
p=Path(tmp.name).resolve()
for name in ['extension','platform']:
 shutil.copytree(root/name,p/name,ignore=shutil.ignore_patterns('data' if name=='platform' else 'tests','__pycache__'))
sys.path.insert(0,str(p/'platform'))
import server as s
user,initial=s.AUTH.create_user('check','测试主管','admin',['ud','qiyu'])
s.AUTH.change_password(user['id'],initial,'Example-'+initial+'A6')

import socket
with socket.socket() as probe:
 probe.bind(('127.0.0.1',0))
 port=probe.getsockname()[1]
url=f'http://127.0.0.1:{port}'
session=u.build_opener(u.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def read(path,body=None):
 return json.load(session.open(u.Request(url+'/api/'+path,data=json.dumps(body).encode() if body else None,headers={'Content-Type':'application/json'})))
def start():
 server=s.ThreadingHTTPServer(('127.0.0.1',port),s.Handler)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 return server
def stop(server):
 server.shutdown()
 server.server_close()
z=zipfile.ZipFile(io.BytesIO(s.extension_package.package()))
z.extractall(p/'packed')
plug=str(p/'packed')
with subprocess.Popen(['node',str(lab/'harness.cjs'),plug,url],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
 def msg(kind,x=None,**kw):
  proc.stdin.write(json.dumps(dict(type=kind,payload=x,**kw))+'\n')
  proc.stdin.flush()
  line=proc.stdout.readline()
  assert line,line
  return json.loads(line)
 print(msg('QA_REPORT_STATUS'))
 d=str(date.today()-timedelta(days=4))
 x=dict(extension_version='0.9.2',conversation_key='demo001',agent='模拟客服',observed_at=d+'T23:59:58')
 for plat in ['qiyu','udesk']:
  for typ in ['response','reception']:
   r=msg('QA_AGENT_METRIC',dict(x,platform=plat,type=typ,duration_sec=17,is_first=True))
   assert r.get('queued'),r
 m=dict(x,platform='qiyu',project='超能下蛋鸭',draft='试练之塔',issues=[dict(id='typo:1',name='术语',level='C',evidence='试练之塔',message='术语错误')])
 assert msg('QA_MONITOR_EVENT',m)['queued']
 r=msg('QA_REPORT_STATUS')
 print('offline',r);assert r['samples']==4 and r['qa']==1 and not r['online']
 srv=start()
 try:
  r=msg('QA_REPORT_STATUS',retry=True)
  print('after reconnect',r);assert r['online'] and r['count']==0
  assert msg('QA_REPORT_STATUS',retry=True)['count']==0
  assert read('auth/login',dict(login='check',password='Example-'+initial+'A6'))['ok']
  assert read('service-today')['sessions']==0
  a=read('service-today?start='+d+'&end='+d)
  print('historical',a);assert a['sessions']==2 and a['first']==2 and a['average']==17
  a=read('agent-metrics/summary?start='+d)
  assert a['agents'][0]['receptions']==2
  assert read('monitor/summary?start='+d)['totals']['events']==0
  assert read('quality/review/queue?start='+d)['total']==0
  assert read('monitor/summary?start='+str(date.today()))['totals']['events']==1
  assert read('quality/review/queue?start='+str(date.today()))['total']==1
  for param in ['start=bad','start=2020-02-31','start=2100-01-01','start=2023-12-12&end=2022-01-02']:
   try:read('service-today?'+param);raise AssertionError(param)
   except urllib.error.HTTPError as exc:assert exc.code==400
  e=s.AGENT_METRICS._rows[0]
  assert s.AGENT_METRICS.record(e)['reason']=='duplicate'
  assert s.agent_metrics.AgentMetricsMonitor(s.AGENT_METRICS.path).record(e)['reason']=='duplicate'
  print('PASS data, retry, QA, dates, dedup')
 finally:stop(srv);proc.terminate()
