import {readFileSync as read,writeFileSync as write} from "node:fs";
import {createAvatar} from '@dicebear/core';
import * as style from '@dicebear/personas';
import {createRequire} from 'module';
const l=createRequire(import.meta.url)('lucide');
const raw=f=>read(f,'utf8'), asset=(f,m)=>'data:image/'+m+';base64,'+read(f).toString('base64');
const rules=Object.entries(JSON.parse(raw('../platform/config/qa_rubrics/boke.json')).sheets).flatMap(([cat,v])=>v.rules.map(({section,item,level,rule,details,example,exemption})=>({cat,section,item,level,rule,details,example,exemption})));
const faces=['long','shortCombover','bobCut','curlyBun','sideShave','curlyHighTop','pigtails','curly','shortCombover'].map((hair,i)=>createAvatar(style,{seed:'bobo'+i,backgroundColor:[['ffe2bc','c8dafb','ffd4d7','d7ccff','b4ded7','d3e7fc','f7d0bc','fde7bb','ffe1a6'][i]],hair:[hair],hairColor:[i%2?'2e3141':'49322c'],skinColor:['ffd3ab'],eyes:[i===8||i===4?'glasses':'open'],body:['rounded'],facialHairProbability:0,mouth:['smile'],clothingColor:[['a35241','55689b','1e7b7c','755877'][i%4]]}).toDataUri());
const icons={};
for(let n of 'LayoutDashboard Inbox Headset Users ClipboardCheck CircleCheck ChartNoAxesCombined MessagesSquare BookOpen SlidersHorizontal Settings2 PanelsTopLeft CalendarDays ChevronDown Download Bell ChevronRight ChevronLeft CircleHelp CircleAlert Timer Clock3 MessageSquareWarning ShieldAlert FileCheck2 UserRoundCheck Check X Search ArrowUpRight ArrowDownRight ArrowRight Menu Ellipsis Filter Send ListChecks Info RefreshCw Folder CheckCheck CircleX PanelLeft ClipboardList MessageCircle Headphones BadgeCheck UserRound ArrowDownUp Star TrendingUp TriangleAlert FileText ListFilter Flag CornerDownRight NotebookText History Gauge Target Mail CheckCircle2 Save RotateCcw CheckSquare Settings UserRoundCog MonitorDown Scale ChartPie ChartSpline CircleDashed Megaphone CalendarClock Plus UserRoundPlus Dot Pencil PhoneCall'.split(' ')){
 if(!l[n]){console.log('missing',n);continue}
 icons[n]=l[n][2].map(([el,a])=>'<'+el+' '+Object.entries(a).filter(([k])=>k!='key').map(([k,v])=>k+'="'+v+'"').join(' ')+'/>').join('');
}
const logo=asset('../platform/web/duck.svg','svg+xml'),art=asset('../platform/web/track.webp','webp');
const extension='../extension/';
const plugin=raw(extension+'data/qa-config.js')+'\n'+raw(extension+'shared/qa-engine.js')+'\nconst standard='+JSON.stringify(JSON.parse(raw('../platform/config/qa_rubrics/boke.json')))+';\n';
const h='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BOBO · 客服运营中心</title><link rel="icon" href="'+logo+'"><style>'+raw('ui.css').replace('ART',art)+'</style></head><body><div id="app"></div><dialog id="drawer"></dialog><div id="toast" role="status"></div><script>'+plugin.replaceAll('</script','<\\/script')+'const {logo,icons,faces,rules}='+JSON.stringify({logo,icons,faces,rules}).replaceAll('</','<\\/')+';\n'+raw('app.js')+'</script><!-- Personas by Draftbit, https://personas.draftbit.com/ via DiceBear, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ (customized). '+raw('node_modules/lucide/LICENSE').replaceAll('--','—')+' --></body></html>';
write('BOBO.html',h);
