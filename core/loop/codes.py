"""What a Godot run's log ends with (core/loop/rbench.py at loop-harness 614ef9e, ADR-0083):
a last line ``NP_EXIT <code>``, 124 when the run was stopped at its time limit."""

END = "NP_EXIT"
TIMED_OUT = 124
