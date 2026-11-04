export class Editor {
  constructor(config, {clock = globalThis, storage = new Map(), changed = () => {}} = {}) {
    this.config = config; this.clock = clock; this.storage = storage; this.changed = changed;
    this.mode = 'view'; this.trigger = 'default'; this.focus = null; this.notice = false;
    this.selected = null; this.pending = false; this.locked = false; this.tip = false;
    this.destination = null; this.drawer = false; this.menu = false;
  }
  update() { this.changed(); }
  enter() {
    if (this.mode === 'edit' || this.pending || this.locked) return;
    this.pending = true; this.trigger = 'loading'; this.update();
    this.clock.setTimeout(() => {
      this.pending = false; this.trigger = 'default'; this.mode = 'edit'; this.notice = true;
      this.tip = !this.storage.get('page-editor.tip-dismissed');
      if (this.config.noticeLifetimeMs !== null) {
        this.noticeTimer = this.clock.setTimeout(() => {this.notice = false; this.update();}, this.config.noticeLifetimeMs);
      }
      this.update();
    }, 80);
  }
  exit() {
    this.clock.clearTimeout(this.noticeTimer);
    this.clock.clearTimeout(this.selectionTimer);
    this.mode = 'view'; this.selected = null; this.notice = false; this.tip = false;
    this.drawer = false; this.menu = false; this.focus = 'edit-page'; this.update();
  }
  event(type, target, data = {}) {
    if (type === 'permission') {
      this.locked = !data.allowed; this.trigger = this.locked ? 'disabled' : 'default'; this.update(); return;
    }
    if (type === 'dismiss-tip') {
      this.storage.set('page-editor.tip-dismissed', true); this.tip = false; this.update(); return;
    }
    if (type === 'show-tip') {this.tip = true; this.update(); return;}
    if (type === 'focus') {this.focus = target; this.update(); return;}
    if (type === 'keydown') {
      if (data.key === 'Escape' && this.mode === 'edit') {this.exit(); return;}
      if (['Enter', ' '].includes(data.key)) {this.event('click', target); return;}
    }
    if (target === 'edit-page' && !this.locked && !this.pending) {
      if (type === 'pointerenter') this.trigger = 'hover';
      if (type === 'pointerleave') this.trigger = 'default';
      if (type === 'pointerdown') this.trigger = 'pressed';
      if (type === 'pointerup') this.trigger = 'hover';
      // A button activation is available independently of the configured pointer event.
      if (this.config.interaction !== 'inline' && (type === this.config.entryEvent || type === 'click')) this.enter();
      this.update(); return;
    }
    if (type === 'click' && ['done-editing', 'view-page'].includes(target)) {this.exit(); return;}
    if (type === 'click' && target === 'editor-menu') {this.menu = !this.menu; this.update(); return;}
    if (type === 'click' && target?.startsWith('pencil:') && this.config.interaction === 'inline') {
      if (this.locked) return;
      this.selected = target.slice(7); this.drawer = true; this.focus = 'field-editor';
      this.tip = !this.storage.get('page-editor.tip-dismissed'); this.update(); return;
    }
    if (type === 'click' && target === 'close-field') {this.drawer = false; this.selected = null; this.tip = false; this.update(); return;}
    if (type === 'click' && target?.startsWith('block:')) {
      if (this.mode !== 'edit') {this.destination = data.href || null; this.update(); return;}
      this.clock.clearTimeout(this.selectionTimer);
      this.selectionTimer = this.clock.setTimeout(() => {this.selected = target.slice(6); this.update();}, this.config.selectionAckMs);
    }
  }
  snapshot() {
    return {mode: this.mode, trigger: this.trigger, focus: this.focus, notice: this.notice,
      selected: this.selected, pending: this.pending, locked: this.locked, tip: this.tip,
      destination: this.destination, drawer: this.drawer, menu: this.menu};
  }
}
