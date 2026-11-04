from copy import deepcopy
from datetime import datetime, timedelta


class PreferenceStore:
    def __init__(self, values, origin):
        self.values = deepcopy(values)
        self.origin = datetime.fromisoformat(origin.replace('Z', '+00:00'))

    def patch(self, changes):
        for key, value in changes.items():
            if isinstance(value, dict):
                self.values.setdefault(key, {}).update(value)
            else:
                self.values[key] = value

    def context(self, minute, category):
        p = self.values
        reasons = []
        if p.get('global_mute'):
            reasons.append('global_mute')
        if p.get('category_mute', {}).get(category):
            reasons.append('category_mute')
        q = p.get('quiet_hours', {})
        if q.get('enabled'):
            clock = (self.origin + timedelta(minutes=minute)).strftime('%H:%M')
            start, end = q['start'], q['end']
            inside = start <= clock < end if start < end else clock >= start or clock < end
            if inside:
                reasons.append('quiet_hours')
        return reasons

    def resume(self, minute, category):
        self.patch({'global_mute': False, 'category_mute': {category: False},
                    'quiet_hours': {'enabled': False}})
