"""TOOTHLESS tools as an MCP server (stdio) — this is how `claude -p` (your Claude
login) gets TOOTHLESS's hands: open apps, notes, code, daily report, memory,
and parallel agents."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import config, tools
from .agents import AgentPool

mcp = _Server("toothless")

for _name, _fn in tools.REGISTRY.items():
    mcp.tool(name=_name)(_fn)


def _cli_worker(task: str) -> str:
    from .brain import _clean_env, find_claude_cli
    exe = find_claude_cli()
    if not exe:
        return "claude CLI not found"
    p = subprocess.run([exe, "-p", "You are a TOOTHLESS sub-agent. Do this task fully with your tools, then reply "
                        "with a concise result. Task: " + task, "--output-format", "text",
                        "--allowedTools", "WebSearch", "WebFetch", "Bash", "Read", "Write", "Edit", "Glob", "Grep",
                        "--permission-mode", "acceptEdits", "--max-turns", "12"],
                       capture_output=True, text=True, timeout=600, env=_clean_env(), cwd=str(Path.home()))
    return (p.stdout or p.stderr).strip()[:4000]


_pool = AgentPool(_cli_worker, lambda k, p: None)


@mcp.tool(name="spawn_agents")
def spawn_agents(tasks: list[str]) -> str:
    """Fan out independent sub-tasks to parallel TOOTHLESS agents (each has web + shell + file tools).
    Use for heavy work with 2+ separable parts. Returns every agent's result."""
    return _pool.run(tasks)


if __name__ == "__main__":
    mcp.run()
