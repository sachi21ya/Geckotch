"""D's report (ADR-0142): the verdict, that it is a preview, the tests and their writer, what the
runs showed, the runs that reported fewer tests than were written, and the SCRIPT ERRORs only
the after version showed. Every word is from the i18n resources."""

from __future__ import annotations

from pathlib import Path

from apps.cli.diff_crash import GATE, GATE_LOG
from apps.cli.diff_runs import BEFORE_RUNS
from apps.cli.value_line import value_line
from core.diffcheck.model import CompileModel, DiffReport
from core.i18n import Msg, t

SHOWN = 5


WHY = {"after_not_run": Msg.DIFF_WHY_NOT_RUN, "short_runs": Msg.DIFF_WHY_SHORT,
       "none_defined": Msg.DIFF_WHY_NONE_DEFINED,
       "none_observed": Msg.DIFF_WHY_NONE_OBSERVED}  # fmt: skip


def left_to_compare(report: DiffReport) -> tuple[object, object]:
    """The values the before-runs showed alike, and all they showed (ADR-0162 addendum 1)."""
    judge = report.judge or {}
    steady, unsteady = judge.get("steady", "?"), judge.get("unsteady", "?")
    total = steady + unsteady if isinstance(steady, int) and isinstance(unsteady, int) else "?"
    return steady, total


def base_compile_why(report: DiffReport) -> str:
    """The version before did not compile: each CS number's count, and the first line."""
    found = report.base_compile
    if found is None:
        return t(Msg.DIFF_WHY_BASE_COMPILE, codes="?", first="?")
    return t(Msg.DIFF_WHY_BASE_COMPILE, codes=_codes(found), first=found.first)


def module_hint(report: DiffReport) -> str | None:
    """A version did not compile for lack of a platform's build support: what to do; None
    otherwise (ADR-0161 addendum 26)."""
    found = report.base_compile or report.after_compile
    if found is None or not found.modules:
        return None
    return t(Msg.DIFF_MISSING_MODULE, modules=t(Msg.DIFF_WHY_JOIN).join(found.modules),
             files=", ".join(found.module_files))  # fmt: skip


def dropped_lines(report: DiffReport) -> list[str]:
    """Code the players never get taken out before compiling (ADR-0161 addendum 32), and the
    files of the change's diff among it."""
    lines = []
    if report.editor_dropped:
        lines.append(t(Msg.DIFF_EDITOR_DROPPED, files=", ".join(report.editor_dropped)))
    if report.editor_dropped_in_diff:
        lines.append(t(Msg.DIFF_EDITOR_DROPPED_IN_DIFF,
                       files=", ".join(report.editor_dropped_in_diff)))  # fmt: skip
    if report.test_framework_added:  # added to the copies only (ADR-0161 addendum 33)
        lines.append(t(Msg.DIFF_TEST_FRAMEWORK_ADDED, version=report.test_framework_added))
    return lines


def _codes(found: CompileModel) -> str:
    return t(Msg.DIFF_WHY_JOIN).join(t(Msg.DIFF_COMPILE_CODE, code=code, count=count)
                                     for code, count in found.codes.items())  # fmt: skip


def _why(one: str, report: DiffReport) -> str:
    if one == "base_compile_error":  # ADR-0161 addendum 19
        return base_compile_why(report)
    if one == "unity_crashed":  # ADR-0161 addendum 17
        return t(Msg.DIFF_WHY_UNITY_CRASHED, runs=", ".join(report.unity_crashed) or "?")
    if one == "lfs_missing":  # ADR-0161 addendum 28
        return t(Msg.DIFF_WHY_LFS_MISSING, files=", ".join(report.lfs_missing) or "?")
    if one == "editmode_destroy":  # ADR-0161 addendum 23
        return t(Msg.DIFF_WHY_EDITMODE, tests=", ".join(report.editmode_tests) or "?")
    if one == "few_steady":
        steady, total = left_to_compare(report)
        return t(Msg.DIFF_WHY_FEW_STEADY, steady=steady, total=total)
    return t(WHY[one])


def _base_lost(report: DiffReport) -> str:
    """How many runs of the version before were lost, and how (ADR-0142 addendum 3)."""
    causes = [one.cause for one in report.base_lost]
    why = [t(key, count=causes.count(cause)) for cause, key in
           (("ended", Msg.DIFF_BASE_ENDED), ("timed_out", Msg.DIFF_BASE_TIMED_OUT))
           if cause in causes]  # fmt: skip
    return t(Msg.DIFF_BASE_DID_NOT_RUN, runs=BEFORE_RUNS, lost=len(causes),
             why=t(Msg.DIFF_WHY_JOIN).join(why))  # fmt: skip


