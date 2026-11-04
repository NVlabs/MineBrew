from html import escape


class MonitorPanel:
    def render(self, frame):
        state = frame['trigger']
        labels = {'monitoring': ('●', 'Monitoring', 'Stop monitoring'),
                  'pending': ('◌', 'Connecting to destination…', 'Start monitoring'),
                  'disabled': ('○', 'Monitoring disabled', 'Start monitoring')}
        icon, label, action = labels[state]
        quiet = ''
        if frame['quiet_context']:
            quiet = '<aside>Alerts quiet: ' + escape(', '.join(frame['quiet_context']))
            if frame['quiet_exit']:
                quiet += '<button data-action="resume_alerts">' + escape(frame['quiet_exit']) + '</button>'
            quiet += '</aside>'
        error = frame['error']
        failure = '' if not error else '<section role="alert"><strong>' + escape(error['message']) + '</strong>' + ''.join('<button>' + escape(a) + '</button>' for a in error['actions']) + '</section>'
        alert_html = ''
        for a in frame['alerts']:
            role = 'role="dialog" aria-modal="true"' if a['kind'] == 'dialog' else 'role="status"'
            alert_html += '<section ' + role + '>' + escape(a['level'].title() + ' — destination storage') + ''.join('<button>' + escape(x) + '</button>' for x in a['actions']) + '</section>'
        return ('<!doctype html><html><meta charset="utf-8"><title>Harbor Backup</title>'
                '<style>body{font:16px system-ui;max-width:680px;margin:40px auto}button{min-height:32px;margin:8px}section,aside{padding:16px;background:#edf2f7;margin:12px 0}.pending{border:2px dashed #526}.disabled{opacity:.6}button:focus-visible{outline:3px solid #06c}</style>'
                '<h1>Harbor Backup</h1><h2>Destination</h2><button class="' + state + '" aria-pressed="' + str(state == 'monitoring').lower() + '">' + icon + ' ' + action + '</button><p role="status">' + label + '</p>'
                '<p>Storage used: ' + str(frame['used_percent']) + '%</p>' + quiet + failure + alert_html + '</html>')
