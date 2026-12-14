"""The Geckotch MCP server: check_start and check_status (ADR-0065); observe_setup,
observe_start and observe_status (ADR-0066).

Run with ``uv run geckotch-mcp`` (stdio). Nothing but the protocol may reach stdout:
the check runs in a process of its own and writes to its log file.
"""

from __future__ import annotations

import asyncio
import os

from mcp.server.mcpserver import MCPServer

from adapters.host_system import SystemBackground
from apps.mcp.geckotch_tools import (
    check_start,
    check_status,
    make_tests_start,
    make_tests_status,
    observe_setup,
    observe_start,
    observe_status,
)
from core.i18n import Msg, t

server = MCPServer(name="geckotch", instructions=t(Msg.GECKOTCH_MCP_INSTRUCTIONS))
_BACKGROUND = SystemBackground()


@server.tool(name="check_start", description=t(Msg.GECKOTCH_MCP_TOOL_START))
async def check_start_tool(project: str = "", base: str = "HEAD~1", head: str = "HEAD") -> str:
    return await asyncio.to_thread(check_start, project or None, base, head, background=_BACKGROUND)


@server.tool(name="check_status", description=t(Msg.GECKOTCH_MCP_TOOL_STATUS))
async def check_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(check_status, project or None, background=_BACKGROUND)


@server.tool(name="observe_setup", description=t(Msg.GECKOTCH_MCP_TOOL_OBSERVE_SETUP))
async def observe_setup_tool(project: str = "") -> str:
    return await asyncio.to_thread(observe_setup, project or None)


@server.tool(name="observe_start", description=t(Msg.GECKOTCH_MCP_TOOL_OBSERVE_START))
async def observe_start_tool(project: str = "", base: str = "HEAD~1", head: str = "HEAD") -> str:
    return await asyncio.to_thread(
        observe_start, project or None, base, head, background=_BACKGROUND
    )


@server.tool(name="observe_status", description=t(Msg.GECKOTCH_MCP_TOOL_OBSERVE_STATUS))
async def observe_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(observe_status, project or None, background=_BACKGROUND)


@server.tool(name="make_tests_start", description=t(Msg.GECKOTCH_MCP_TOOL_MAKE_START))
async def make_tests_start_tool(project: str = "", ref: str = "HEAD") -> str:
    return await asyncio.to_thread(make_tests_start, project or None, ref, background=_BACKGROUND)


@server.tool(name="make_tests_status", description=t(Msg.GECKOTCH_MCP_TOOL_MAKE_STATUS))
async def make_tests_status_tool(project: str = "") -> str:
    return await asyncio.to_thread(make_tests_status, project or None, background=_BACKGROUND)


def main() -> None:
    from apps.language import use_language

    use_language(os.environ)
    server.run("stdio")


if __name__ == "__main__":
    main()
