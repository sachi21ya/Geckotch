"""``nightplay diff --twice`` (ADR-0147): the two tries' reports put together.

Each try is a whole D in ``<when>/try-<n>/`` (apps/cli/diff.py). Their verdicts become one in
core/diffcheck/twice.py only. The report beside them is the report of the try whose answer the
verdict is, with every try, the tries that told a change, and the sum of the writers' cost and
minutes; its table adds a part on the tries. Every word is from the i18n resources.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from apps.cli.diff_judge import writer_name
from apps.cli.diff_report import render, verdict
from core.diffcheck.model import DiffReport, TryModel
from core.diffcheck.twice import combine
from core.i18n import Msg, t

TRIES = 2


def run_twice(
    place: Path,
    run: Callable[[Path], int],
    *,
    echo: Callable[[str], None],
) -> int:
    """The tries one after the other in ``place/try-<n>``. A first try that ends without a report
    (git, Godot, the ref) ends it with its code, as once does; a later one is shown as failed and
    the tries that answered give the verdict."""
    tries: list[tuple[int, Path, int]] = []
    for number in range(1, TRIES + 1):
        echo(t(Msg.DIFF_TRY, number=number))
        one = place / f"try-{number}"
        code = run(one)
        if number == 1 and not (one / "report.json").is_file():
            return code
        tries.append((number, one, code))
    return combine_tries(place, tries, echo=echo)


def told(numbers: list[int]) -> str:
    """Which tries told a change, as the report and diff_result say it."""
    if not numbers:
        return t(Msg.DIFF_TWICE_NONE)
    return t(Msg.DIFF_TWICE_NOTIFIED, which=t(Msg.DIFF_WHY_JOIN).join(map(str, numbers)))


def try_line(entry: TryModel, place: Path) -> str:
    """One try, as the report and diff_result say it: its answer, or how it ended without one."""
    if entry.verdict is None or entry.report is None:
        folder = place / f"try-{entry.number}"
        return t(Msg.DIFF_TWICE_TRY_FAILED, number=entry.number, code=entry.exit_code,
                 path=str(folder))  # fmt: skip
    return t(Msg.DIFF_TWICE_TRY, number=entry.number, verdict=entry.verdict, path=entry.report)


def combine_tries(
    place: Path,
    tries: list[tuple[int, Path, int]],
    *,
    echo: Callable[[str], None],
) -> int:
    reports: dict[int, DiffReport] = {}
    for number, one, _ in tries:
        if (one / "report.json").is_file():
            text = (one / "report.json").read_text(encoding="utf-8")
            reports[number] = DiffReport.model_validate_json(text)
    answer, notified = combine([reports[n].verdict if n in reports else None for n, _, _ in tries])
    chosen = next(n for n, _, _ in tries if n in reports and reports[n].verdict == answer)
    entries = [TryModel(number=n, verdict=reports[n].verdict if n in reports else None,
                        report=str(one / "report.md") if n in reports else None,
                        cost_usd=reports[n].cost_usd if n in reports else None, exit_code=code)
               for n, one, code in tries]  # fmt: skip
    costs = [report.cost_usd for report in reports.values()]
    total = None if None in costs else round(sum(c for c in costs if c is not None), 2)
    together = reports[chosen].model_copy(update={
        "tries": entries, "notified_by": notified, "cost_usd": total,
        "writer_minutes": round(sum(report.writer_minutes for report in reports.values()), 1),
    })  # fmt: skip
    writer = place / f"try-{chosen}" / writer_name(together)  # its second, if retried (4079)
    lines = ["", t(Msg.DIFF_TWICE_TITLE), "", f"- {told(notified)}"]
    lines += [f"- {try_line(entry, place)}" for entry in entries]
    lines.append("- " + t(Msg.DIFF_TWICE_SHOWN, number=chosen))
    table = place / "report.md"
    table.write_text(render(together, writer) + "\n".join(lines) + "\n", encoding="utf-8",
                     newline="\n")  # fmt: skip
    (place / "report.json").write_text(together.model_dump_json(indent=1), encoding="utf-8",
                                       newline="\n")  # fmt: skip
    echo(verdict(together, writer))
    echo(told(notified))
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    return next(code for n, _, code in tries if n == chosen)  # the answering try's
