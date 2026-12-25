"""OptiScope AI Agent (MCP) interface package."""

from __future__ import annotations

from typing import Any

__all__ = [
    "OptiScopeMCPService",
    "create_mcp_server",
    "main",
    "run_mcp_server",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from agent import mcp_server

        return getattr(mcp_server, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
