'use strict';
const $=s=>document.querySelector(s),$$=s=>Array.from(document.querySelectorAll(s)),esc=t=>String(t??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
function ic(n,size=18){return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+icons[n]+'</svg>'}
const doIt=(a,t,c='',attr='')=>'<button class="'+c+'" data-do="'+a+'" '+attr+'>'+t+'</button>';
const sel=(id,value,arr,label,icon='')=>'<label class="select '+(icon?'icon':'')+'">'+(icon?ic(icon,16):'')+'<select id="'+id+'" aria-label="'+label+'">'+arr.map(([v,t])=>'<option value="'+v+'" '+(String(value)===String(v)?'selected':'')+'>'+t+'</option>').join('')+'</select>'+ic('ChevronDown',15)+'</label>';
const entries=Object.entries,values=Object.values,fmt=n=>n.toLocaleString('en-US'),pad=n=>String(n).padStart(2,'0'),sum=(arr,fn)=>arr.reduce((a,b)=>a+fn(b),0),pct=(a,b)=>b?100*a/b:null,disp=(v,unit='')=>v==null?'—':(unit?Number(v).toFixed(1):fmt(v))+unit;
const tag=(s,c='gray')=>'<span class="tag '+c+'">'+esc(s)+'</span>',mark=(n,c)=>'<div class="mark '+c+'">'+ic(n,21)+'</div>',empty=t=>'<div class="empty">'+ic('CircleCheck',27)+esc(t)+'</div>';
const people=['林晓雨','陈晨','王子涵','苏曼','张宇航','陆一鸣','许知夏','周嘉宁','张小博'],projects=['超能下蛋鸭','一路狂飙'],channels=['七鱼','UDesk'],me=0;
const person=i=>'<span class="person"><img class="avatar" alt="" src="'+faces[i]+'"><span>'+people[i]+'</span></span>';
const names={lab:'插件试用',home:'团队总览',todo:'待办中心',quality:'质检复核',traffic:'接待分析',voice:'客户之声',team:'坐席管理',kb:'知识库',rules:'质检标准',settings:'预警设置',mine:'我的工作台',feedback:'我的质检'};
const navIcons={lab:'Headset',home:'LayoutDashboard',todo:'Inbox',quality:'ClipboardCheck',traffic:'ChartNoAxesCombined',voice:'MessagesSquare',team:'Users',kb:'BookOpen',rules:'Scale',settings:'Settings',mine:'LayoutDashboard',feedback:'ClipboardCheck'};
const who=['管理视角','员工视角'],groups=['全部项目',...projects],periods=['今日','近 7 天','近 30 天'],since=['昨日同期','前 7 天','前 30 天'];
const app=$('#app'),drawer=$('#drawer');
const init={goal:90,limit:60,score:95,records:{},extra:[]};
let store=structuredClone(init),persistent=true;
try{store={...store,...JSON.parse(localStorage.getItem('bobo-ops-v3')||'{}')}}catch{persistent=false}
function save(){try{localStorage.setItem('bobo-ops-v3',JSON.stringify(store))}catch{persistent=false}}
let focusRisk=false,view='home',staff=false,project=0,period=0,mode=0,sort='count',desc=true,tab='all',kind='all',query='',page=0,agent=-1,channel=-1,chartbox=null,selected='',tm;
function toast(t){const el=$('#toast');clearTimeout(tm);el.textContent=t;el.className='show';tm=setTimeout(()=>el.className='',2900)}
const today=new Date();function date(d=0){let a=new Date(today);a.setDate(a.getDate()-d);return pad(a.getMonth()+1)+'/'+pad(a.getDate())}
let seed=91371;function rand(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296}
const topics=['充值未到账','活动奖励','账号登录','玩法咨询','道具异常','退款申请','其他问题'];
const traffic=[38,82,119,103,68,94,144,127,170,139,95],prev=[28,58,89,96,62,81,106,98,138,106,79],sessions=[];
const iso=(d=0)=>{const a=new Date(today);a.setDate(a.getDate()-d);return a.getFullYear()+'-'+pad(a.getMonth()+1)+'-'+pad(a.getDate())};
function indexOfDay(s){
 if(!/^\d{4}-\d\d-\d\d$/.test(s)||!Number.isFinite(Date.parse(s)))return null;
 const d=Math.round((Date.parse(iso())-Date.parse(s))/86400000);
 return iso(d)===s?d:null;
}
let custom=[0,0],workRange=null;
const startOffset=()=>period===3?custom[0]:0;
const length=()=>period===3?custom[1]-custom[0]+1:[1,7,30][period];
const rangeName=r=>r?iso(r[1])+(r[0]!==r[1]?' 至 '+iso(r[0]):''):'全部日期';
function selectWindow(r,isWork=false){
 if(isWork){workRange=r;page=0}
 else{
  custom=r;period=3;focusRisk=false;
  periods[3]=rangeName(r);since[3]=length()===1?'前一天':'前 '+length()+' 天';
 }
 drawer.close();render()
}
function chooseDate(work,single,from,to){
 const range=work?workRange:[startOffset(),startOffset()+length()-1];
 single=single??(range?range[0]===range[1]:true);
 const fieldDay=(id,t,v)=>'<label>'+t+'<input id="'+id+'" class="field" type="date" min="0001-01-01" max="'+iso()+'" value="'+v+'"></label>';
 const a=from||iso(range?.[1]??0),b=to||iso(range?.[0]??0);
 panel(work?'按记录日期筛选':'选择统计日期','<div id="calendar" data-work="'+(+work)+'">'+tabs('dtype',[[1,'指定某天'],[0,'日期区间']],+single)+'<div class="fields">'+fieldDay('startDay',single?'查看日期':'开始日期',a)+(single?'':fieldDay('endDay','结束日期',b))+err+'</div><div class="block">'+tabs('quick',[['today','今天'],['last','昨天'],['week','近 7 天'],['month','近 30 天'],['mtd','本月'],['prior','上月'],...(work?[['any','全部日期']]:[])],'','pills')+'</div><div id="rangeHint" class="help split"></div><div class="actionbar">'+doIt('applyRange','应用日期','btn primary')+doIt('close','取消','btn')+'</div></div>');
 const hint=()=>{let f=indexOfDay($('#startDay').value),t=single?f:indexOfDay($('#endDay').value);
 let problem=f===null||t===null?'请选择完整有效的日期。':Math.min(f,t)<0?'不能选择未来日期。':f<t?'结束日期不能早于开始日期。':f-t>=366?'一次可查看 366 天，请缩短区间。':'';
 $('#err').textContent=problem;$('#rangeHint').textContent=work?'按事项发生日筛选。保持全部日期可避免遗漏未结任务。':problem?'起止日期都计入统计。':'共 '+(f-t+1)+' 天，含首尾两日。对比时段为 '+rangeName([f+1,f+(f-t+1)])+'。演示数据按日期模拟生成。';
 return problem?null:[t,f]};
 $('#calendar').oninput=hint;hint();
 $('#calendar').querySelector('[data-do="applyRange"]').onclick=e=>{e.stopPropagation();let r=hint();if(r)selectWindow(r,work)};
}
function dayAction(op,key){
 const work=$('#calendar')?.dataset.work==='1';
 if(op==='dtype')return chooseDate(work,!!+key,$('#startDay').value,$('#endDay')?.value||$('#startDay').value);
 if(op==='quick'){
 const m=today.getDate()-1;
 let r={today:[0,0],last:[1,1],week:[0,6],month:[0,29],mtd:[0,m],prior:[m+1,m+new Date(today.getFullYear(),today.getMonth(),0).getDate()],any:null}[key];
 if(!work&&['today','week','month'].includes(key)){period=['today','week','month'].indexOf(key);focusRisk=false;drawer.close();return render()}
 return selectWindow(r,work)
 }
}
function dateControl(work){
 const r=work?workRange:[startOffset(),startOffset()+length()-1],one=r&&r[0]===r[1];
 const b=(a,k,t)=>doIt('shift:'+a,ic(k,15),'iconbtn','aria-label="'+t+'" '+(a==='-1'&&!r[0]?'disabled':''));
 return '<div class="dayControl">'+(one?b(1,'ChevronLeft','前一天'):'')+doIt('calendar:'+(+work),ic('CalendarDays',16)+(work?rangeName(r):periods[period])+ic('ChevronDown',15),'','title="选择单日或任意日期区间"')+(one?b(-1,'ChevronRight','后一天'):'')+'</div>'
}
const samples=new Map();
function generate(d){
 const stamp=iso(d);
 if(samples.has(stamp))return samples.get(stamp);
 const list=[];
 seed=Math.floor(Date.parse(stamp)/86400000)+7135;
 const profile=rand();
 for(let h=0;h<11;h++){
 const total=Math.round(traffic[h]*(.74+rand()*.39));
 for(let n=0;n<total;n++){
 let a=Math.floor(rand()*8),p=+(a%3===1||a%3===2&&rand()>.53),c=+(rand()<.39);
 let slow=rand()<([.033,.065,.14,.043,.072,.04,.022,.112][a]+(h===8?.052:0)+.019*profile);
 let sec=slow?61+Math.floor(rand()*110):3+Math.floor(rand()*39);
 let rated=rand()<.51,good=rand()>(.015+(slow?.12:0)+(a===2?.048:0)+.01*profile);
 let topic=Math.floor(Math.pow(rand(),1.65)*topics.length);
 list.push({d,h,a,p,c,sec,topic,rated,good,solved:rand()>.12+(slow?.2:0)});
 }}
 if(samples.size>=65)samples.delete(samples.keys().next().value);samples.set(stamp,list);return list
}
function rows(old=false,one=-1){
 const result=[],start=startOffset()+length()*+old;
 for(let d=start;d<start+length();d++)for(let r of generate(d)){
 if((!project||r.p===project-1)&&(!staff||r.a===me)&&(one<0||r.a===one)&&(view!=='traffic'||channel<0||r.c===channel))result.push(r)}
 return result
}
function stats(r){const count=r.length,rated=sum(r,i=>+i.rated),good=sum(r,i=>+(i.rated&&i.good)),ok=sum(r,i=>+(i.sec<=store.limit)),sec=sum(r,i=>i.sec),solved=sum(r,i=>+i.solved);
return {count,ok,sec,rated,good,solved,rate:pct(ok,count),avg:count?sec/count:null,sat:pct(good,rated),resolution:pct(solved,count)}}
const metrics=()=>[['count','接待会话量','','#e9a11c','按会话去重，统计所选时段内已接待的会话。'],['rate',store.limit+' 秒首响达标率','%','#4a80eb','首响用时不超过 '+store.limit+' 秒的会话 ÷ 有首响记录的会话。'],['avg','平均首响时长','秒','#14a488','从客户首次提问到人工首次回复的平均用时，越短越好。'],['sat','客户满意度','%','#9070d9','满意评价数 ÷ 已评价会话数。未评价的会话不计入。']];
function series(r){let n=length()>1?length():11,b=Array.from({length:n},()=>[]);for(const i of r)b[length()>1?n-1-(i.d-startOffset())%n:i.h].push(i);return b.map(stats)}
function curve(ps){
 let d='M'+ps[0];for(let i=1;i<ps.length;i++){const [x,y]=ps[i-1],[a,b]=ps[i],w=(a-x)*.42;d+=' C'+(x+w)+','+y+' '+(a-w)+','+b+' '+a+','+b}return d}
function spark(arr,k,c){
 const min=Math.min(...arr),max=Math.max(...arr),ps=arr.map((v,i)=>[i*97/(arr.length-1)+1,36-30*(v-min)/Math.max(.001,max-min)]),d=curve(ps);
 return '<svg class="spark" viewBox="0 0 100 48" preserveAspectRatio="none"><defs><linearGradient id="g'+k+'" x2="0" y2="1"><stop stop-color="'+c+'" stop-opacity=".24"/><stop offset="1" stop-color="'+c+'" stop-opacity="0"/></linearGradient></defs><path d="'+d+' L98 47H1Z" fill="url(#g'+k+')"/><path d="'+d+'" stroke="'+c+'" fill="none" vector-effect="non-scaling-stroke" stroke-width="2"/></svg>'}
function counters(r,o){
 const a=stats(r),b=stats(o),s=series(r);
 return '<div class="metrics">'+metrics().map(([k,t,u,c],i)=>{
 const change=a[k]==null||!b[k]?null:(a[k]-b[k])*(k==='count'?100/b[k]:1),up=change>=0;
 const delta=change==null?'—':'<b class="'+((k==='avg'?!up:up)?'green':'red')+'">'+(Math.abs(change)<.05?'':ic(up?'ArrowUpRight':'ArrowDownRight',14))+Math.abs(change).toFixed(1)+(u==='%'?' 个百分点':u||'%')+'</b>';
 return doIt('metric:'+i,'<div class="label">'+t+ic('CircleHelp',15)+'</div><div class="num">'+disp(a[k],u).replace(u||'☂','<span class="unit">'+u+'</span>')+'</div><div class="delta">较'+since[period]+delta+'</div>'+spark(s.map(v=>v[k]||0),k,c),'metric','title="查看统计口径和明细"')
 }).join('')+'</div>'}
const cases=[
 ['充值问题等待过久','我充值成功了，为什么余额没有变？','尚未收到人工回复','先核对订单状态与到账记录，立即告知客户下一次回复时间。'],
 ['活动奖励漏发，客户给出差评','任务都完成了，客服一直让我等。','请您再等等。','确认奖励发放批次，主动回访并给出明确的下一步。'],
 ['疑似承诺未经核实的补偿','今晚能收到补偿吗？','补偿今晚一定会全部发到您的账号。','没有核对发放批次，不能承诺具体到账时间。可回复「我先为您核实发放进度，稍后向您反馈」。'],
 ['活动术语判定申诉','试练之塔怎么进？','您可以从试练之塔进入。','游戏内标准名称为「试炼之塔」。核对原始上下文，确认员工是否仅在引用客户原话。'],
 ['账号异常，等待人工接入','换了设备就登录不上，怎么找回？','尚未收到人工回复','请优先接入，确认登录方式。不得向客户索要验证码。'],
 ['重复咨询未解决','我已经找了两次客服，问题还是没有解决。','请重新提交工单。','调取上次工单，确认处理责任人和反馈时间，避免反复提交。'],
 ['未核对订单就要求重新付款','支付成功后道具一直没到账。','您可以再购买一次。','防止重复扣款，请先核对原订单、角色和服务器，再决定下一步。'],
 ['安抚用语判定申诉','又闪退了，我的比赛记录没了。','麻烦您提供对局时间。','核实前一条消息是否已表达理解，并补充异常发生的具体场景。']];
const types=[['响应超时','Timer','red','等待超过 3 分钟'],['差评回访','MessageSquareWarning','amber','尚未完成客户回访'],['风险复核','ShieldAlert','blue','需人工核实的质检线索'],['员工申诉','FileCheck2','violet','等待复查的质检结果']];
const jobs=[[0,2,11],[0,7,7],[0,4,4],[1,1,18],[1,4,26],[1,2,37],[1,6,56],[1,5,95],[2,0,24],[2,3,33],[2,1,49],[2,7,65],[2,2,72],[2,4,105],[2,6,122],[2,0,130],[3,3,42],[3,7,78],[2,0,183],[2,0,201],[2,0,249],[2,5,254],[2,7,301],[2,1,319],[1,0,64],[2,0,60],[0,0,136]].map(([k,a,m],i)=>{
 const [name,question,reply,tip]=cases[k+(i%2)*4],p=a%3===1?1:a%3===0?0:i%2;
 return {id:i,day:[20,21,22,23,26].includes(i)?[1,1,2,3,7][[20,21,22,23,26].indexOf(i)]:0,code:'CS-'+(10584-i),k,a,p,m,name,question,reply,tip,owner:i===24?me:i%3?8:null,status:i>=18&&i!==24&&i!==25?(i===18||i===19?'feedback':i===20?'read':'done'):k===3?'appeal':'new',note:i===18||i===19?'下次请先核实记录，再向玩家说明处理进度。':'',history:[]}
});
function all(){return jobs.map(j=>({...j,...store.records[j.id]}))}
const closed=j=>['done','read','dismissed'].includes(j.status);
const pending=j=>['new','appeal','doing'].includes(j.status);
const mine=j=>j.k<2?(j.owner===me||j.a===me&&j.owner===null):j.a===me&&j.status!=='new'&&j.status!=='doing';
const scope=()=>all().filter(j=>(!project||project-1===j.p)&&(!staff||mine(j)));
const needs=j=>staff?j.status==='feedback'||j.k<2&&pending(j):pending(j);
const currentType=j=>j.status==='appeal'?3:j.k;
function priorities(){
 let list=scope().filter(needs);
 return '<section class="card priorities"><div class="section-title"><h2>'+(staff?'我的待办':'待处理事项')+'</h2>'+doIt('go:todo','查看全部'+ic('ChevronRight',15),'link')+'</div>'+ (staff?[[0,types[0]],[1,types[1]],[2,['质检反馈','ClipboardCheck','blue','查看复核意见并确认']]]:types.map((t,i)=>[i,t])).map(([i,[t,n,c,sub]])=>{
 let items=list.filter(j=>staff&&i===2?j.status==='feedback':currentType(j)===i),max=Math.max(...items.map(j=>j.m));
 if(i===0&&items.length)sub='最长等待 '+max+' 分钟，需立即接入';
 return doIt('queue:'+i,mark(n,c)+'<div class="fill">'+t+'<small>'+sub+'</small></div><strong class="'+(items.length&&i===0?'red':'')+'">'+items.length+'</strong>'+ic('ChevronRight',16),'prio')}).join('')+'<small style="margin-top:10px">当前未结事项 · 不受日期筛选影响</small></section>'}
function trend(r,o){
 chartbox=[series(r),series(o)];return '<section class="card"><div class="section-title"><h2>服务趋势</h2>'+tabs('mode',[['0','接待量'],['1','首响达标率']],mode)+'</div><div class="legend"><span><i></i>'+periods[period]+'</span><span><i></i>'+since[period]+'</span></div><div id="plot" class="chart" role="img" aria-label="服务趋势对比图"></div></section>'}
function draw(){
 const el=$('#plot');if(!el||!chartbox)return;
 const w=el.clientWidth,h=el.clientHeight,l=mode?44:34,r=w-16,base=h-26,top=16;
 const key=mode?'rate':'count',a=chartbox.map(v=>v.map(i=>i[key]||0)),n=a[0].length;
 const max=mode?100:Math.max(4,Math.ceil(Math.max(...a.flat())/4/(length()>1?20:5))*(length()>1?80:20)),min=mode?Math.max(0,Math.floor((Math.min(...a.flat())-1)/20)*20):0;
 const x=i=>l+(r-l)*i/(n-1),y=v=>base-(base-top)*(v-min)/(max-min);
 const label=i=>length()>1?date(startOffset()+n-i-1):pad(i+8)+':00',val=(b,i)=>disp(chartbox[b][i][key],mode?'%':'');
 let s='<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="#ffba37" stop-opacity=".25"/><stop offset="1" stop-color="#ffba37" stop-opacity=".015"/></linearGradient></defs>';
 for(let j=0;j<5;j++){
 const v=min+(max-min)*j/4;
 s+='<path d="M'+l+' '+y(v)+'H'+r+'" stroke="#e4e8ef" stroke-dasharray="'+(j?'4 4':'0')+'"/><text x="'+(l-10)+'" y="'+(y(v)+4)+'" text-anchor="end" fill="#6a768a" font-size="12">'+v+(mode?'%':'')+'</text>'}
 const step=Math.ceil((n-1)/Math.max(3,Math.floor((w-36)/51)));
 for(let i=0;i<n;i++)if(i===n-1||(i%step===0&&n-1-i>=step*.69))s+='<text x="'+x(i)+'" y="'+(h-3)+'" text-anchor="middle" fill="#68758a" font-size="12">'+label(i)+'</text>';
 const path=a.map(ar=>curve(ar.map((v,i)=>[x(i),y(v)])));
 s+='<path d="'+path[0]+'L'+r+' '+base+'H'+l+'Z" fill="url(#area)"/><path d="'+path[1]+'" fill="none" stroke="#97a9c5" stroke-width="2.2" stroke-dasharray="5 5" stroke-linecap="round"/><path d="'+path[0]+'" fill="none" stroke="#efa21a" stroke-width="3" stroke-linecap="round"/>';
 s+=a[0].map((v,i)=>n>16&&i!==n-1?'':'<circle cx="'+x(i)+'" cy="'+y(v)+'" r="3.4" fill="#fff" stroke="#ed9e10" stroke-width="2"/>').join('');
 el.innerHTML=s+'<g id="cursor"></g></svg><div class="tip" hidden></div>';
 el.onpointermove=e=>{let i=Math.max(0,Math.min(n-1,Math.round((e.clientX-el.getBoundingClientRect().left-l)*(n-1)/(r-l))));const tip=el.lastElementChild;tip.hidden=false;tip.style.left=Math.max(0,Math.min(w-152,x(i)+(x(i)>w/2?-151:12)))+'px';tip.innerHTML='<b>'+label(i)+'</b><div>'+periods[period]+'<strong>'+val(0,i)+'</strong></div><div>'+since[period]+'<strong>'+val(1,i)+'</strong></div>';$('#cursor').innerHTML='<path d="M'+x(i)+' '+top+'V'+base+'" stroke="#ae8b4a" stroke-dasharray="3 3"/>'};
 el.onpointerleave=()=>{el.lastElementChild.hidden=true;$('#cursor').innerHTML=''}
}
function tabs(action,arr,on,cls='tabs'){return '<div class="'+cls+'">'+arr.map(([v,t])=>doIt(action+':'+v,t,String(on)===String(v)?'chosen':'','aria-pressed="'+(String(on)===String(v))+'"')).join('')+'</div>'}

const link=(a,t)=>doIt(a,t+ic('ChevronRight',15),'link');
function shellTable(title,head,content,extra='',note=''){
 return '<section class="card tablecard">'+(title?'<div class="section-title"><h2>'+title+'</h2>'+extra+'</div>':extra)+'<div class="scroll"><table><thead><tr>'+head.map(v=>'<th>'+v+'</th>').join('')+'</tr></thead><tbody>'+content+'</tbody></table></div>'+(content?'':empty('当前条件下暂无记录'))+(note?'<div class="footnote">'+note+'</div>':'')+'</section>'}
function line(cells,a){return '<tr '+(a?'data-do="'+a+'"':'')+'>'+cells.map(v=>'<td>'+v+'</td>').join('')+'</tr>'}
function teamData(r){return people.slice(0,8).map((name,i)=>({name,i,...stats(r.filter(s=>s.a===i)),open:scope().filter(j=>j.a===i&&pending(j)).length})).filter(v=>v.count).sort((a,b)=>(b[sort]-a[sort])*(desc?1:-1))}
function perf(r,full=false){
 const col=(k,t)=>doIt('sort:'+k,t+ic('ArrowDownUp',13),sort===k?'blue':'');
 const data=teamData(r),risks=data.filter(a=>a.rate<store.goal||a.sat!==null&&a.sat<store.score);
 const filtered=focusRisk?risks:data;
 return shellTable('坐席表现 <small>'+data.length+' 人</small>',['客服坐席',col('count','接待量'),col('rate','首响达标率'),col('avg','平均首响'),col('sat','满意度'),col('open','未结事项'),'操作'],filtered.map(a=>line([person(a.i),'<b>'+fmt(a.count)+'</b>','<span class="progress '+(a.rate<store.goal?'amber':'green')+'"><i style="width:'+a.rate+'%"></i></span><span class="'+(a.rate<store.goal?'amber':'')+'">'+disp(a.rate,'%')+'</span>',disp(a.avg,' 秒'),'<span class="'+(a.sat!=null&&a.sat<store.score?'amber':'')+'">'+disp(a.sat,'%')+'</span>',a.open?tag(a.open+' 项','amber'):'0',doIt('agent:'+a.i,'查看详情','act')],'agent:'+a.i)).join(''),'<div class="group">'+doIt('risk',focusRisk?'显示全部':'未达标 '+risks.length+' 人',focusRisk?'tag amber':'link','aria-pressed="'+focusRisk+'"')+'<i class="divider"></i>'+(full?doIt('export','导出表格','link'):link('go:team','全部坐席'))+'</div>','首响达标率目标 ≥ '+store.goal+'%　 ·　满意度目标 ≥ '+store.score+'%　 ·　橙色数字低于目标，点击坐席可查看样本量。')}
function bars(title,labels,nums,total,action='',clr='#f4b43b'){
 return '<section class="card"><div class="section-title"><h2>'+title+'</h2><small>共 '+fmt(total)+' 次</small></div>'+labels.map((n,i)=>'<div class="baritem"><div class="spread">'+(action?doIt(action+':'+i,esc(n)+ic('ChevronRight',14)):esc(n))+'<span><b>'+fmt(nums[i])+'</b>　<small>'+disp(pct(nums[i],total),'%')+'</small></span></div><div class="stripe"><i style="background:'+clr+';width:'+(pct(nums[i],total)||0)+'%"></i></div></div>').join('')+'</section>'}
function analysis(r,o){
 const channelStats=channels.map((n,i)=>stats(r.filter(s=>s.c===i))),time=r.filter(s=>s.sec>store.limit);
 const counts=Array.from({length:11},(_,h)=>stats(r.filter(s=>s.h===h))),peak=counts.reduce((a,b)=>a.count>=b.count?a:b);
 return counters(r,o)+'<div class="pair">'+trend(r,o)+'<section class="card"><h2>接待概况</h2>'+[['高峰时段',pad(counts.indexOf(peak)+8)+':00 – '+pad(counts.indexOf(peak)+9)+':00'],['高峰接待量',fmt(peak.count)+' 次'],['超时首响',fmt(time.length)+' 次'],['一次解决率',disp(stats(r).resolution,'%')],['评价覆盖率',disp(pct(stats(r).rated,r.length),'%')]].map(([a,b])=>'<div class="item"><span>'+a+'</span><strong>'+b+'</strong></div>').join('')+'</section></div>'+shellTable('渠道对比',['渠道','接待会话','首响达标率','平均首响','一次解决率','满意度','评价数'],channelStats.map((s,i)=>s.count?line([channels[i],fmt(s.count),disp(s.rate,'%'),disp(s.avg,' 秒'),disp(s.resolution,'%'),disp(s.sat,'%'),fmt(s.rated)]):'').join(''))+perf(r,true)}
function voice(r){
 const s=stats(r),bad=r.filter(i=>i.rated&&!i.good),ts=topics.map((t,i)=>stats(r.filter(s=>s.topic===i)));
 return '<div class="grid3">'+[['已评价会话',fmt(s.rated),'占接待会话 '+disp(pct(s.rated,s.count),'%')],['客户满意度',disp(s.sat,'%'),fmt(s.good)+' 条满意评价'],['不满意评价',fmt(bad.length),'需回访 '+scope().filter(j=>j.k===1&&pending(j)).length+' 项（当前）']].map(([t,n,h])=>'<div class="card"><div class="muted">'+t+'</div><div class="num">'+n+'</div><div class="help">'+h+'</div></div>').join('')+'</div><div class="grid2">'+bars('咨询主题',topics,ts.map(v=>v.count),r.length,'topic')+bars('不满意评价分布',topics,ts.map(v=>v.rated-v.good),bad.length,'topic','#ed8e70')+'</div>'+shellTable('问题分析',['咨询主题','接待量','一次解决率','评价数','满意度','不满意数','建议'],ts.map((s,i)=>line([topics[i],s.count,disp(s.resolution,'%'),s.rated,disp(s.sat,'%'),s.rated-s.good,doIt('topic:'+i,'查看建议','act')],'topic:'+i)).join(''),link('queue:1','查看回访'))}
const statusMap={new:['待处理','amber'],doing:['跟进中','blue'],feedback:['待员工确认','violet'],appeal:['申诉待复查','amber'],done:['已办结','green'],read:['员工已确认','green'],dismissed:['复核已撤销','gray']};
function badge(j){return tag(...statusMap[j.status])}
function time(j){return (j.day?date(j.day)+' ':'')+pad(Math.floor((1080-j.m)/60))+':'+pad((1080-j.m)%60)}
function listData(){
 const isQA=['quality','feedback'].includes(view);
 return scope().filter(j=>(!workRange||j.day>=workRange[0]&&j.day<=workRange[1])&&(!isQA||j.k>=2)&&(agent<0||j.a===agent)&&(kind==='all'||currentType(j)===+kind||staff&&kind==='2'&&j.status==='feedback')&&(!query||[j.code,j.name,people[j.a],projects[j.p],j.question].join(' ').toLowerCase().includes(query.toLowerCase())))}
function jobTable(compact=false){
 const jobs=listData(),f={open:j=>needs(j),all:j=>true,following:j=>!closed(j)&&!needs(j),closed,assigned:j=>j.owner===8&&needs(j)};
 const data=jobs.filter(f[tab]||f.all),total=data.length,limit=9;
 page=Math.min(page,Math.max(0,Math.ceil(total/limit)-1));
 const head=staff?['问题与编号','所属项目','状态','发生时间','操作']:['问题与编号','类型','客服坐席','负责人','状态','发生时间','操作'];
 const nav=tabs('tab',[['open',staff?'待我处理':'待处理'],...(!staff?[['assigned','我负责的']]:[]),['following',staff?'申诉中':'待员工确认'],['closed','已结项'],['all','全部']].map(([k,n])=>[k,n+' '+jobs.filter(f[k]).length]),tab);
 const toolbar='<div class="toolbar">'+nav+search('搜索问题、编号'+(staff?'':'、坐席'))+'</div>';
 const foot=total>limit?'<div class="spread"><span>共 '+total+' 条</span><div class="group">'+doIt('page:-1',ic('ChevronLeft',15),'iconbtn','aria-label="上一页" '+(!page?'disabled':''))+(page+1)+' / '+Math.ceil(total/limit)+doIt('page:1',ic('ChevronRight',15),'iconbtn','aria-label="下一页" '+((page+1)*limit>=total?'disabled':''))+'</div></div>':'';
 return shellTable('',head,data.slice(page*limit,page*limit+limit).map(j=>{
 const k=currentType(j),first='<div><b>'+esc(j.name)+'</b><br><small>'+j.code+(j.k===0&&!closed(j)?' · 等待 '+j.m+' 分钟':'')+'</small></div>';
 return line([first,...(staff?[projects[j.p]]:[tag(types[k][0],types[k][2]),person(j.a),j.owner===null?'未分配':people[j.owner]]),badge(j),time(j),doIt('case:'+j.id,needs(j)?(j.k>=2&&!staff?'复核':'处理'):'详情','act')],'case:'+j.id)
 }).join(''),toolbar,foot)}
function search(ph){return '<label class="search">'+ic('Search',17)+'<input type="search" id="search" autocomplete="off" placeholder="'+ph+'" value="'+esc(query)+'"></label>'}
function smallJobs(){
 let items=scope().filter(needs);
 return '<section class="card"><div class="section-title"><h2>需要我跟进</h2>'+link('go:todo','查看全部')+'</div><div class="simplelist">'+(items.length?items.map(j=>doIt('case:'+j.id,mark(types[j.k][1],types[j.k][2])+'<div class="fill"><b>'+j.name+'</b><small>'+projects[j.p]+' · '+time(j)+'</small></div>'+badge(j)+ic('ChevronRight',16))).join(''):empty('当前没有待办'))+'</div></section>'}
function team(r){return '<div class="grid3">'+teamData(r).map(a=>'<article class="card"><div class="agent-profile"><img class="avatar" alt="" src="'+faces[a.i]+'"><div class="fill"><h3>'+a.name+'</h3><small>'+projects.filter((p,i)=>r.some(s=>s.a===a.i&&s.p===i)).join(' / ')+'</small></div></div><div class="teamStats">'+[['接待量',a.count],['首响达标',disp(a.rate,'%')],['满意度',disp(a.sat,'%')]].map(([t,v])=>'<div><small>'+t+'</small><b>'+v+'</b></div>').join('')+'</div><div class="spread">'+(a.open?tag(a.open+' 项待处理','amber'):tag('暂无待办','green'))+link('agent:'+a.i,'查看详情')+'</div></article>').join('')+'</div>'}
const guides=[
['充值未到账','核对支付时间、订单编号、游戏角色与区服。请勿要求客户再次支付或发送完整支付信息。受理后明确告知下一次反馈时间。','您好，我先为您核对到账进度。请提供游戏角色编号和订单号，支付凭证中的隐私信息请遮挡。'],
['活动奖励','核实活动期限、参与资格、领取条件与发放批次。异常时留存任务完成截图并升级，不承诺未核实的奖励。','我会根据您的任务记录核对本次奖励。方便告诉我活动名称和完成时间吗？'],
['账号登录','先确认登录方式和客户端版本。核验身份只走官方流程，不能索取密码或验证码。','请从游戏登录页选择账号找回。我会陪您核对操作步骤，请不要向任何人发送密码或验证码。'],
['玩法咨询','确认具体版本和关卡，使用游戏内的标准名称，答复前核对最新开放条件。','请告诉我您当前的角色等级和所在关卡，我帮您确认解锁条件。'],
['道具异常','核实消耗记录、道具到期时间和使用场景。记录出现异常的时间和设备，提交查证后再答复补发结果。','我先为您核对背包变化，能告诉我大概的使用时间和道具名称吗？'],
['退款申请','按渠道区分处理入口。确认申请原因与订单状态，说明审核流程，不承诺审核结果。','我会帮您确认订单对应的申请渠道，并说明查询进度的方法。'],
['其他问题','总结客户诉求，确认已尝试的处理方法，提供责任人和下一次反馈节点。','我先确认一下问题发生的时间和画面，再为您跟进。']];
function library(){
 const is=view==='rules',items=is?rules.map(r=>[r.item,r.rule,r.details,r.cat]):[...store.extra,...guides],cats=is?['服务能力','红线','业务能力']:[];
 const result=items.map((r,i)=>({r,i})).filter(({r})=>(kind==='all'||r[3]===kind)&&r.join(' ').includes(query));
 return '<section class="card"><div class="subhead">'+(is?tabs('filter',[['all','全部标准'],...cats.map(c=>[c,c])],kind,'pills'):'<h2>处理指引和参考话术</h2>')+search('输入关键词搜索')+'</div><p class="muted">共 '+result.length+' 条'+(is?' · 线索经人工复核后才计入员工反馈':'')+'</p><div class="simplelist">'+(result.map(({r,i})=>doIt((is?'rule:':'guide:')+i,mark(is?'Scale':'BookOpen',is?'blue':'amber')+'<div class="fill"><h3>'+esc(r[0])+(is?'　'+tag(r[3]):'')+'</h3><div class="muted">'+esc(r[1])+'</div></div>'+ic('ChevronRight'))).join('')||empty('没有匹配内容'))+'</div></section>'}
function settings(){return '<section class="card formbox"><div class="section-title"><h2>服务目标</h2>'+tag('本机预览','amber')+'</div><div class="fields">'+[['limit','首响时限（秒）','从客户发起咨询到人工首次回复。',1,600],['goal','首响达标率目标（%）','低于该值的坐席会在团队总览标为橙色。',1,100],['score','满意度目标（%）','仅统计已评价会话，查看详情可核对评价样本。',1,100]].map(([k,t,h,min,max])=>'<label>'+t+'<input class="field" type="number" min="'+min+'" max="'+max+'" id="'+k+'" value="'+store[k]+'"><small>'+h+'</small></label>').join('')+'<div class="err" id="err"></div></div><div class="actionbar">'+doIt('saveSetting','保存目标','btn primary')+doIt('defaults','恢复默认目标','btn')+'</div><div class="split help">待办中心的响应超时表示当前排队超过 3 分钟，和已接待会话的首响时限分别统计。演示仅在页面中提示，不发送外部通知。</div></section><section class="card formbox"><div class="spread"><div><h3>演示数据</h3><div class="subline">重置本机跟进、质检和知识库改动。</div></div>'+doIt('reset','重置演示','btn')+'</div></section>'}
function render(){
 const menus=staff?[['个人工作',[ 'mine','todo','feedback']],['业务支持',['lab','kb','rules']]]:[['工作台',['home','todo']],['运营管理',['traffic','quality','voice','team']],['业务支持',['lab','kb','rules','settings']]];
 const pendingCount=scope().filter(needs).length;
 const aside='<aside class="sidebar">'+doIt('go:'+(staff?'mine':'home'),'<img src="'+logo+'" alt="">BOBO','brand')+menus.map(([t,arr])=>'<div class="sidegroup"><span>'+t+'</span>'+arr.map(k=>doIt('go:'+k,ic(navIcons[k],19)+names[k]+(k==='todo'&&pendingCount?'<b class="count">'+pendingCount+'</b>':''),view===k?'active':'')).join('')+'</div>').join('')+'<div class="mascot"></div></aside><div class="shade" data-do="menu"></div>';
 const header='<header class="topbar"><div class="flex">'+doIt('menu',ic('Menu',21),'iconbtn mobile','aria-label="展开菜单"')+'<h3>客服运营中心</h3><span class="sample">模拟数据</span></div><div class="group">'+(location.protocol==='file:'?'<small class="plain">离线版</small>':'<a class="plain" href="BOBO.html" download="BOBO.html" title="下载离线版" aria-label="下载离线版">'+ic('MonitorDown',17)+'<span>下载离线版</span></a>')+'<span class="divider"></span>'+sel('role',+staff,entries(who),'切换演示视角','UserRoundCog')+doIt('go:todo',ic('Bell',19)+(pendingCount?'<i class="dot"></i>':''),'iconbtn alert','aria-label="打开待办通知"')+person(staff?me:8)+'</div></header>';
 const work=['todo','quality','feedback'].includes(view),data=['home','traffic','voice','mine','team'].includes(view);
 let actions='',info='';
 if(data||work){
 actions+=sel('project',project,entries(groups),'项目','Folder');
 actions+=dateControl(work);
 if(view==='traffic')actions+=sel('channel',channel,[[-1,'全部渠道'],...entries(channels)],'渠道');
 if(data)actions+=doIt('export',ic('Download',16)+'<span class="optional">导出</span>','btn','aria-label="导出当前数据"');
 info=data?(length()===1?date(startOffset()):date(startOffset()+length()-1)+' – '+date(startOffset()))+' · 演示快照':workRange?'所选日期内的记录':'全部未结与历史记录';
 }
 if(work){
 actions+=sel('kind',kind,[['all','全部类型'],...types.map((t,k)=>[k,staff&&k===2?'质检反馈':t[0]]).filter(([i])=>(view==='todo'||i>=2)&&(!staff||i!==3||view==='feedback'))],'事项类型');
 if(!staff)actions+=sel('agent',agent,[[-1,'全部坐席'],...entries(people.slice(0,8))],'客服坐席');
 }
 if(view==='kb'&&!staff)actions=doIt('newGuide',ic('Plus',16)+'新增指引','btn primary');
 const heading='<div class="heading"><div class="flex"><h1>'+names[view]+'</h1>'+(info?'<span class="muted">'+info+'</span>':'')+'<span class="sample mobile">模拟数据</span></div><div class="group">'+actions+'</div></div>';
 chartbox=null;
 const r=rows(),o=rows(true);
 const content=view==='lab'?lab():work?jobTable():view==='traffic'?analysis(r,o):view==='team'?team(r):view==='voice'?voice(r):view==='settings'?settings():['rules','kb'].includes(view)?library():counters(r,o)+'<div class="pair">'+trend(r,o)+priorities()+'</div>'+(staff?smallJobs():perf(r));
 app.innerHTML=aside+'<div class="shell">'+header+'<main>'+heading+'<div class="stack">'+content+'</div></main></div>';
 draw();fillLab()
}
function go(v){workRange=null;focusRisk=false;view=v;tab=['todo','quality'].includes(v)?'open':'all';kind='all';query='';page=0;agent=-1;channel=-1;mode=0;document.body.classList.remove('menu');drawer.close();window.scrollTo(0,0)}

function panel(title,html){
 drawer.innerHTML='<div class="drawerhead spread"><h2>'+title+'</h2>'+doIt('close',ic('X',20),'iconbtn','aria-label="关闭"')+'</div><div class="drawerbody">'+html+'</div>';
 if(!drawer.open)drawer.showModal();drawer.scrollTop=0;
}
const block=(t,s)=>s?'<div class="block"><h3>'+esc(t)+'</h3><p>'+esc(s)+'</p></div>':'';
const quote=(t,s,g=false)=>'<div class="block"><h3>'+t+'</h3><div class="quote '+(g?'gold':'')+'">'+esc(s)+'</div></div>';
const kv=a=>'<div class="kv">'+a.map(([label,v])=>'<div><small>'+label+'</small><b>'+esc(v)+'</b></div>').join('')+'</div>';
const field=(t,id,ph)=>'<label>'+t+'<textarea maxlength="600" id="'+id+'" placeholder="'+ph+'"></textarea></label>';
const err='<div id="err" class="err" role="status"></div>';
function explain(i){
 const [k,t,u,c,h]=metrics()[i],a=stats(rows()),b=stats(rows(true));
 const detail=[['已接待会话',a.count+' 次'],['时限内首响',a.ok+' / '+a.count],['首响总时长',fmt(a.sec)+' 秒'],['满意 / 已评价',a.good+' / '+a.rated]][i];
 panel('指标详情','<h2>'+t+'</h2><p class="subline">'+(staff?people[me]:groups[project])+' · '+periods[period]+'</p><div class="num">'+disp(a[k],u)+'</div>'+quote('计算方式',h)+kv([detail,['统计会话',fmt(a.count)],['对比时段',since[period]],[since[period]+'数值',disp(b[k],u)]])+block('如何使用', ['接待会话量不代表独立客户数。结合高峰时段安排支援。','按时响应是速度指标。异常时应核查排队时长和当班人力。','少数极端超时会拉高平均值，请结合首响达标率判断。','评价覆盖率为 '+disp(pct(a.rated,a.count),'%')+'。样本较少时，优先查看客户原话。'][i])+(staff?'':doIt('go:'+(i===3?'voice':'traffic'),'查看明细','btn primary split')))}
function showAgent(i){
 if(staff)return;
 const a=stats(rows(false,i)),list=scope().filter(j=>j.a===i&&needs(j));
 panel('坐席详情',person(i)+'<p class="subline">'+groups[project]+' · '+periods[period]+'</p>'+kv([['接待量',a.count],['首响达标',disp(a.rate,'%')],['超时首响',a.count-a.ok+' 次'],['平均首响',disp(a.avg,' 秒')],['满意评价',a.good+' / '+a.rated],['满意度',disp(a.sat,'%')]])+quote('带教建议',a.rate<store.goal?'首响达标率低于 '+store.goal+'%，优先核查高峰并发量，安排同班支援。':a.sat<store.score?'抽查不满意评价。请先核对客户诉求与最终处理结果，再决定是否辅导。':'当前达到服务目标，建议抽查典型答复作为班组案例。',true)+'<div class="block"><h3>未结事项 · '+list.length+'</h3><div class="simplelist">'+(list.map(j=>doIt('case:'+j.id,'<div class="fill">'+j.name+'<small>'+j.code+'</small></div>'+badge(j)+ic('ChevronRight',16))).join('')||empty('没有未结事项'))+'</div></div>')
}
function showCase(i){
 const j=scope().find(x=>x.id===i);if(!j)return;
 selected=i;
 let action='',note='',assign='';
 if(needs(j)){
 if(!staff){
 assign='<label>跟进负责人'+sel('owner',j.owner??'none',[['none','未分配'],...entries(people)],'跟进负责人')+'</label>';
 action+=doIt('job:assign','保存分配','btn');
 }
 if(j.k<2){
 note='填写实际跟进结果';
 action+=doIt('job:finish',j.k===1?'完成回访':'标记已接入','btn primary');
 }else if(staff){
 note='如有异议，请说明申诉理由';
 action+=doIt('job:read','已知悉','btn primary')+doIt('job:appeal','提交申诉','btn');
 }else if(j.status==='appeal'){
 note='请填写复查依据';
 action+=doIt('job:accept','通过申诉','btn primary')+doIt('job:uphold','维持原判','btn');
 }else{
 note='填写复核意见或改进建议';
 action+=doIt('job:confirm','确认并反馈','btn primary')+doIt('job:dismiss','判为误报','btn');
 }}
 const reason=j.appeal||(j.k===3?'请复查上一条会话，我已引用客户原话并说明正确处理方式。':'');
 panel((staff?'我的记录':types[currentType(j)][0])+' · '+j.code,'<div class="spread"><h2>'+j.name+'</h2>'+badge(j)+'</div>'+kv([['所属项目',projects[j.p]],['来源渠道',channels[i%2]],['客服坐席',people[j.a]],['记录时间',(j.day?'':date()+' ')+time(j)]])+quote('客户原话',j.question)+quote('坐席回复',j.reply)+quote(j.k>1?'复核要点':'跟进建议',j.tip,true)+block('已有记录',j.note)+block('员工申诉',reason)+(j.history.length?'<div class="block"><h3>跟进记录</h3>'+j.history.map(t=>'<div class="line">'+esc(t)+'</div>').join('')+'</div>':'')+(action?'<div class="fields split">'+assign+field(j.k<2?'跟进结果':staff?'申诉说明':'复核意见','note',note)+err+'</div><div class="actionbar">'+action+'</div>':'')+'<p class="help split">仅更新本机演示记录，不会联系客户或发送通知。</p>')
}
function updateJob(op){
 const j=scope().find(x=>x.id===selected);if(!j||!needs(j))return;
 let note=$('#note').value.trim(),owner=staff?j.owner:$('#owner').value==='none'?null:+$('#owner').value;
 if(op==='assign'&&owner===null)return $('#err').textContent='请先选一位跟进负责人';
 if(!['assign','read'].includes(op)&&!note)return $('#err').textContent='请先填写处理说明，方便后续追踪。';
 const [state,msg]={assign:[j.k<2?'doing':j.status,'已分配给'+people[owner]],finish:['done','跟进已完成'],read:['read','反馈已确认'],confirm:['feedback','已反馈给'+people[j.a]],dismiss:['dismissed','误报已撤销'],appeal:['appeal','申诉已提交'],accept:['dismissed','申诉已通过'],uphold:['done','已复查，维持原判']}[op];
 const patch={status:state,owner:op==='appeal'?8:owner??(staff?me:8),history:[...j.history,(staff?people[me]:'张小博')+' · '+msg+(note?'　'+note:'')]};
 if(op==='appeal')patch.appeal=note;
 if(op==='confirm'||op==='finish')patch.note=note;
 store.records[j.id]={...store.records[j.id],...patch};save();drawer.close();render();toast(msg+(persistent?'':' · 仅本次有效'))
}
function exportReport(){
 let r=rows(),csv;
 if(view==='voice')csv=[['问题','会话量','满意数','评价数','满意度','一次解决率'],...topics.map((name,i)=>{const a=stats(r.filter(s=>s.topic===i));return [name,a.count,a.good,a.rated,disp(a.sat,'%'),disp(a.resolution,'%')]})];
 else csv=[['坐席','接待量','首响达标数','首响时限(秒)','达标率','平均首响(秒)','评价数','满意度','一次解决率'],...teamData(r).map(a=>[a.name,a.count,a.ok,store.limit,disp(a.rate,'%'),disp(a.avg,' 秒'),a.rated,disp(a.sat,'%'),disp(a.resolution,'%')])];
 const start=iso(startOffset()+length()-1),end=iso(startOffset());
 csv=csv.map(row=>[start,end,groups[project],view==='traffic'&&channel>=0?channels[channel]:'全部渠道',...row]);
 csv[0].splice(0,4,'开始日期','结束日期','项目','渠道');
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+csv.map(row=>row.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));a.download='BOBO-'+names[view]+'-'+groups[project]+'-'+start+'_'+end+'-模拟.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function dispatch(cmd){
 let [op,key]=cmd.split(':'),i=+key;
 switch(op){
 case 'example':example=i;break;
 case 'checkDraft':return checkLab();
 case 'fix':{const r=lastIssues[i];if(r?.replacement&&r.evidence)$('#draft').value=$('#draft').value.replace(r.evidence,r.replacement);return checkLab()}
 case 'menu':document.body.classList.toggle('menu');return;
 case 'close':drawer.close();return;
 case 'calendar':return chooseDate(!!i);
 case 'quick':case 'dtype':return dayAction(op,key);
 case 'shift':{let work=['quality','todo','feedback'].includes(view);const next=(work?workRange[0]:startOffset())+i;if(next>=0)selectWindow([next,next],work);return}
 case 'go':go(key);break;
 case 'queue':go('todo');kind=key;break;
 case 'tab':tab=key;page=0;break;
 case 'mode':mode=i;break;
 case 'risk':focusRisk=!focusRisk;break;
 case 'sort':desc=sort===key?!desc:true;sort=key;break;
 case 'page':page+=i;break;
 case 'filter':kind=key;break;
 case 'case':return showCase(i);
 case 'job':return updateJob(key);
 case 'metric':return explain(i);
 case 'agent':return showAgent(i);
 case 'export':return exportReport();
 case 'topic':{
 const a=stats(rows().filter(r=>r.topic===i));
 return panel('咨询主题','<h2>'+topics[i]+'</h2>'+kv([['接待量',a.count],['不满意',a.rated-a.good],['一次解决率',disp(a.resolution,'%')],['评价数',a.rated]])+block('主管跟进建议',guides[i][1])+quote('参考话术',guides[i][2],true)) }
 case 'rule':{const r=rules[i];return panel('质检标准',tag(r.cat,'blue')+'<h2 class="block">'+esc(r.item)+'</h2>'+block('判定规则',r.rule)+block('详细说明',r.details)+block('示例',r.example)+block('等级',r.level)+block('豁免',r.exemption))}
 case 'guide':{const g=[...store.extra,...guides][i];return panel('服务指引','<h2>'+esc(g[0])+'</h2>'+block('处理步骤',g[1])+quote('参考话术',g[2],true))}
 case 'newGuide':return panel('新增服务指引','<div class="fields"><label>问题名称<input class="field" maxlength="40" id="title"></label>'+field('处理步骤','guideBody','填写核实流程和注意事项')+field('参考话术','example','不包含真实客户信息')+err+doIt('add','保存到本机','btn primary')+'</div>');
 case 'add':{const item=['title','guideBody','example'].map(k=>$('#'+k).value.trim());if(!item.every(Boolean))return $('#err').textContent='请填写所有内容';store.extra.unshift(item);save();drawer.close();query='';toast('指引已添加');break}
 case 'saveSetting':{const keys=['limit','goal','score'];if(keys.some(k=>!$('#'+k).value||!$('#'+k).checkValidity()))return $('#err').textContent='首响时限为 1–600 秒，百分比为 1–100，请填写整数。';keys.forEach(k=>store[k]=+$('#'+k).value);save();toast('已更新目标与统计');break}
 case 'defaults':Object.assign(store,{goal:90,score:95,limit:60});save();toast('已恢复默认目标');break;
 case 'reset':return panel('重置演示','<p>将清除本机的任务操作、服务目标和新增知识指引。确认恢复为初始演示数据？</p><div class="actionbar">'+doIt('resetYes','重置','btn primary')+doIt('close','取消','btn')+'</div>');
 case 'resetYes':store=structuredClone(init);save();drawer.close();toast('演示已重置');break;
 default:return
 }
 render()
}
const examples=[
 ['术语错写','试炼之塔从哪里进？','您可以从试练之塔进入。'],
 ['违规承诺','还能申请额外优惠吗？','这个可以给您返利。'],
 ['缺少安抚','你们这个处理让我很失望。','我们会继续核实。'],
 ['外部链接','我在哪里查进度？','请打开 https://example.com/help 查看。'],
 ['正常答复','道具还没有到账。','您好，我先为您核实订单状态。']
];
const engine=new QAEngine.QAEngine(QA_CONFIG,standard);
let example=0,site='qiyu',lastIssues=[];
function lab(){
 return '<div class="pair lab"><section class="card"><div class="section-title"><h2>发送前检查</h2>'+sel('site',site,[['qiyu','七鱼'],['ud','UDesk']],'模拟平台')+'</div>'+tabs('example',examples.map(([t],i)=>[i,t]),example,'pills')+'<div class="fields block">'+field('客户消息','clientMsg','使用虚构的客户问题')+field('客服草稿','draft','输入一条想测试的回复')+'</div><div class="actionbar block">'+doIt('checkDraft',ic('ClipboardCheck',17)+'重新检查','btn primary')+doIt('example:'+example,'还原示例','btn')+'</div><div class="subline">采用插件本地规则，不发送消息、不上传文本，离开页面即清空。</div></section><section class="card"><div class="section-title"><h2>检查结果</h2>'+tag('本地规则','blue')+'</div><div id="issues" aria-live="polite"></div></section></div><section class="card"><div class="section-title"><h2>浏览器插件 <small>0.9.2 测试版</small></h2>'+(staff?'':(location.protocol==='file:'?'<small>测试包请从在线预览下载</small>':'<a class="btn" href="BOBO-Plugin-0.9.2.zip" download>'+ic('Download',16)+'下载联调包</a>'))+'</div><div class="grid3"><div><h3>页面采集</h3><p class="help">仅支持指定的七鱼与 UDesk 工作台。网页试用无法检测浏览器是否已安装插件。</p></div><div><h3>等待提醒</h3><p class="help">首响 60 秒、后续 180 秒，提前 15 秒提醒，等待 10 分钟提示升级。与统计目标分开设置。</p></div><div><h3>断线补传</h3><p class="help">侧栏显示中台连接和待传数量。质检与接待指标分别缓存，单队列 100 条，最长 30 分钟，关闭浏览器后清除。</p></div></div><div class="notice block">'+ic('Info')+'本页只试用规则。联调包用于本机测试，需 Python 3.11+ 和允许加载扩展的浏览器。未通过真实坐席验收，请勿用于生产或输入真实客户信息。</div></section>'
}
function checkLab(){
 const text=$('#draft').value.trim(),msg=$('#clientMsg').value.trim();
 const node=$('#issues');if(!text){node.innerHTML=empty('请填写客服草稿');return}
 const result=engine.analyze({text,platform:site,game:'auto',previousMessages:msg?[{role:'customer',text:msg}]:[],previousReplies:[],manualState:{}});
 lastIssues=result.issues||[];
 node.innerHTML=(lastIssues.length?'<div class="notice">'+ic('TriangleAlert')+'发现 '+lastIssues.length+' 项，请人工核对后再发送。</div>':empty('未命中本地规则，仍需人工核实'))+lastIssues.map((r,i)=>'<div class="block"><h3>'+tag(r.level+' 类',r.level==='A'?'red':'amber')+'　'+esc(r.name)+'</h3><p>'+esc(r.message||r.category)+'</p>'+(r.evidence?'<div class="subline">命中「'+esc(r.evidence)+'」</div>':'')+(r.replacement&&r.evidence&&text.includes(r.evidence)?doIt('fix:'+i,'替换为「'+esc(r.replacement)+'」','btn split'):'')+'</div>').join('');
}
function fillLab(){if(view!=='lab')return;$('#draft').value=examples[example][2];$('#clientMsg').value=examples[example][1];checkLab()}

