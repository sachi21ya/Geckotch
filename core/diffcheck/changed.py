"""The change as D's writer was given it in the measured sets (s3cprep.py, ibd-make.sh).

There, changed.md was a neutral sentence and ``git diff <before> <after>`` with its ``index``
lines taken out, in a fenced block (s3cprep.py, the trial sets': the diff kept its last
newline, so a blank line comes before the closing fence; the Ironbound demo's ibd-make.sh
dropped it, and is not what was measured). The sentence and the fence are the template's
(apps/cli/templates/diff-changed.md); the diff's part is made here."""

from __future__ import annotations

INDEX = "index "


def diff_body(diff: str) -> str:
    """The diff less its index lines, as s3cprep.py joined it (its end kept)."""
    return "\n".join(line for line in diff.split("\n") if not line.startswith(INDEX))
