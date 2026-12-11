"""adp_mcp_kit：MCP Server / Client 工具包（ADR-0003）。"""

from adp_mcp_kit.client import McpCallError, McpClient, McpTimeoutError
from adp_mcp_kit.server import MCP_PATH, McpApp, ToolSchemaMismatchError, create_mcp_app
from adp_mcp_kit.testing import assert_tools_match, diff_tool_schemas, load_tools_schema

__version__ = "0.1.0"

__all__ = [
    "MCP_PATH",
    "McpApp",
    "McpCallError",
    "McpClient",
    "McpTimeoutError",
    "ToolSchemaMismatchError",
    "assert_tools_match",
    "create_mcp_app",
    "diff_tool_schemas",
    "load_tools_schema",
]
