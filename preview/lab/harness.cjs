const fs=require('fs'),vm=require('vm'),path=require('path'),read=f=>fs.readFileSync(path.join(process.argv[2],f),'utf8')
const data={},storage={get:async k=>({[k]:structuredClone(data[k])}),set:async obj=>Object.assign(data,structuredClone(obj))};
const empty={addListener:()=>{}};
let received;
const context=vm.createContext({console,setTimeout,clearTimeout,AbortController,AbortSignal,URL,URLSearchParams,fetch:async(url,...opts)=>{
 if(new URL(url).origin!=='http://127.0.0.1:8767')throw Error('No network');
 return fetch(String(url).replace('http://127.0.0.1:8767',process.argv[3]),...opts)
},chrome:{storage:{local:storage,session:storage},runtime:{onInstalled:empty,onStartup:empty,onMessage:{addListener:f=>received=f}},alarms:{onAlarm:empty,get:async()=>true},tabs:{onUpdated:empty,onActivated:empty,query:async()=>[]}},
importScripts(...files){for(const f of files)vm.runInContext(read(f),context,{filename:f})}})
vm.runInContext(read('background.js'),context)
const rl=require('readline').createInterface({input:process.stdin})
rl.on('line',line=>new Promise(resolve=>received(JSON.parse(line),{},resolve)).then(res=>console.log(JSON.stringify(res))))
