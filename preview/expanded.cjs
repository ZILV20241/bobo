const {JSDOM,VirtualConsole}=require('jsdom'),fs=require('fs'),assert=require('node:assert');
let html=fs.readFileSync('BOBO.html','utf8')
assert(html.includes('BOBO · 客服运营中心'));
let err=[];const vc=new VirtualConsole().on('jsdomError',e=>{err.push(e.message);console.log(e.message.slice(0,180),e.detail?.stack?.slice(0,250))});
const boot=url=>new JSDOM(html,{url,runScripts:'dangerously',virtualConsole:vc,beforeParse(w){w.structuredClone=structuredClone;w.scrollTo=()=>{};w.HTMLDialogElement.prototype.showModal=function(){this.open=true};w.HTMLDialogElement.prototype.close=function(){this.open=false};Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{get:()=>650});Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>230})}}).window
const w=boot('https://example.org/'),$=s=>w.document.querySelector(s),txt=s=>$(s)?.textContent,c=k=>{let b=$('[data-do="'+k+'"]');assert(b,k);b.click();assert(!err.length)},sel=(id,val)=>{let o=$('#'+id);o.value=val;o.dispatchEvent(new w.Event('change',{bubbles:true}))}
console.log(txt('main')?.slice(0,330))
assert(!txt('#app').includes('甲方'))
function check(){assert(!/NaN|Infinity|undefined/.test($('#app').innerHTML));assert(!txt('main').includes('甲方'))}
check()
for(const v of ['home','todo','traffic','quality','voice','team','kb','rules','settings']){c('go:'+v);check();console.log(v,txt('main').slice(0,64))}
c('go:home');const n=txt('.num');c('mode:1');c('metric:1');c('close');sel('project',1);assert.notEqual(n,txt('.num'));c('calendar:0');c('quick:month');check();c('agent:0');c('close');sel('project',0);c('calendar:0');c('quick:today');
c('queue:0');c('case:0');sel('owner',8);c('job:assign');assert(txt('main').includes('跟进中'));c('case:0');$('#note').value='已跟进';c('job:finish');assert(!txt('main').includes('CS-10584'));
c('go:quality');sel('agent',0);c('case:8');$('#note').value='重新核实';c('job:confirm');
sel('role',1);check();assert(!txt('#app').includes('张小博'));assert(!txt('#app').includes('陈晨'));c('go:feedback');c('case:8');$('#note').value='请复查';c('job:appeal');assert(txt('main').includes('申诉待复查'));sel('role',0);c('queue:3');c('case:8');$('#note').value='通过';c('job:accept');
c('go:settings');$('#goal').value=98;c('saveSetting');c('go:home');assert(txt('main').includes('98%'));c('go:kb');c('newGuide');$('#title').value='示例';$('#guideBody').value='测试';$('#example').value='参考回复';c('add');c('guide:0');assert(txt('dialog').includes('参考回复'));c('close');c('go:rules');c('rule:1');c('close');c('go:settings');c('reset');c('resetYes');assert(!err.length);
function actDate(f,t){
 c('calendar:0');if(t)c('dtype:0');
 $('#startDay').value=f;
 if(t)$('#endDay').value=t;
 c('applyRange')
}
c('go:home');actDate('2022-02-14');assert(txt('.heading').includes('2022-02-14'));let saved=txt('.num');c('shift:1');assert(txt('.heading').includes('2022-02-13'));c('shift:-1');assert.equal(txt('.num'),saved);
actDate('2023-12-30','2024-01-02');assert(txt('.heading').includes('2023-12-30 至 2024-01-02'));assert(txt('#plot').includes('12/30'));assert(txt('#plot').includes('01/02'));check();
c('go:traffic');check();sel('channel',1);check();c('go:mine'.replace('mine','home'));actDate('2024-02-29','2024-02-21');assert(txt('#err').includes('不能早于'));c('close');
c('calendar:0');c('quick:today');c('go:todo');c('calendar:1');c('quick:last');c('tab:closed');assert(txt('table').includes('CS-'));c('calendar:1');c('quick:any');
c('go:lab');console.log(txt('#issues'));c('fix:0');assert($('#draft').value.includes('试炼之塔'));c('example:1');assert(txt('#issues').includes('返利'));c('example:2');assert(txt('#issues').includes('安抚'));c('example:3');assert(txt('#issues').includes('链接'));sel('site','ud');assert(!txt('#issues').includes('链接'));c('example:4');console.log(txt('#issues'));sel('role',1);c('go:lab');assert(!$('#app [href$=".zip"]'));sel('role',0);assert(!err.length);
console.log('date and extension tests passed')
