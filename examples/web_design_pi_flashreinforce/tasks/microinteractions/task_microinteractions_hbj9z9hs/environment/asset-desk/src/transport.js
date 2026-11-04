// Local equivalent of the desktop bridge. Accepted restore requests survive disconnects.
export function createTransport(onRestore, record) {
  let online = true;
  const pending = new Map();
  function deliver(id) { onRestore(id); record({kind:'restore-delivered', id}); }
  return {
    restore(id) {
      record({kind:'restore-request', id});
      if (online) { deliver(id); return Promise.resolve({accepted:true, queued:false}); }
      pending.set(id, true); record({kind:'restore-queued', id});
      return Promise.resolve({accepted:true, queued:true});
    },
    setOnline(value) {
      online = !!value; record({kind:'connection', online});
      if (online) { for (const id of pending.keys()) deliver(id); pending.clear(); }
    },
    snapshot() { return {online, pending:[...pending.keys()]}; }
  };
}
