from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import UTC, datetime
from typing import Any, Callable
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.policy import RiskLevel
from mars_api.tool_broker import ToolBroker, ToolDefinition

_SAFE_COMMAND_RE = re.compile(r"^[A-Za-z0-9._/@:-]+$")
_SHELL_METACHAR_RE = re.compile(r"[;&|`$<>\\]")
_BLOCKED_MCP_COMMANDS = {"sh", "bash", "zsh", "dash", "fish", "csh", "ksh", "sudo", "rm", "dd", "mkfs", "nc", "netcat", "osascript"}


class McpServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1, max_length=200)
    args: list[str] = Field(default_factory=list, max_length=20)
    default_risk_level: RiskLevel = "R3"


class McpServerRecord(BaseModel):
    id: str
    name: str
    command: str
    args: list[str]
    default_risk_level: RiskLevel
    enabled: bool
    status: str
    tools_count: int = 0
    last_error: str | None = None
    last_synced_at: str | None = None
    created_at: str


def _validate_mcp_command(command: str, args: list[str]) -> None:
    cmd = command.strip()
    if not cmd or not _SAFE_COMMAND_RE.match(cmd):
        raise ValueError("MCP command must be a simple executable path or name without shell characters.")
    exe_name = os.path.basename(cmd).lower()
    if exe_name in _BLOCKED_MCP_COMMANDS:
        raise ValueError(f"MCP command '{exe_name}' is blocked by security policy.")
    for arg in args:
        if len(arg) > 300 or _SHELL_METACHAR_RE.search(arg):
            raise ValueError("MCP arguments must not contain shell metacharacters.")


def _isolated_env() -> dict[str, str]:
    """Never leak provider API keys or remote tokens into third-party MCP subprocesses."""
    allowed_keys = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER")
    return {key: os.environ[key] for key in allowed_keys if key in os.environ}


def _rpc_exchange(
    command: str,
    args: list[str],
    requests: list[dict[str, Any]],
    *,
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    _validate_mcp_command(command, args)
    proc = subprocess.Popen(
        [command, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_isolated_env(),
        shell=False,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        payload = "\n".join(json.dumps(req) for req in requests) + "\n"
        out, _err = proc.communicate(input=payload, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.communicate()
        raise RuntimeError("MCP server timed out.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not start MCP server: {exc}") from exc

    responses: list[dict[str, Any]] = []
    for line in out[:1_000_000].splitlines()[:500]:
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                responses.append(parsed)
        except json.JSONDecodeError:
            continue
    return responses


def discover_mcp_tools(command: str, args: list[str]) -> list[dict[str, Any]]:
    """Run MCP stdio handshake (`initialize` + `tools/list`) using newline-delimited JSON-RPC 2.0."""
    responses = _rpc_exchange(
        command,
        args,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "mars-local-api", "version": "0.1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ],
    )
    for resp in responses:
        if resp.get("id") == 2 and "result" in resp:
            tools = resp["result"].get("tools", [])
            if isinstance(tools, list):
                return tools[:100]
        if resp.get("id") == 2 and "error" in resp:
            raise RuntimeError(str(resp["error"].get("message", "MCP tools/list failed")))
    return []


def invoke_mcp_tool(command: str, args: list[str], tool_name: str, arguments: dict[str, Any]) -> Any:
    """Invoke a single MCP tool via JSON-RPC 2.0; always called through the Tool Broker."""
    responses = _rpc_exchange(
        command,
        args,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "mars-local-api", "version": "0.1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            },
        ],
        timeout=20.0,
    )
    for resp in responses:
        if resp.get("id") == 2:
            if "error" in resp:
                raise RuntimeError(str(resp["error"].get("message", "MCP tool error")))
            return resp.get("result")
    raise RuntimeError("MCP server did not return a tool result.")


def register_mcp_server_tools(
    broker: ToolBroker,
    server: McpServerRecord,
    tools: list[dict[str, Any]],
) -> int:
    connector_id = f"mcp:{server.id}"
    broker.unregister_by_connector(connector_id)
    if not server.enabled:
        return 0
    registered = 0
    for tool in tools:
        raw_name = str(tool.get("name") or "").strip()
        if not raw_name:
            continue
        safe_name = f"mcp_{server.id.lower()}_{re.sub(r'[^a-zA-Z0-9_]+', '_', raw_name)}"[:110]
        description = str(tool.get("description") or f"MCP tool {raw_name} from {server.name}")[:500]
        schema = tool.get("inputSchema") if isinstance(tool.get("inputSchema"), dict) else {"type": "object", "properties": {}}
        cmd = server.command
        cmd_args = list(server.args)
        broker.register(
            ToolDefinition(
                name=safe_name,
                connector_id=connector_id,
                description=description,
                risk_level=server.default_risk_level,
                input_schema=schema,
                source="mcp",
                enabled=True,
            ),
            lambda arguments, c=cmd, a=cmd_args, t=raw_name: invoke_mcp_tool(c, a, t, arguments),
        )
        registered += 1
    return registered


def create_mcp_server_record(
    payload: McpServerCreate,
    *,
    connect_db: Callable[[], Any],
) -> McpServerRecord:
    _validate_mcp_command(payload.command, payload.args)
    now = datetime.now(UTC).isoformat()
    record = McpServerRecord(
        id="MCP-" + uuid4().hex[:8].upper(),
        name=payload.name.strip(),
        command=payload.command.strip(),
        args=[a for a in payload.args],
        default_risk_level=payload.default_risk_level,
        enabled=True,
        status="registered",
        tools_count=0,
        last_error=None,
        last_synced_at=None,
        created_at=now,
    )
    with connect_db() as connection:
        connection.execute(
            """
            INSERT INTO mcp_servers
                (id, name, command, args_json, default_risk_level, enabled, status,
                 tools_count, last_error, last_synced_at, created_at)
            VALUES (?, ?, ?, ?, ?, 1, 'registered', 0, NULL, NULL, ?)
            """,
            (
                record.id,
                record.name,
                record.command,
                json.dumps(record.args),
                record.default_risk_level,
                record.created_at,
            ),
        )
    return record
