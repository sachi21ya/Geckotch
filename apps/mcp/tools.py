"""What the MCP tools do, without the MCP plumbing (G4).

Each tool runs the same code as its CLI command and returns at most 20 lines: the
verdict first, then where it broke and where the evidence is. AI agents read these
results, and shorter is cheaper and clearer (the brief, section 2).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from apps.cli.checkpoint import CheckpointOptions, JumpOptions, execute_checkpoint, execute_jump
from apps.cli.classify import ClassifyOptions, execute_answer, execute_classify
from apps.cli.explore import ExploreOptions, execute_explore, execute_replay
from apps.cli.godot_project import project_folder
from apps.cli.run import ExitCode
from apps.cli.verify import GameFactory, VerifyOptions, execute_verify
from core.i18n import Msg, t
from core.ports import LLMPort

PROJECT_ENV = "NIGHTPLAY_PROJECT"
MAX_LINES = 20

_HEADS = {
    ExitCode.OK: Msg.MCP_RESULT_PASSED,
    ExitCode.FAILED: Msg.MCP_RESULT_FAILED,
    ExitCode.DEFINITION: Msg.MCP_RESULT_DEFINITION,
    ExitCode.ENVIRONMENT: Msg.MCP_RESULT_ENVIRONMENT,
}


def verify_tool(
    project: str | None,
    scenarios: list[str] | None = None,
    render: bool = False,
    *,
    factory: GameFactory | None = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    def run(root: Path, echo: Callable[[str], None]) -> int:
        options = VerifyOptions(project=root, render=render, scenarios=tuple(scenarios or ()))
        return execute_verify(options, echo=echo, factory=factory, environ=environ)

    return _with_project(project, environ, run)


def checkpoint_tool(
    project: str | None,
    name: str,
    at: str | None = None,
    scenario: str | None = None,
    step: str | None = None,
    frames: int = 0,
    *,
    factory: GameFactory | None = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    def run(root: Path, echo: Callable[[str], None]) -> int:
        options = CheckpointOptions(root, name, at=at, scenario=scenario, step=step, frames=frames)
        return execute_checkpoint(options, echo=echo, factory=factory, environ=environ)

    return _with_project(project, environ, run)


def jump_tool(
    project: str | None,
    name: str,
    check: bool = False,
    *,
    factory: GameFactory | None = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    def run(root: Path, echo: Callable[[str], None]) -> int:
        options = JumpOptions(root, name, check=check)
        return execute_jump(options, echo=echo, factory=factory, environ=environ)

    return _with_project(project, environ, run)


def explore_tool(
    project: str | None,
    runs: int = 40,
    seed: int | None = None,
    *,
    factory: GameFactory | None = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    def run(root: Path, echo: Callable[[str], None]) -> int:
        options = ExploreOptions(root, runs=runs, seed=seed)
        return execute_explore(options, echo=echo, factory=factory, environ=environ)

    return _with_project(project, environ, run)


def replay_tool(
    file: str,
    repeat: int = 1,
    *,
    factory: GameFactory | None = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    lines: list[str] = []
    code = execute_replay(
        Path(file), repeat=repeat, echo=lines.append, factory=factory, environ=environ
    )
    head = t(_HEADS.get(ExitCode(code), Msg.MCP_RESULT_FAILED), code=code)
    return "\n".join([head, *lines][:MAX_LINES])


def classify_tool(
    project: str | None,
    observation: str = "",
    repro: str = "",
    *,
    llm: LLMPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    def run(root: Path, echo: Callable[[str], None]) -> int:
        options = ClassifyOptions(
            root, observation=observation or None, repro=Path(repro) if repro else None
        )
        return execute_classify(options, echo=echo, llm=llm, environ=environ)

    return _with_project(project, environ, run)


def answer_tool(
    project: str | None,
    question: str,
    answer: str,
    *,
    environ: Mapping[str, str] = os.environ,
) -> str:
    def run(root: Path, echo: Callable[[str], None]) -> int:
        return execute_answer(root, question, answer, echo=echo, environ=environ)

    return _with_project(project, environ, run)


def _with_project(
    project: str | None,
    environ: Mapping[str, str],
    run: Callable[[Path, Callable[[str], None]], int],
) -> str:
    chosen = project or environ.get(PROJECT_ENV)
    if not chosen:
        return t(Msg.MCP_NO_PROJECT, env=PROJECT_ENV)
    lines: list[str] = []
    # game/ below the top of the repository is found, as init does (ADR-0156)
    code = run(project_folder(Path(chosen)), lines.append)
    head = t(_HEADS.get(ExitCode(code), Msg.MCP_RESULT_FAILED), code=code)
    return "\n".join([head, *lines][:MAX_LINES])
