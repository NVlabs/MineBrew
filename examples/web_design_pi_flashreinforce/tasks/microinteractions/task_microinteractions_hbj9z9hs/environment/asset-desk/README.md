# Asset Desk

A desktop campaign asset library. Run `npm start`, then open http://localhost:4173. No build step or remote service is required. The same shell is used in a narrow window.

Select assets and use the bottom selection toolbar to move them to trash. The Trash tab displays those assets. Preview uses the dialog overlay. The connection button exercises the local desktop bridge's disconnected state.

The bridge and asset model live in `src/transport.js` and `src/library.js`. `src/notifications.js` exports `notify(event)`; `src/app.js` connects the asset notice stream to it. Shared notification styling is in `src/notifications.css`.

For local reproduction, `window.assetApp` exposes `trash(ids)`, `setOnline(boolean)`, `state()`, and `emit(event)`. `state()` returns assets, the application event journal and transport state. Events use `{type, key, message, action?}`; type is `info`, `success`, `warning`, `error`, or `undo`. `key` identifies the operation category. An optional action is `{label, run}`; run returns a Promise with `{accepted, queued}` for bridge restores. The bridge accepts offline restores and delivers them at reconnect. The journal records incoming events and transport activity independently of presentation.

Examples in the browser console:

```js
assetApp.emit({type:'info', key:'catalog', message:'Catalog refreshed'});
assetApp.emit({type:'warning', key:'quota', message:'Local cache is nearly full'});
assetApp.emit({type:'error', key:'sync', message:'Sync failed. Check the connection and retry.', action:{label:'Retry', run:async()=>({accepted:true})}});
assetApp.emit({type:'success', key:'tag', message:'Tag updated'});
assetApp.trash(['dawn']);
assetApp.setOnline(false);
assetApp.setOnline(true);
```