def verdict(report: DiffReport, writer: Path) -> str:
    if report.verdict == "no_tests":
        said = report.writer_error or t(Msg.DIFF_NO_TESTS_SILENT)
        return t(Msg.DIFF_NO_TESTS, why=said, path=str(writer / "write.jsonl"))
    if report.verdict == "gate_failed" and GATE in report.unity_crashed:  # ADR-0161 addendum 17
        return t(Msg.DIFF_GATE_UNITY_CRASHED, path=str(writer / GATE_LOG))
    if report.verdict == "gate_failed":
        return t(Msg.DIFF_GATE_FAILED, path=str(writer / "gate.json"))
    if report.verdict == "undecided":
        why = t(Msg.DIFF_WHY_JOIN).join(_why(one, report) for one in report.undecided)
        return t(Msg.DIFF_UNDECIDED, why=why)
    if report.verdict == "base_did_not_run":
        return _base_lost(report)
    if report.verdict == "changed" and report.after_compile is not None:  # addendum 20
        found = report.after_compile
        return t(Msg.DIFF_AFTER_COMPILE, codes=_codes(found), first=found.first)
    if report.verdict == "changed":
        return t(Msg.DIFF_CHANGED, runs=report.after_runs)
    if report.tuned_differences:  # held back as tuning (ADR-0042): said apart (ADR-0155)
        return t(Msg.DIFF_SAME_TUNED, count=report.tuned_differences)
    return t(Msg.DIFF_SAME)


RED_NAMES = {"R1": Msg.DIFF_RED_R1, "R2": Msg.DIFF_RED_R2, "R3": Msg.DIFF_RED_R3,
             "R4": Msg.DIFF_RED_R4}  # fmt: skip


