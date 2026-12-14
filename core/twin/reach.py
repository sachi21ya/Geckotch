"""Where the base's runs went, and whether the play reached anything (ADR-0049).

A game whose runs never get out of a loading screen or a menu shows no difference in any
branch, and "nothing found" then says nothing about the change. The report says which
scenes the runs were in, and warns when the runs, each with other inputs, came out all
but the same: the inputs did not reach anything the change could touch.

The scene alone does not tell: a starter kit boots straight into the level, and its runs
never change scene either. What tells is the spread. In the v2 and v3 records, runs with
different inputs differ on 15 to 1700 keys in a game that is played, and on 0 or 1 in a
game that stays in its loading screen (snl: one signal of an autoload).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from core.twin.compare import NoiseMask, compare
from core.twin.trace import Trace

SCENE_KEY = "scene"  # what the observer writes the current scene as
IDLE_KEYS = 2  # at most this many keys apart, beyond the noise: the inputs reached nothing
SHOWN_FINDINGS = 3  # what the watchers saw in the base, most first, when the runs are idle


@dataclass(frozen=True)
class Reach:
    runs: int  # runs looked at
    left_start: int  # runs that were in more than one scene
    scenes: tuple[tuple[str, int], ...] = ()  # each scene and how many runs were in it
    spread: int = 0  # the most keys another run differs from the first on, beyond noise
    # What the watchers saw in the base's runs, and in how many runs: when the play
    # reached nothing, the game's own errors (a load that failed) often say why.
    findings: tuple[tuple[str, int], ...] = ()

    @property
    def idle(self) -> bool:
        """The runs came out all but the same, whatever was pressed."""
        return self.runs > 1 and bool(self.scenes) and self.spread <= IDLE_KEYS


def reach(
    runs: Mapping[str, Trace],
    noise: NoiseMask | None = None,
    findings: Mapping[str, str] | None = None,
) -> Reach:
    """The scenes of ``runs``, in the order they were first seen, and their spread.

    ``findings``: run -> what a watcher saw in it.
    """
    mask = noise or NoiseMask()
    counts: dict[str, int] = {}
    left = 0
    names = sorted(runs)
    for run in names:
        seen = scenes_of(runs[run])
        left += len(seen) > 1
        for scene in seen:
            counts[scene] = counts.get(scene, 0) + 1
    spread = 0
    if names:
        first = names[0]
        for run in names[1:]:
            keys = {
                d.key
                for d in compare(runs[first], runs[run]).keys
                if not (mask.covers(first, d.key) or mask.covers(run, d.key))
            }
            spread = max(spread, len(keys))
    common = Counter((findings or {}).values()).most_common(SHOWN_FINDINGS)
    return Reach(len(runs), left, tuple(counts.items()), spread, tuple(common))


def scenes_of(trace: Trace) -> list[str]:
    """Each scene ``trace`` was in, once, in order."""
    out: list[str] = []
    for sample in trace.samples:
        scene = sample.changed.get(SCENE_KEY)
        if isinstance(scene, str) and scene not in out:
            out.append(scene)
    return out
