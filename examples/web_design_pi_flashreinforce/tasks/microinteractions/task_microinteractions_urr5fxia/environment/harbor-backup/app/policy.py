from copy import deepcopy
from .preferences import PreferenceStore


def merge(base, patch):
    result = deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = merge(result[k], v)
        else:
            result[k] = deepcopy(v)
    return result


class DiskMonitor:
    def __init__(self, config, prefs, origin):
        self.config = deepcopy(config)
        self.prefs = PreferenceStore(prefs, origin)
        self.enabled = True
        self.trigger_state = 'monitoring'
        self.capacity = None
        self.level = 'normal'
        self.last_emitted_level = 'normal'
        self.last_emitted = None
        self.ignored = 0
        self.history = []
        self.alerts = []
        self.error = None
        self.recovered = False

    def process(self, e):
        t, kind = e['t'], e['kind']
        self.recovered = False
        if kind == 'preferences':
            self.prefs.patch(e['values'])
        elif kind == 'resume_alerts':
            self.prefs.resume(t, e.get('category', 'storage'))
        elif kind == 'monitor':
            self.trigger_state = e['state']
            self.enabled = e['state'] == 'monitoring'
        elif kind in ('ignore', 'dismiss'):
            if self.alerts:
                self.ignored += 1
            if kind == 'dismiss':
                self.alerts = [a for a in self.alerts if a['persistent']]
        elif kind == 'acknowledge':
            self.alerts.clear()
        elif kind == 'sample' and self.enabled:
            self.sample(e)
        return self.snapshot(t, e.get('category', 'storage'))

    def sample(self, e):
        c, r = self.config['conditions'], self.config['repetition']
        t, category = e['t'], e.get('category', 'storage')
        reasons = self.prefs.context(t, category)
        if reasons and not self.config.get('collect_when_quiet', True):
            return
        self.capacity = e['used_percent']
        self.history.append({'t': t, 'used_percent': self.capacity})
        before = self.level
        if self.capacity >= c['critical_percent'] or (e.get('write_failed') and c['critical_on_write_failure']):
            self.level = 'critical'
        elif self.capacity >= c['warning_percent']:
            self.level = ('escalated' if self.capacity >= c['escalation_percent']
                          and self.ignored >= r['escalate_after_ignored'] else 'warning')
        elif self.capacity <= c['reset_percent']:
            self.level = 'normal'
        # Values between reset and warning keep the previous level.
        if self.level == 'critical':
            self.error = {'message': 'Backup paused: destination has no writable space.',
                          'persistent': True, 'actions': ['Free space', 'Change destination', 'Retry backup']}
        elif self.level == 'normal':
            self.error = None
        if self.level == 'normal':
            if before != 'normal':
                self.recovered = True
                self.alerts.clear()
                self.emit(t, 'recovery', category, reasons)
            self.ignored = 0
            self.last_emitted = None
            self.last_emitted_level = 'normal'
            return
        changed = self.level != self.last_emitted_level
        interval = max(0, r['interval_minutes'])
        if self.ignored and r['on_ignore'] == 'backoff':
            factors = r['ignored_multipliers'] or [1]
            interval *= factors[min(self.ignored, len(factors) - 1)]
        same = self.last_emitted is not None and not changed
        if same and self.ignored and r['on_ignore'] == 'stop':
            return
        if same and r['emit'] == 'crossing':
            return
        if same and r['emit'] == 'interval' and t - self.last_emitted < interval:
            return
        self.emit(t, self.level, category, reasons)

    def emit(self, t, level, category, reasons):
        gates = self.config['suppression']
        if any(gates.get(reason, False) for reason in reasons):
            return
        p = self.config['presentations'][level]
        if p['kind'] == 'none':
            return
        audio = self.prefs.values.get('audio_enabled', self.config['audio']['default_enabled'])
        if not self.config['audio']['user_can_disable']:
            audio = self.config['audio']['default_enabled']
        a = {'t': t, 'level': level, 'kind': p['kind'], 'persistent': p['persistent'],
             'actions': p['actions'], 'category': category, 'audio': bool(audio)}
        # One output record per presentation; the panel keeps only the current one.
        self.alerts = [a]
        self.output.append(a)
        if level != 'recovery':
            self.last_emitted, self.last_emitted_level = t, level

    def snapshot(self, t, category='storage'):
        context = self.prefs.context(t, category)
        visible = self.config['panel']['show_quiet_context'] and bool(context)
        return {'t': t, 'trigger': self.trigger_state, 'used_percent': self.capacity,
                'level': self.level, 'history_count': len(self.history),
                'quiet_context': context if visible else [],
                'quiet_exit': self.config['panel']['quiet_exit'] if visible else None,
                'alerts': deepcopy(self.alerts), 'error': deepcopy(self.error),
                'recovered': self.recovered, 'visual_response_ms': 12}

    def run(self, events):
        self.output = []
        frames = [self.process(e) for e in events]
        return {'frames': frames, 'presentations': self.output, 'samples': self.history}