def red_listing(report: DiffReport) -> tuple[int, list[tuple[str, str, str, str]]] | None:
    """For a change only: the first after run's count of differing values and its
    first values, red ones first, each with its red tag ("" for the others). None for any other
    verdict and for a record made before the kinds were kept: the plain list is shown then."""
    if report.verdict != "changed" or report.judge is None:
        return None
    runs = report.judge["runs"]
    first = runs[0] if isinstance(runs, list) and runs else None
    rows = first.get("red_first") if isinstance(first, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    assert isinstance(first, dict)
    listed = [(str(key), str(before), str(after),
               t(Msg.DIFF_RED_TAG, kind=t(RED_NAMES[kind])) if kind in RED_NAMES else "")
              for key, before, after, kind in rows[:SHOWN]]  # fmt: skip
    return int(first["differences"]), listed


def set_apart_lines(report: DiffReport, *, ticks: bool) -> list[str]:
    """The values set apart (ADR-0161 addendum 23): each kind's count, then its first values."""
    lines: list[str] = []
    for rows, head in ((report.log_values, t(Msg.DIFF_LOG_VALUES, count=len(report.log_values))),
                       (report.editmode_values, t(Msg.DIFF_EDITMODE_VALUES,
                        count=len(report.editmode_values),
                        tests=", ".join(report.editmode_tests) or "?"))):  # fmt: skip
        if rows:
            lines += ["", head] if ticks else [head]
            lines += ["- " + value_line(r.key, r.before, r.after, ticks=ticks)
                      for r in rows[:SHOWN]]  # fmt: skip
    return lines


def render(report: DiffReport, writer: Path) -> str:
    lines = [t(Msg.DIFF_TITLE, before=report.before, after=report.after), ""]
    lines.append(f"- {verdict(report, writer)}")
    lines += [f"- {line}" for line in dropped_lines(report)]
    if report.base_compile is not None:  # nothing was written or run (ADR-0161 addendum 19)
        lines.append("- " + t(Msg.DIFF_BASE_COMPILE_LOG, path=report.base_compile.log))
        hint = module_hint(report)
        if hint:
            lines.append(f"- {hint}")
        lines.append(f"- {t(Msg.DIFF_PREVIEW)}")
        return "\n".join(lines) + "\n"
    if report.after_compile is not None:  # the version after ran nothing (addendum 20)
        lines.append("- " + t(Msg.DIFF_BASE_COMPILE_LOG, path=report.after_compile.log))
        hint = module_hint(report)
        if hint:
            lines.append(f"- {hint}")
        lines.append("- " + t(Msg.DIFF_BEFORE_PASSED, count=report.before_passed or 0))
    listed = red_listing(report)
    if listed is not None and report.red_values:  # a change with red values (ADR-0158)
        lines.append("- " + t(Msg.DIFF_RED_MARK, red=report.red_values, total=listed[0]))
    if report.lfs_pointers:  # the assets were their git LFS pointers (ADR-0160)
        lines.append("- " + t(Msg.DIFF_LFS_POINTERS))
    lines.append(f"- {t(Msg.DIFF_PREVIEW)}")
    tests = writer.parent / "tests"
    lines.append("- " + t(Msg.DIFF_TESTS, files=len(report.files), defined=report.defined,
                          path=str(tests)))  # fmt: skip
    cost = (t(Msg.DIFF_COST, cost=f"{report.cost_usd:.2f}") if report.cost_usd is not None
            else t(Msg.DIFF_COST_UNKNOWN))  # fmt: skip
    timed_out = t(Msg.DIFF_WRITER_TIMED_OUT) if report.writer_timed_out else ""
    stopped = (t(Msg.DIFF_WRITER_ERROR, why=report.writer_error)
               if report.writer_error and report.verdict != "no_tests" else "")  # fmt: skip
    lines.append("- " + t(Msg.DIFF_WRITER, minutes=f"{report.writer_minutes:g}", cost=cost)
                 + timed_out + stopped)  # fmt: skip
    if report.gate_retried:  # the first writer's gate, which did not pass
        lines.append(
            "- " + t(Msg.DIFF_GATE_RETRIED, path=str(writer.parent / "writer" / "gate.json"))
        )
    if report.unity_retries:  # ADR-0161 addendum 17
        lines.append("- " + t(Msg.DIFF_UNITY_RETRIED, count=report.unity_retries))
    if report.unity_import_retries:  # ADR-0161 addendum 29 (12/21)
        lines.append("- " + t(Msg.DIFF_UNITY_IMPORT_RETRIED, count=report.unity_import_retries,
                              logs=", ".join(report.unity_import_crashes)))  # fmt: skip
    if report.unity_fresh_imports:  # ADR-0161 addendum 29
        lines.append("- " + t(Msg.DIFF_UNITY_FRESH_IMPORT, count=report.unity_fresh_imports))
    if report.judge is None:
        return "\n".join(lines) + "\n"
    judge = report.judge
    lines.append("- " + t(Msg.DIFF_BASE, steady=judge["steady"], unsteady=judge["unsteady"]))
    runs = judge["runs"]
    assert isinstance(runs, list)
    for index, one in enumerate(runs, start=1):
        lines.append("- " + t(Msg.DIFF_AFTER_RUN, index=index, differences=one["differences"],
                              explained=one["explained"], failed=", ".join(one["failed"]) or "-",
                              ran=t(Msg.DIFF_NOT_RUN) if one["not_run"] else ""))  # fmt: skip
    shown = runs[0]["shown"] if runs else []
    if listed is not None:
        total, rows = listed
        lines += ["", t(Msg.DIFF_SHOWN_RED, count=len(rows), total=total, red=report.red_values)]
        lines += ["- " + value_line(key, before, after, tag, ticks=True)
                  for key, before, after, tag in rows]  # fmt: skip
    elif shown:
        lines += ["", t(Msg.DIFF_SHOWN, count=min(len(shown), SHOWN))]
        lines += ["- " + value_line(key, before, after, ticks=True)
                  for key, before, after in shown[:SHOWN]]  # fmt: skip
    lines += set_apart_lines(report, ticks=True)
    lines += ["", t(Msg.DIFF_SHORT_TITLE), ""]
    short = [t(Msg.DIFF_SHORT_RUN, run=s.run, defined=s.defined, reported=s.reported)
             for s in report.short_runs]  # fmt: skip
    lines += [f"- {line}" for line in short or [t(Msg.DIFF_SHORT_NONE, defined=report.defined)]]
    lines += ["", t(Msg.DIFF_ERRORS_TITLE), ""]
    errors = [t(Msg.DIFF_ERROR, text=e.text, runs=e.runs, total=report.after_runs)
              for e in report.new_errors]  # fmt: skip
    lines += [f"- {line}" for line in errors or [t(Msg.DIFF_ERRORS_NONE)]]
    return "\n".join(lines) + "\n"
