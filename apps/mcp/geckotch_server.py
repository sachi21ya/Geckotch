"""The Geckotch MCP server: diff_start, diff_status and diff_result, D's ``nightplay diff``
(ADR-0146). The old way's tools, check_start and check_status (ADR-0065), observe_setup,
observe_start and observe_status (ADR-0066), make_tests_start and make_tests_status (ADR-0121),
only with GECKOTCH_LEGACY_TOOLS=1.

Run with ``uv run geckotch-mcp`` (stdio). Nothing but the protocol may reach stdout:
the check runs in a process of its own and writes to its log file.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from adapters.host_system import SystemBackground
from apps.cli.unity_project import engine_of
from apps.mcp.diff_result import diff_result
from apps.mcp.geckotch_tools import (
    check_start,
    check_status,
    diff_start,
    diff_status,
    make_tests_start,
    make_tests_status,
    observe_setup,
    observe_start,
    observe_status,
)
from apps.mcp.tools import PROJECT_ENV
from core.i18n import Msg, t

Tool = tuple[str, Callable[..., Coroutine[Any, Any, str]], Msg]

LEGACY_ENV = "GECKOTCH_LEGACY_TOOLS"  # "1": the old way's tools too
_BACKGROUND = SystemBackground()


async def check_start_tool(project: str = "", base: str = "HEAD~1", head: str = "HEAD") -> str:
    return await asyncio.to_thread(check_start, project or None, base, head, background=_BACKGROUND)


async def check_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(check_status, project or None, background=_BACKGROUND)


async def observe_setup_tool(project: str = "") -> str:
    return await asyncio.to_thread(observe_setup, project or None)


async def observe_start_tool(project: str = "", base: str = "HEAD~1", head: str = "HEAD") -> str:
    return await asyncio.to_thread(
        observe_start, project or None, base, head, background=_BACKGROUND
    )


async def observe_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(observe_status, project or None, background=_BACKGROUND)


async def make_tests_start_tool(project: str = "", ref: str = "HEAD") -> str:
    return await asyncio.to_thread(make_tests_start, project or None, ref, background=_BACKGROUND)


async def make_tests_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(make_tests_status, project or None, background=_BACKGROUND)


async def diff_start_tool(
    project: str = "",
    before: str = "HEAD~1",
    after: str = "HEAD",
    twice: bool = False,
    retry_on_gate_fail: bool | None = None,
    drop_editor: bool = True,
    add_test_framework: bool = True,
) -> str:
    return await asyncio.to_thread(diff_start, project or None, before, after,
                                   background=_BACKGROUND, twice=twice,
                                   retry_gate=retry_on_gate_fail, drop_editor=drop_editor,
                                   add_test_framework=add_test_framework)  # fmt: skip


async def diff_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(diff_status, project or None, background=_BACKGROUND)


async def diff_result_tool(project: str = "") -> str:
    return await asyncio.to_thread(diff_result, project or None, background=_BACKGROUND)


def _tools() -> tuple[list[Tool], list[Tool]]:
    """D's tools, and the old way's (check, observe, make_tests)."""
    d = [
        ("diff_start", diff_start_tool, Msg.GECKOTCH_MCP_TOOL_DIFF_START),
        ("diff_status", diff_status_tool, Msg.GECKOTCH_MCP_TOOL_DIFF_STATUS),
        ("diff_result", diff_result_tool, Msg.GECKOTCH_MCP_TOOL_DIFF_RESULT),
    ]
    legacy = [
        ("check_start", check_start_tool, Msg.GECKOTCH_MCP_TOOL_START),
        ("check_status", check_status_tool, Msg.GECKOTCH_MCP_TOOL_STATUS),
        ("observe_setup", observe_setup_tool, Msg.GECKOTCH_MCP_TOOL_OBSERVE_SETUP),
        ("observe_start", observe_start_tool, Msg.GECKOTCH_MCP_TOOL_OBSERVE_START),
        ("observe_status", observe_status_tool, Msg.GECKOTCH_MCP_TOOL_OBSERVE_STATUS),
        ("make_tests_start", make_tests_start_tool, Msg.GECKOTCH_MCP_TOOL_MAKE_START),
        ("make_tests_status", make_tests_status_tool, Msg.GECKOTCH_MCP_TOOL_MAKE_STATUS),
    ]
    return d, legacy


def build_server(environ: Mapping[str, str]) -> MCPServer:
    """D's three tools and their instructions; the old way's seven and theirs only with
    GECKOTCH_LEGACY_TOOLS=1 (asked to check the last commit, Claude Code chose
    check_start while the instructions named it first, 3867)."""
    legacy = environ.get(LEGACY_ENV, "").strip() == "1"
    project = environ.get(PROJECT_ENV, "").strip()
    unity = bool(project) and engine_of(Path(project)) == "unity"  # its cost and minutes
    instructions = t(Msg.GECKOTCH_MCP_INSTRUCTIONS_DIFF_UNITY if unity
                     else Msg.GECKOTCH_MCP_INSTRUCTIONS_DIFF)  # fmt: skip
    if legacy:
        instructions += "\n" + t(Msg.GECKOTCH_MCP_INSTRUCTIONS)
    from apps.cli.twin import nightplay_commit

    # the commit it runs from, as the reports name it (ADR-0161 addendum 34)
    built = MCPServer(name="geckotch", instructions=instructions, version=nightplay_commit())
    d, old = _tools()
    for name, function, key in d + (old if legacy else []):
        if unity and key is Msg.GECKOTCH_MCP_TOOL_DIFF_START:
            key = Msg.GECKOTCH_MCP_TOOL_DIFF_START_UNITY
        built.add_tool(function, name=name, description=t(key))
    return built


server = build_server(os.environ)


def main() -> None:
    from apps.language import use_language

    use_language(os.environ)
    server.run("stdio")


if __name__ == "__main__":
    main()
