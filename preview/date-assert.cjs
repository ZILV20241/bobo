let vm=require('vm'),fs=require('fs'),assert=require('assert');
let code=fs.readFileSync('app.js','utf8').split('const examples=')[0].split('document.addEventListener(\'click\'')[0];
let ctx=vm.createContext({assert,console,structuredClone,document:{querySelector(){return {}}}});
vm.runInContext(code+`
for(period=0;period<3;period++){
 for(staff of [true,false]){
 project=0;let s=stats(rows());let n=0;
 for(project=1;project<=2;project++){
 let v=stats(rows());assert(v.good<=v.rated&&v.rated<=v.count&&v.ok<=v.count);n+=v.count;
 assert.equal(sum(series(rows()),a=>a.count),v.count);
 assert.equal(sum(series(rows(true)),a=>a.count),rows(true).length);
 if(staff)assert(rows().every(i=>i.a===0));
 }
 assert.equal(n,s.count);
 }
}
project=0;period=0;staff=false;
console.log('60s',stats(rows()).rate);store.limit=30;
console.log('30s',stats(rows()).rate);
for(let j of scope())assert(rows().some(r=>r.a===j.a&&r.p===j.p));
staff=false;project=0;period=3;
for (const rng of [[5,5],[55,59],[180,211],[745,760]]){custom=rng;const a=rows(),b=rows(true);assert(a.every(i=>i.d>=rng[0]&&i.d<=rng[1]));assert(b.every(i=>i.d>rng[1]));assert.equal(stats(a).count,sum(series(a),i=>i.count));assert.equal(stats(b).count,sum(series(b),i=>i.count));assert.equal(indexOfDay(iso(rng[1])),rng[1])}
console.log('dashboard invariant checks passed')`,ctx)
