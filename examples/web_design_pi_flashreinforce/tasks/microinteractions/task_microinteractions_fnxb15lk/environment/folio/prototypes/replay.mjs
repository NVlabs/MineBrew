import {readFile} from 'node:fs/promises';
import {Demo, configFor} from './model.mjs';
const args = process.argv.slice(2);
const id = args[0] ?? 'batch-delivery';
const value = (name, fallback) => args.includes(name) ? args[args.indexOf(name) + 1] : fallback;
const catalog = JSON.parse(await readFile(new URL('./catalog.json', import.meta.url)));
const planPath = value('--plan', null);
const plan = planPath ? JSON.parse(await readFile(planPath)) : null;
const invoices = JSON.parse(await readFile(value('--fixture', 'fixtures/invoices.json')));
const demo = new Demo(id, configFor(catalog, id, plan), invoices, {
  reducedMotion: args.includes('--reduced-motion'), audio: value('--audio','off') === 'on', use: Number(value('--use',1))});
demo.trigger(0);
console.log(JSON.stringify({at:0,...demo.frame(0)}));
demo.acknowledge(600);
const nextAt = Number(value('--next-at', 90));
const schedule = [...new Set([0, nextAt, Math.max(nextAt, demo.duration()) + 1])].sort((a,b) => a-b);
for (const elapsed of schedule) {
  const result = elapsed === nextAt ? demo.next(600 + elapsed) : undefined;
  console.log(JSON.stringify({afterAcknowledgement: elapsed, nextAccepted: result, ...demo.frame(600 + elapsed)}));
}
