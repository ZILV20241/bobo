// Session storage survives MV3 worker suspension, but clears at browser exit.
// Never persist chats to disk or replay against a different deployment.
function createReportOutbox(storage, post, endpoint, now = Date.now) {
  const key = "qaPendingReports";
  let writes = Promise.resolve();
  const active = new Map();
  function update(change) {
    const task = writes.then(async () => {
      const rows = (await storage.get(key))[key] || [];
      const valid = rows.filter(row => row.endpoint === endpoint && now() - row.at < 1800000);
      const next = change(valid);
      await storage.set({[key]: next});
      return next;
    });
    writes = task.catch(() => {});
    return task;
  }
  async function send(row) {
    const id = row.payload.client_event_id;
    if (active.has(id)) return active.get(id);
    const task = (async () => {
      let result;
      try {
        result = await post(row.path, row.payload, 5000);
      } catch (err) {
        if (!err.status || err.status >= 500 || [408,429].includes(err.status)) {
          return {ok:false, queued:true};
        }
        result = {ok:false, error:err.message};
      }
      await update(rows => rows.filter(r => r.payload.client_event_id !== id));
      return result;
    })().finally(() => active.delete(id));
    active.set(id, task);
    return task;
  }
  return {
    async submit(path, payload) {
      const row = {endpoint, path, payload, at:now()};
      const rows = await update(list => {
        if (list.some(r => r.payload.client_event_id === payload.client_event_id)) return list;
        if (list.length >= 100) throw new Error("暂存队列已满");
        return list.concat(row);
      });
      return send(rows.find(r => r.payload.client_event_id === payload.client_event_id));
    },
    async retry() {
      const rows = await update(list => list);
      for (const row of rows.slice(0,20)) {
        if ((await send(row))?.queued) break;
      }
    },
    async count() { return (await update(list => list)).length; },
  };
}
