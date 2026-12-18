const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const create = vm.runInNewContext(fs.readFileSync(require.resolve("../shared/outbox.js"),"utf8") + "\ncreateReportOutbox");
function store() {
  const memory = {};
  return { async get(){ return structuredClone(memory); }, async set(x){ Object.assign(memory,x); } };
}
test("连接中断后按原 ID 补传且不重复", async () => {
  const storage = store();
  const offline = create(storage, async () => { throw new Error("offline"); }, "local");
  const event = {client_event_id:"s1"};
  await Promise.all([offline.submit("/sent",event), offline.submit("/sent",event)]);
  assert.equal(await offline.count(),1);
  const sent = [];
  const online = create(storage, async (path,payload) => sent.push([path,payload.client_event_id]), "local");
  await online.retry();
  await online.retry();
  assert.deepEqual(sent,[["/sent","s1"]]);
  assert.equal(await online.count(),0);
});
test("过期、跨部署及非法请求不补传",async () => {
  const storage = store();
  let now=0;
  const box = create(storage,async path => {throw Object.assign(new Error(),{status:path === "/invalid" ? 400 : 503});},"one",()=>now);
  const item = {client_event_id:"q1"};
  await box.submit("/invalid",item);
  assert.equal(await box.count(),0);
  await box.submit("/draft",item);
  now=1800001;
  assert.equal(await box.count(),0);
  await box.submit("/draft",item);
  const other = create(storage,async () => assert.fail(),"two",()=>now);
  assert.equal(await other.count(),0);
});
