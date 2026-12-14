"""The NightPlay MCP server: verify, checkpoint and jump for AI agents (G4).

Run with ``uv run nightplay-mcp`` (stdio). Nothing but the protocol may reach stdout:
the tools collect their output, and the game's output goes to files.

mcp 2.x renamed FastMCP to MCPServer; this is that server (docs/plan/godot-decisions.md).
"""

from __future__ import annotations

import asyncio
import os

from mcp.server.mcpserver import MCPServer

from apps.mcp.tools import (
    answer_tool,
    checkpoint_tool,
    classify_tool,
    explore_tool,
    jump_tool,
    replay_tool,
    verify_tool,
)
from core.i18n import Msg, t

server = MCPServer(name="nightplay", instructions=t(Msg.MCP_INSTRUCTIONS))


@server.tool(description=t(Msg.MCP_TOOL_VERIFY))
async def verify(project: str = "", scenario: list[str] | None = None, render: bool = False) -> str:
    # The game runs for tens of seconds; keep the protocol answering meanwhile.
    return await asyncio.to_thread(verify_tool, project or None, scenario, render)


@server.tool(description=t(Msg.MCP_TOOL_CHECKPOINT))
async def checkpoint(
    name: str,
    project: str = "",
    at: str = "",
    scenario: str = "",
    step: str = "",
    frames: int = 0,
) -> str:
    return await asyncio.to_thread(
        checkpoint_tool,
        project or None,
        name,
        at or None,
        scenario or None,
        step or None,
        frames,
    )


@server.tool(description=t(Msg.MCP_TOOL_JUMP))
async def jump(name: str, project: str = "", check: bool = False) -> str:
    return await asyncio.to_thread(jump_tool, project or None, name, check)


@server.tool(description=t(Msg.MCP_TOOL_EXPLORE))
async def explore(project: str = "", runs: int = 40, seed: int | None = None) -> str:
    return await asyncio.to_thread(explore_tool, project or None, runs, seed)


@server.tool(description=t(Msg.MCP_TOOL_REPLAY))
async def replay(file: str, repeat: int = 1) -> str:
    return await asyncio.to_thread(replay_tool, file, repeat)


@server.tool(description=t(Msg.MCP_TOOL_CLASSIFY))
async def classify(observation: str = "", repro: str = "", project: str = "") -> str:
    return await asyncio.to_thread(classify_tool, project or None, observation, repro)


@server.tool(description=t(Msg.MCP_TOOL_ANSWER))
async def answer(question: str, answer: str, project: str = "") -> str:
    return await asyncio.to_thread(answer_tool, project or None, question, answer)


def main() -> None:
    from apps.language import use_language

    use_language(os.environ)
    server.run("stdio")


if __name__ == "__main__":
    main()
