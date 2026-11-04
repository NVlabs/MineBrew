// The session player and browser share the same scheduling interface.
export class SessionClock {
  constructor() { this.now = 0; this.tasks = []; this.next = 0; }
  setTimeout(fn, delay) {
    const id = ++this.next;
    this.tasks.push({id, at: this.now + Math.max(0, Number(delay)), fn});
    return id;
  }
  clearTimeout(id) { this.tasks = this.tasks.filter(t => t.id !== id); }
  advance(ms) {
    const end = this.now + ms;
    while (true) {
      this.tasks.sort((a,b) => a.at - b.at || a.id - b.id);
      if (!this.tasks.length || this.tasks[0].at > end) break;
      const task = this.tasks.shift(); this.now = task.at; task.fn();
    }
    this.now = end;
  }
}
