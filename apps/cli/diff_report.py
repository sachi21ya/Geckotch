"""D's report (ADR-0142): the verdict, that it is a preview, the tests and their writer, what the
runs showed, the runs that reported fewer tests than were written, and the SCRIPT ERRORs only
the after version showed. Every word is from the i18n resources."""

from __future__ import annotations

from pathlib import Path

from apps.cli.diff_runs import BEFORE_RUNS
from core.diffcheck.model import DiffReport
from core.i18n import Msg, t

SHOWN = 5


WHY = {"after_not_run": Msg.DIFF_WHY_NOT_RUN, "short_runs": Msg.DIFF_WHY_SHORT,
       "none_defined": Msg.DIFF_WHY_NONE_DEFINED}  # fmt: skip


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
    if report.verdict == "gate_failed":
        return t(Msg.DIFF_GATE_FAILED, path=str(writer / "gate.json"))
    if report.verdict == "undecided":
        why = t(Msg.DIFF_WHY_JOIN).join(t(WHY[one]) for one in report.undecided)
        return t(Msg.DIFF_UNDECIDED, why=why)
    if report.verdict == "base_did_not_run":
        return _base_lost(report)
    if report.verdict == "changed":
        return t(Msg.DIFF_CHANGED, runs=report.after_runs)
    return t(Msg.DIFF_SAME)


def render(report: DiffReport, writer: Path) -> str:
    lines = [t(Msg.DIFF_TITLE, before=report.before, after=report.after), ""]
    lines.append(f"- {verdict(report, writer)}")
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
    if shown:
        lines += ["", t(Msg.DIFF_SHOWN, count=min(len(shown), SHOWN))]
        for key, before, after in shown[:SHOWN]:
            lines.append("- " + t(Msg.REPORT_LABELLED, label=f"`{key}`",
                                  text=f"{before} → {after}"))  # fmt: skip
    lines += ["", t(Msg.DIFF_SHORT_TITLE), ""]
    short = [t(Msg.DIFF_SHORT_RUN, run=s.run, defined=s.defined, reported=s.reported)
             for s in report.short_runs]  # fmt: skip
    lines += [f"- {line}" for line in short or [t(Msg.DIFF_SHORT_NONE, defined=report.defined)]]
    lines += ["", t(Msg.DIFF_ERRORS_TITLE), ""]
    errors = [t(Msg.DIFF_ERROR, text=e.text, runs=e.runs, total=report.after_runs)
              for e in report.new_errors]  # fmt: skip
    lines += [f"- {line}" for line in errors or [t(Msg.DIFF_ERRORS_NONE)]]
    return "\n".join(lines) + "\n"
