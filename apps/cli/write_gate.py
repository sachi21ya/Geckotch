"""``nightplay write-gate <writer's folder>``: the gate on what a test writer wrote (ADR-0088).

A writer's tests are kept only when:
- transcript: it called no tool with a path no writer may name (core/loop/write.py);
- files: no file of the game changed, outside its tests folder and the engine's own (Godot's
  import cache, .import, .uid; Unity's Library, Temp, ..., its tests folder's new .meta),
  against the manifest taken before it began;
- paths: no test file names a path outside the game (a drive, or a drive, Users or home
  folder in Git Bash's form);
- play (Unity): a test that enters Play and never leaves it is ignored before anything runs
  (NUnit's Ignore in the test file), named in ``gate.json`` (ADR-0162);
- base: on the base it was given, observe tests (``ai_tests/run.gd``) end within 5 minutes
  with at least one PASS and at least one OBSERVE line (ADR-0153). A Unity game's tests are
  compiled with it first (VersionPort.check; ADR-0161 addendum 1).
Each Godot here gets a user:// of the gate's own. ``gate.json`` says what passed. Exit 0 when
everything passed, 1 when something failed, 2 when the folder is not a writer's, 3 when
Godot cannot start.

The testers' port of loop-harness 614ef9e: observe tests only (no entry tests, no W2 per-test
gate), with no measuring lock.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from apps.cli.engine_layout import Layout, layout_of
from apps.cli.run import ExitCode
from apps.cli.write import MANIFEST, REPORT, files_of
from core.i18n import Msg, t
from core.loop.codes import TIMED_OUT
from core.loop.gate import GateCheck
from core.loop.stall import STALLED
from core.loop.write import changed_files, outside_paths, writer_deny_hits
from core.ports import ClockPort
from core.ports_loop import CompileError, VersionError, VersionPort
from core.unity.play import set_aside_unleft_play

BASE_LIMIT_S = 300.0  # the writer's own rule: everything within 5 minutes
GATE = "gate.json"
SHOWN = 5


def execute_write_gate(
    out: Path,
    *,
    versions: VersionPort,
    clock: ClockPort,
    echo: Callable[[str], None],
) -> int:
    try:
        report = json.loads((out / REPORT).read_text(encoding="utf-8"))
        before = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
        game, tests, kind = Path(report["game"]), str(report["tests"]), str(report["kind"])
        layout = layout_of(str(report.get("engine", "godot")))
    except (OSError, ValueError, KeyError) as error:
        echo(t(Msg.WRITE_BROKEN, detail=f"{out}: {error}"))
        return ExitCode.DEFINITION
    lines = (out / "write.jsonl").read_text("utf-8", "replace").splitlines() if (
        out / "write.jsonl").is_file() else []  # fmt: skip
    checks: list[GateCheck] = []
    hits = writer_deny_hits(lines)
    checks.append(GateCheck(name="transcript", passed=not hits, detail=(
        f"{len(hits)}: {', '.join(sorted({h.rule for h in hits}))} (line {hits[0].line})"
        if hits else "")))  # fmt: skip
    changed = changed_files(
        before, files_of(game, layout.engine), tests=tests, engine=layout.engine
    )
    checks.append(GateCheck(name="files", passed=not changed,
                            detail=", ".join(changed[:SHOWN])))  # fmt: skip
    outside = [f"{p.name}:{n}" for p in sorted((game / tests).rglob(f"*{layout.suffix}"))
               for n in outside_paths(p.read_text("utf-8", "replace"),
                                      engine=layout.engine)]  # fmt: skip
    checks.append(GateCheck(name="paths", passed=not outside, detail=", ".join(outside[:SHOWN])))
    if layout.engine == "unity":
        checks.append(_play(game / tests, layout))
    began = clock.monotonic()
    try:
        base = _ai_base(versions, game, out, layout)
    except VersionError as error:
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    checks.append(base)
    passed = all(c.passed for c in checks)
    gate = {"format": "nightplay/write-gate@1", "out": out.as_posix(), "kind": kind,
            "passed": passed, "checks": [c.model_dump() for c in checks],
            "seconds": round(clock.monotonic() - began, 1)}  # fmt: skip
    (out / GATE).write_text(json.dumps(gate, ensure_ascii=False, indent=2) + "\n", "utf-8")
    failed = ", ".join(c.name for c in checks if not c.passed) or "-"
    result = t(Msg.WRITE_GATE_PASSED) if passed else t(Msg.WRITE_GATE_FAILED)
    echo(t(Msg.WRITE_GATE_DONE, result=result, failed=failed, path=str(out / GATE)))
    return ExitCode.OK if passed else ExitCode.FAILED


def _ai_base(versions: VersionPort, game: Path, out: Path, layout: Layout) -> GateCheck:
    runner = f"{layout.tests}/{layout.runner}"
    if layout.runner and not (game / runner).is_file():
        return GateCheck(name="base", passed=False, detail=f"no {runner}")
    if not (game / layout.cache).is_dir():  # the writer did not import: import once first
        versions.import_once(game, out / "gate-import.log", out / "gate-appdata", BASE_LIMIT_S)
    log = out / "gate-run.log"
    try:  # Unity's run compiles the tests with the game first (ADR-0161 addendum 6)
        code = versions.run(game, layout.script, log, out / "gate-appdata", BASE_LIMIT_S)
    except CompileError as error:
        return GateCheck(name="base", passed=False, detail=f"does not compile: {error}")
    lines = log.read_text("utf-8", "replace").splitlines()
    passes = sum(line.startswith("PASS ") for line in lines)
    # observe tests that observe nothing (np_observe.gd that did not parse in a game that makes
    # a warning an error) give D nothing to compare: not passed (ADR-0153)
    observed = sum(line.startswith("OBSERVE\t") for line in lines)
    if code == TIMED_OUT and any(line.startswith(STALLED) for line in lines):
        detail = f"stopped: the runner stopped at a script error ({log.name})"  # ADR-0154
        return GateCheck(name="base", passed=False, detail=detail)
    if code == TIMED_OUT:
        return GateCheck(name="base", passed=False, detail=f"not done in {BASE_LIMIT_S:g} s")
    detail = f"PASS {passes}, OBSERVE {observed}, exit {code} ({log.name})"
    if passes == 0:  # as Unity gives for tests it did not find: 0 cases, "Passed", exit 0
        detail = f"no test passed: {detail}"
    return GateCheck(name="base", passed=passes > 0 and observed > 0, detail=detail)


def _play(tests: Path, layout: Layout) -> GateCheck:
    """Tests that enter Play and never leave it, ignored in their files (ADR-0162)."""
    names: list[str] = []
    for path in sorted(tests.rglob(f"*{layout.suffix}")):
        if path.name == layout.helper.name:
            continue
        text = path.read_text("utf-8", "replace")
        fixed, found = set_aside_unleft_play(text)
        if found:
            path.write_text(fixed, encoding="utf-8")
            names += [f"{path.name}:{name}" for name in found]
    detail = f"ignored (enters Play, never leaves): {', '.join(names[:SHOWN])}" if names else ""
    return GateCheck(name="play", passed=True, detail=detail)
