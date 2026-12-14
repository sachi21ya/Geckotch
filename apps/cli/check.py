"""``nightplay check``: tally a measured record by benchmark spec v2 (ADR-0040).

The record is a folder of sets as the measuring scripts leave it:
``<game>/<bugs|benign>/set.yaml`` beside ``twin/*.json`` (the results of
``nightplay twin``) and ``console.txt``, with ``verification-plan.sha1`` at the top.
The command only reads it. Exit codes: 0 every judged criterion holds, 1 one fails,
2 the record cannot be read.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from apps.cli.run import ExitCode
from core.evaluation.check import Cores, Kind, Meta, SetRecord, TwinFile, tally
from core.evaluation.check_table import render
from core.i18n import Msg, t
from core.schema.eval_set import EvalSet

PLAN_FILE = "verification-plan.sha1"
SHORT_COMMIT = 7
# "<date> <time> <sha1> verification-plan.md, code <commit>[, mask <hex>][, cores <p|all>]"
_PLAN_LINE = re.compile(
    r"^(?P<started>\S+ \S+) (?P<sha1>[0-9a-f]{40}) verification-plan\.md, code (?P<code>\w+)"
    r"(?P<how>(?:, mask \w+)?(?:, cores (?P<cores>p|all))?)"
)


class RecordError(Exception):
    """The record cannot be counted; saying so beats a smaller total."""


@dataclass(frozen=True)
class CheckOptions:
    record: Path
    remeasured: Path | None = None
    baseline: Path | None = None
    cores: str | None = None
    rows: Path | None = None


def execute_check(options: CheckOptions, *, echo: Callable[[str], None]) -> int:
    if options.cores is not None and options.cores not in tuple(Cores):
        echo(t(Msg.CHECK_BAD_CORES, value=options.cores))
        return ExitCode.DEFINITION
    if options.rows is not None and options.rows.exists():
        echo(t(Msg.CHECK_ROWS_EXISTS, path=str(options.rows)))
        return ExitCode.DEFINITION
    try:
        first = _read_sets(options.record)
        again = _read_sets(options.remeasured) if options.remeasured is not None else []
        baseline = _read_baseline(options.baseline) if options.baseline is not None else None
    except RecordError as error:
        echo(str(error))
        return ExitCode.DEFINITION
    check = tally(first, again, baseline)
    meta = _meta(options, [*first, *again])
    echo(render(check, meta).rstrip("\n"))
    if options.rows is not None:
        rows = [asdict(row) for row in check.rows]
        text = json.dumps(rows, ensure_ascii=False, indent=1)
        options.rows.write_text(text + "\n", encoding="utf-8")
        echo(t(Msg.CHECK_ROWS_WRITTEN, path=str(options.rows)))
    return ExitCode.OK if check.passed(meta.cores) else ExitCode.FAILED


def _read_sets(record: Path) -> list[SetRecord]:
    kinds = tuple(kind.value for kind in Kind)
    files = sorted(f for f in record.glob("*/*/set.yaml") if f.parent.name in kinds)
    if not files:
        raise RecordError(t(Msg.CHECK_NO_SETS, path=str(record)))
    return [_read_set(file) for file in files]


def _read_set(file: Path) -> SetRecord:
    folder = file.parent
    try:
        plan = EvalSet.model_validate(YAML(typ="safe").load(file.read_text(encoding="utf-8")))
        results = sorted((folder / "twin").glob("*.json"))
        result = None
        if results:  # the newest one, as the stamp in the name sorts
            result = TwinFile.model_validate_json(results[-1].read_text(encoding="utf-8"))
    except (OSError, YAMLError, ValidationError) as error:
        detail = str(error).splitlines()[0]
        raise RecordError(t(Msg.CHECK_BAD_RECORD, path=str(folder), detail=detail)) from error
    missing = "" if result is not None else _last_line(folder / "console.txt")
    return SetRecord(
        game=folder.parent.name,
        kind=Kind(folder.name),
        planned=tuple(plan.branches),
        result=result,
        missing=missing,
    )


def _last_line(console: Path) -> str:
    """What the run last said. Windows PowerShell 5.1 redirects as UTF-16 with a mark."""
    try:
        raw = console.read_bytes()
    except OSError:
        return ""
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"
    lines = [line.strip() for line in raw.decode(encoding, errors="replace").splitlines()]
    return next((line for line in reversed(lines) if line), "")


def _read_baseline(file: Path) -> dict[str, bool]:
    """Per bug branch, whether the baseline found it: ``bugs.<branch>.B`` of the r5 scores."""
    try:
        bugs = json.loads(file.read_text(encoding="utf-8"))["bugs"]
        return {str(branch): bool(scores["B"]) for branch, scores in bugs.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        detail = f"{type(error).__name__}: {error}"
        raise RecordError(t(Msg.CHECK_BAD_BASELINE, path=str(file), detail=detail)) from error


def _meta(options: CheckOptions, records: list[SetRecord]) -> Meta:
    lines = []
    try:
        text = (options.record / PLAN_FILE).read_text(encoding="utf-8")
        lines = [found for line in text.splitlines() if (found := _PLAN_LINE.match(line))]
    except OSError:
        pass
    commits = [r.result.nightplay_commit[:SHORT_COMMIT] for r in records if r.result is not None]
    commits = commits or [line["code"] for line in lines]
    said = next((line for line in lines if line["cores"]), None)
    if said is not None:
        cores: Cores | None = Cores(said["cores"])
        source = t(Msg.CHECK_CORES_FROM_RECORD, text=said["how"].removeprefix(", "))
    elif options.cores is not None:
        cores, source = Cores(options.cores), t(Msg.CHECK_CORES_FROM_OPTION)
    else:
        cores, source = None, ""
    return Meta(
        label=options.record.resolve().name,
        commits=tuple(dict.fromkeys(commit for commit in commits if commit)),
        cores=cores,
        cores_source=source,
        plan_sha1=tuple(dict.fromkeys(line["sha1"] for line in lines)),
        started=lines[0]["started"] if lines else "",
        baseline_source=str(options.baseline) if options.baseline is not None else "",
        remeasured_label=options.remeasured.resolve().name if options.remeasured else "",
    )
