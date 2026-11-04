// Shared state machine for the browser and terminal sandboxes. No delivery API.
export function resolveCandidate(catalog, value) {
  const key = x => String(x ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
  return Object.keys(catalog).find(id => key(id) === key(value) || key(catalog[id].title) === key(value)) ?? null;
}
export function configFor(catalog, id, plan = null) {
  if (!catalog[id]) throw new Error(`Unknown demo ${id}`);
  return {...catalog[id], ...(resolveCandidate(catalog, plan?.selected_candidate) === id ? plan.prototype_settings : {})};
}
export class Demo {
  constructor(id, config, invoices, preferences = {}) {
    this.id = id;
    this.config = config;
    this.invoices = structuredClone(invoices);
    this.preferences = {use: 1, reducedMotion: false, audio: false, ...preferences};
    this.started = null;
    this.ack = null;
    this.left = false;
    this.cancelled = false;
    this.receipt = null;
  }
  duration() {
    const c = this.config;
    let d = this.preferences.use >= (c.repeat_after ?? Infinity) ? (c.repeat_duration_ms ?? c.duration_ms) : c.duration_ms;
    if (c.motion === 'none') return 0;
    if (this.preferences.reducedMotion) {
      if (c.reduced_motion === 'instant') return 0;
      if (c.reduced_motion === 'fade') return Math.min(160, d);
    }
    return Math.max(0, d);
  }
  trigger(now = 0) {
    if (this.started !== null || (this.id === 'batch-delivery' && !this.invoices.length)) return false;
    this.started = now;
    return true;
  }
  acknowledge(now = 600) {
    if (this.started === null || this.ack !== null) return;
    this.ack = now;
    if (this.id === 'batch-delivery') {
      this.receipt = {id: 'LOCAL-RECEIPT', count: this.invoices.length,
        invoice_ids: this.invoices.map(x => x.id), clients: this.invoices.map(x => x.client), status: 'sent'};
    }
  }
  frame(now) {
    const complete = this.ack !== null;
    const elapsed = complete ? Math.max(0, now - this.ack) : 0;
    const duration = this.duration();
    const moving = complete && elapsed < duration && !this.cancelled;
    const progress = moving ? elapsed / duration : 1;
    const sound = complete && (this.config.sound === 'always' || (this.config.sound === 'opt-in' && this.preferences.audio));
    const titles = {'daily-filter': 'Overdue invoices', 'business-anniversary': 'Another year in business', 'settings-tone': 'Preferences saved'};
    const text = complete ? (this.receipt ? `${this.receipt.count} invoices sent. Receipt available in Activity.` : titles[this.id]) : (this.started !== null ? 'Working…' : this.config.action);
    return {
      phase: this.left ? 'next-client' : complete ? 'complete' : this.started !== null ? 'pending' : 'idle',
      text, receipt: this.receipt, announcement: complete ? text : '', ariaLive: 'polite',
      nextEnabled: complete && (this.config.next_policy === 'allow' || !moving),
      moving, progress, duration, visual: this.preferences.reducedMotion && this.config.reduced_motion === 'fade' ? 'fade' : this.config.motion,
      decoration: complete ? this.config.decoration : 'none', sound,
      connection: this.receipt ? {from: this.receipt.invoice_ids, to: this.receipt.id} : null
    };
  }
  next(now) {
    if (!this.frame(now).nextEnabled) return false;
    this.left = true;
    if (this.config.yield_on_next) this.cancelled = true;
    return true;
  }
}
