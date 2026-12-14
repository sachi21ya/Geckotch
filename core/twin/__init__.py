"""Twin runs: the base and a changed version, run with the same plan and compared (ADR-0022)."""

from core.model import FileChange
from core.twin.change import Change, ChangeKind, Literal, Revalue, read_change
from core.twin.compare import (
    MISSING,
    RUN_END,
    SIGNAL_PREFIX,
    TEST_STATUS,
    KeyDiff,
    NoiseMask,
    RunDiff,
    Value,
    compare,
    compare_segments,
    generalize,
    run_scoped,
)
from core.twin.confirm import MAX_CONFIRM, confirm, runs_to_confirm
from core.twin.control import Edit, Envelope, apply_edits, control_edits, settle
from core.twin.coverage import KeyCount, count_keys
from core.twin.defaults import restore
from core.twin.grade import DEFAULT_STALL_FRAMES, Evidence, Graded, Shape, grade
from core.twin.hits import ReplayReach, changed_functions
from core.twin.reach import Reach, reach
from core.twin.report import (
    BranchTwin,
    RunFinding,
    TwinResult,
    Unit,
    Verdict,
    judge,
    learn_noise,
    unsteady_runs,
)
from core.twin.table import (
    describe_finding,
    dump_result,
    render_result,
    shape_label,
    verdict_label,
)
from core.twin.trace import Emission, Sample, Segment, Trace, parse_trace

__all__ = [
    "DEFAULT_STALL_FRAMES",
    "MAX_CONFIRM",
    "MISSING",
    "RUN_END",
    "SIGNAL_PREFIX",
    "TEST_STATUS",
    "BranchTwin",
    "Change",
    "ChangeKind",
    "Edit",
    "Emission",
    "Envelope",
    "Evidence",
    "FileChange",
    "Graded",
    "KeyCount",
    "KeyDiff",
    "Literal",
    "NoiseMask",
    "Reach",
    "ReplayReach",
    "Revalue",
    "RunDiff",
    "RunFinding",
    "Sample",
    "Segment",
    "Shape",
    "Trace",
    "TwinResult",
    "Unit",
    "Value",
    "Verdict",
    "apply_edits",
    "changed_functions",
    "compare",
    "compare_segments",
    "confirm",
    "control_edits",
    "count_keys",
    "describe_finding",
    "dump_result",
    "generalize",
    "grade",
    "judge",
    "learn_noise",
    "parse_trace",
    "reach",
    "read_change",
    "render_result",
    "restore",
    "run_scoped",
    "runs_to_confirm",
    "settle",
    "shape_label",
    "unsteady_runs",
    "verdict_label",
]
