"""What a Godot run's log ends with (core/loop/rbench.py at loop-harness 614ef9e, ADR-0083):
a last line ``NP_EXIT <code>``, 124 when the run was stopped at its time limit."""

END = "NP_EXIT"
TIMED_OUT = 124
# Lines a Unity run's log carries before its end (ADR-0161 addendum 17): the run crashed
# natively before any test started and was run once more; and it crashed so the second time too
RETRIED = "NP_RETRIED"
CRASHED = "NP_CRASHED"