document.addEventListener('click',e=>{let el=e.target.closest('[data-do]');if(el&&!el.disabled)dispatch(el.dataset.do)});
drawer.addEventListener('click',e=>{if(e.target===drawer&&e.clientX<drawer.getBoundingClientRect().left)drawer.close()});
app.addEventListener('change',e=>{
 let v=e.target.value;
 switch(e.target.id){
 case 'site':site=v;return checkLab();
 case 'role':staff=v==='1';project=period=0;go(staff?'mine':'home');break;
 case 'project':focusRisk=false;project=+v;agent=-1;break;

 case 'channel':focusRisk=false;channel=+v;break;
 case 'agent':agent=+v;break;
 case 'kind':kind=v;break;
 default:return
 }page=0;render()
});
app.addEventListener('input',e=>{if(['clientMsg','draft'].includes(e.target.id)&&!e.isComposing)checkLab();if(e.target.id==='search'&&!e.isComposing){query=e.target.value;page=0;const pos=e.target.selectionStart;render();const s=$('#search');s.focus({preventScroll:true});s.setSelectionRange(pos,pos)}});
app.addEventListener('compositionend',e=>{if(e.target.id==='search')e.target.dispatchEvent(new Event('input',{bubbles:true}))});
window.addEventListener('resize',draw);
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.body.classList.remove('menu')});
render()
