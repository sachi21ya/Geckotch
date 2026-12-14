"""The report of ``nightplay bisect run`` (ADR-0067, ADR-0068): counts and names, never the
content of a change (the bugs' diffs are not for reading, redteam-14)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from apps.cli.run import ExitCode
from core.bisect.search import Bisection
from core.i18n import Msg, t

if TYPE_CHECKING:
    from apps.cli.bisect_run import Run

_STOPS = {
    "tip_clean": Msg.BISECT_STOP_TIP_CLEAN,
    "base_fails": Msg.BISECT_STOP_BASE_FAILS,
    "unplayable": Msg.BISECT_STOP_UNPLAYABLE,
}


def write_report(
    chain_file: Path, chain: Mapping[str, object], run: Run, echo: Callable[[str], None]
) -> int:
    order = [str(name) for name in chain["order"]]  # type: ignore[attr-defined]
    lines = [t(Msg.BISECT_TITLE, bug=chain["bug"], seed=chain["seed"]), ""]
    lines += [f"{i}. {name}" for i, name in enumerate(order, start=1)]
    lines.append("")
    oracle = run.oracle
    data: dict[str, object] = {
        "chain": dict(chain),
        "explore": {
            "repro": run.repro,
            "stop": run.explore.stop.value if run.explore and run.explore.stop else None,
        },
        "scenarios_tried": run.tried,
        "oracle": {
            "kind": oracle.kind if oracle else None,
            "scenario": oracle.scenario if oracle else None,
        },
        "found": None,
        "found_name": None,
    }
    if run.broken is not None:
        lines.append(t(Msg.BISECT_EXPLORE_BROKEN, detail=run.broken))
        data["explore_broken"] = run.broken
    else:
        if not run.repro:
            lines.append(t(Msg.BISECT_NO_REPRO))
        if run.explore is not None and run.explore is not run.result:
            lines += _steps(run.explore, order, run.seconds)
        for tried in run.tried:
            lines.append(t(Msg.BISECT_SCENARIO_TRIED, **{k: str(v) for k, v in tried.items()}))
        if oracle is None:
            lines.append(t(Msg.BISECT_NO_ORACLE))
        else:
            kind = (
                t(Msg.BISECT_ORACLE_EXPLORE)
                if oracle.kind == "explore"
                else t(Msg.BISECT_ORACLE_SCENARIO, scenario=oracle.scenario)
            )
            lines.append(t(Msg.BISECT_ORACLE, kind=kind))
        if run.result is not None:
            lines += _steps(run.result, order, run.seconds)
            found = run.result.found
            data.update(
                {
                    "steps": [[s.index, s.reproduced] for s in run.result.steps],
                    "found": found,
                    "found_name": order[found - 1] if found else None,
                    "stop": run.result.stop.value if run.result.stop else None,
                }
            )
    if run.reach is not None:
        reach = run.reach
        lines.append(
            t(Msg.BISECT_LINES, changed=reach.changed, marked=reach.marked, passed=reach.passed)
        )
        data["lines"] = {"changed": reach.changed, "marked": reach.marked, "passed": reach.passed}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    table = chain_file.parent / f"bisect-{stamp}.md"
    table.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    table.with_suffix(".json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    return ExitCode.OK


def _steps(result: Bisection, order: Sequence[str], seconds: Mapping[int, float]) -> list[str]:
    lines = [
        t(
            Msg.BISECT_STEP_LINE,
            index=step.index,
            name=order[step.index - 1] if step.index else t(Msg.BISECT_BASE),
            answer=answer_text(step.reproduced),
            seconds=str(round(seconds.get(step.index, 0.0))),
        )
        for step in result.steps
    ]
    if result.found is not None:
        lines.append(t(Msg.BISECT_FOUND, index=result.found, name=order[result.found - 1]))
    elif result.stop is not None:
        lines.append(t(Msg.BISECT_STOPPED, why=t(_STOPS[result.stop.value])))
    return lines


def answer_text(answer: bool | None) -> str:
    if answer is None:
        return t(Msg.BISECT_UNPLAYABLE)
    return t(Msg.BISECT_SHOWS) if answer else t(Msg.BISECT_CLEAN)
