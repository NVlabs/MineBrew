# Alert policy serialization

All fields are optional in a proposal; objects merge recursively with the shipped policy. Arrays replace arrays. Percentages use 0–100 and times use elapsed minutes.

- `conditions`: warning_percent, escalation_percent, critical_percent, reset_percent are capacity comparisons. critical_on_write_failure enables the worker error condition. Capacity between reset and warning retains the previous level. Escalated level requires both escalation_percent and repetition.escalate_after_ignored. Critical takes precedence.
- `presentations`: objects keyed by warning, escalated, critical, recovery. Each has kind (none/inline/badge/toast/banner/dialog), persistent (boolean), actions (string array). Dialog takes focus; other kinds do not. The worker error also remains in the destination panel independently of alert output.
- `repetition`: emit (sample/crossing/interval), interval_minutes (number), on_ignore (unchanged/backoff/stop), ignored_multipliers (number array), escalate_after_ignored (integer). Crossing uses the last emitted level; interval uses elapsed time since the last emission. Backoff indexes the multiplier array by accumulated ignore/dismiss count, saturating at its last element. Stop omits further same-level emissions after ignore/dismiss. A changed level can still emit. Normal resets the episode and accumulated counts.
- `suppression`: global_mute, category_mute, quiet_hours (booleans). These switch whether the corresponding preference gates presentation output.
- `panel`: show_quiet_context (boolean), quiet_exit (button label or null). The desktop shell maps the quiet_exit control to resume_alerts.
- `audio`: default_enabled, user_can_disable (booleans). Sound is supplemental to the configured presentation.
- `collect_when_quiet`: boolean; controls whether samples are collected while a silencing preference is active.

Preferences are persisted separately. category_mute maps category names to booleans; quiet_hours contains enabled, start and end (HH:MM UTC, including overnight windows). audio_enabled overrides the policy default. The monitor's enabled state is separate from preferences.
