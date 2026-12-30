from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.policy import RiskLevel, classify_step_risk

ToolExecutionStatus = Literal["succeeded", "failed", "blocked", "approval_required"]


class ToolDefinition(BaseModel):
    name: str
    connector_id: str
    description: str
    risk_level: RiskLevel
    input_schema: dict[str, Any]
    source: Literal["builtin", "mcp"] = "builtin"
    enabled: bool = True


class ToolExecuteRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = Field(default=None, max_length=80)
    approval_id: str | None = Field(default=None, max_length=80)
    actor: str = Field(default="user", max_length=80)


class ToolCallRecord(BaseModel):
    id: str
    tool_name: str
    connector_id: str
    task_id: str | None = None
    approval_id: str | None = None
    actor: str
    risk_level: RiskLevel
    status: ToolExecutionStatus
    action_hash: str
    arguments_summary: str
    output_summary: str
    error: str | None = None
    duration_ms: int = 0
    created_at: str


class ToolExecuteResult(BaseModel):
    call: ToolCallRecord
    output: Any | None = None
    untrusted: bool = True


@dataclass(frozen=True)
class RegisteredTool:
    definition: ToolDefinition
    handler: Callable[[dict[str, Any]], Any]


def compute_tool_action_hash(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    task_id: str | None = None,
) -> str:
    canonical = json.dumps(
        {
            "tool_name": tool_name.strip(),
            "arguments": arguments,
            "task_id": task_id or "",
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _truncate_json_summary(value: Any, limit: int = 800) -> str:
    try:
        rendered = json.dumps(value, ensure_ascii=False, default=str)
    except TypeError:
        rendered = str(value)
    return rendered[:limit]


class ToolBroker:
    """Central policy-enforced broker through which every tool call (built-in or MCP) must pass."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, definition: ToolDefinition, handler: Callable[[dict[str, Any]], Any]) -> None:
        self._tools[definition.name] = RegisteredTool(definition=definition, handler=handler)

    def unregister_by_connector(self, connector_id: str) -> None:
        to_remove = [
            name for name, entry in self._tools.items() if entry.definition.connector_id == connector_id
        ]
        for name in to_remove:
            del self._tools[name]

    def list_tools(self) -> list[ToolDefinition]:
        return [entry.definition for entry in sorted(self._tools.values(), key=lambda e: (e.definition.connector_id, e.definition.name))]

    def get_tool(self, name: str) -> RegisteredTool | None:
        return self._tools.get(name)

    def _record_call(
        self,
        connection: sqlite3.Connection,
        *,
        tool_name: str,
        connector_id: str,
        task_id: str | None,
        approval_id: str | None,
        actor: str,
        risk_level: RiskLevel,
        status: ToolExecutionStatus,
        action_hash: str,
        arguments: dict[str, Any],
        output_summary: str,
        error: str | None,
        duration_ms: int,
    ) -> ToolCallRecord:
        now = datetime.now(UTC).isoformat()
        call_id = "CALL-" + uuid4().hex[:12].upper()
        record = ToolCallRecord(
            id=call_id,
            tool_name=tool_name,
            connector_id=connector_id,
            task_id=task_id,
            approval_id=approval_id,
            actor=actor,
            risk_level=risk_level,
            status=status,
            action_hash=action_hash,
            arguments_summary=_truncate_json_summary(arguments, 500),
            output_summary=output_summary[:800],
            error=error[:500] if error else None,
            duration_ms=duration_ms,
            created_at=now,
        )
        connection.execute(
            """
            INSERT INTO tool_calls
                (id, tool_name, connector_id, task_id, approval_id, actor, risk_level, status,
                 action_hash, arguments_summary, output_summary, error, duration_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.tool_name,
                record.connector_id,
                record.task_id,
                record.approval_id,
                record.actor,
                record.risk_level,
                record.status,
                record.action_hash,
                record.arguments_summary,
                record.output_summary,
                record.error,
                record.duration_ms,
                record.created_at,
            ),
        )
        return record

    def execute(
        self,
        request: ToolExecuteRequest,
        *,
        connect_db: Callable[[], sqlite3.Connection],
        emergency_stop_checker: Callable[[sqlite3.Connection], bool],
        audit_recorder: Callable[..., Any],
    ) -> ToolExecuteResult:
        tool_entry = self._tools.get(request.tool_name)
        action_hash = compute_tool_action_hash(
            tool_name=request.tool_name,
            arguments=request.arguments,
            task_id=request.task_id,
        )
        if tool_entry is None:
            with connect_db() as connection:
                call = self._record_call(
                    connection,
                    tool_name=request.tool_name,
                    connector_id="unknown",
                    task_id=request.task_id,
                    approval_id=request.approval_id,
                    actor=request.actor,
                    risk_level="R4",
                    status="blocked",
                    action_hash=action_hash,
                    arguments=request.arguments,
                    output_summary="",
                    error=f"Tool '{request.tool_name}' is not registered in the Tool Broker.",
                    duration_ms=0,
                )
                audit_recorder(
                    connection,
                    event_type="tool.blocked",
                    actor=request.actor,
                    task_id=request.task_id,
                    risk_level="R4",
                    decision="blocked",
                    summary=f"Blocked unregistered tool call: {request.tool_name}",
                )
            return ToolExecuteResult(call=call, output=None, untrusted=True)

        definition = tool_entry.definition
        effective_risk: RiskLevel = classify_step_risk(
            title=definition.name,
            description=definition.description,
            action_target=_truncate_json_summary(request.arguments, 240),
            required_capability=definition.connector_id,
            model_risk_hint=definition.risk_level,
        )

        # Gate 1: Enabled + Emergency stop + R4 hard block + R3 single-use hash-bound approval
        with connect_db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if emergency_stop_checker(connection):
                call = self._record_call(
                    connection,
                    tool_name=definition.name,
                    connector_id=definition.connector_id,
                    task_id=request.task_id,
                    approval_id=request.approval_id,
                    actor=request.actor,
                    risk_level=effective_risk,
                    status="blocked",
                    action_hash=action_hash,
                    arguments=request.arguments,
                    output_summary="",
                    error="Blocked: M.A.R.S emergency stop is active.",
                    duration_ms=0,
                )
                audit_recorder(
                    connection,
                    event_type="tool.blocked",
                    actor=request.actor,
                    task_id=request.task_id,
                    risk_level=effective_risk,
                    decision="emergency_stop",
                    summary=f"Blocked {definition.name} while emergency stop is active.",
                )
                return ToolExecuteResult(call=call, output=None, untrusted=True)

            if not definition.enabled:
                call = self._record_call(
                    connection,
                    tool_name=definition.name,
                    connector_id=definition.connector_id,
                    task_id=request.task_id,
                    approval_id=request.approval_id,
                    actor=request.actor,
                    risk_level=effective_risk,
                    status="blocked",
                    action_hash=action_hash,
                    arguments=request.arguments,
                    output_summary="",
                    error=f"Tool '{definition.name}' is currently disabled.",
                    duration_ms=0,
                )
                return ToolExecuteResult(call=call, output=None, untrusted=True)

            if effective_risk == "R4":
                call = self._record_call(
                    connection,
                    tool_name=definition.name,
                    connector_id=definition.connector_id,
                    task_id=request.task_id,
                    approval_id=request.approval_id,
                    actor=request.actor,
                    risk_level="R4",
                    status="blocked",
                    action_hash=action_hash,
                    arguments=request.arguments,
                    output_summary="",
                    error="Blocked by policy: R4 high-impact operations are prohibited.",
                    duration_ms=0,
                )
                audit_recorder(
                    connection,
                    event_type="tool.blocked",
                    actor="policy_engine",
                    task_id=request.task_id,
                    risk_level="R4",
                    decision="blocked",
                    summary=f"Policy blocked R4 tool call: {definition.name}",
                )
                return ToolExecuteResult(call=call, output=None, untrusted=True)

            if effective_risk == "R3":
                if not request.approval_id:
                    call = self._record_call(
                        connection,
                        tool_name=definition.name,
                        connector_id=definition.connector_id,
                        task_id=request.task_id,
                        approval_id=None,
                        actor=request.actor,
                        risk_level="R3",
                        status="approval_required",
                        action_hash=action_hash,
                        arguments=request.arguments,
                        output_summary="",
                        error="Explicit single-use bound approval is required for R3 tool execution.",
                        duration_ms=0,
                    )
                    audit_recorder(
                        connection,
                        event_type="tool.approval_required",
                        actor="policy_engine",
                        task_id=request.task_id,
                        risk_level="R3",
                        decision="approval_required",
                        summary=f"R3 approval required for tool call: {definition.name}",
                        metadata={"action_hash": action_hash},
                    )
                    return ToolExecuteResult(call=call, output=None, untrusted=True)

                approval_row = connection.execute(
                    "SELECT id, status, action_hash, expires_at, consumed_at, task_id FROM approval_requests WHERE id = ?",
                    (request.approval_id,),
                ).fetchone()
                if approval_row is None or approval_row["status"] != "approved":
                    reason = "Approval record was not found or is not approved."
                    status_code: ToolExecutionStatus = "approval_required"
                elif approval_row["consumed_at"] is not None:
                    reason = "Approval has already been consumed (single-use policy)."
                    status_code = "blocked"
                elif approval_row["task_id"] and approval_row["task_id"] != request.task_id:
                    reason = "Approval is bound to a different task ID."
                    status_code = "blocked"
                elif approval_row["action_hash"] and approval_row["action_hash"] != action_hash:
                    reason = "Approval action hash does not match these exact arguments (tamper protection)."
                    status_code = "blocked"
                elif approval_row["expires_at"] and _is_expired(approval_row["expires_at"]):
                    reason = "Approval has expired."
                    status_code = "blocked"
                else:
                    reason = ""
                    status_code = "succeeded"

                if reason:
                    call = self._record_call(
                        connection,
                        tool_name=definition.name,
                        connector_id=definition.connector_id,
                        task_id=request.task_id,
                        approval_id=request.approval_id,
                        actor=request.actor,
                        risk_level="R3",
                        status=status_code,
                        action_hash=action_hash,
                        arguments=request.arguments,
                        output_summary="",
                        error=reason,
                        duration_ms=0,
                    )
                    audit_recorder(
                        connection,
                        event_type="tool.blocked",
                        actor="policy_engine",
                        task_id=request.task_id,
                        approval_id=request.approval_id,
                        risk_level="R3",
                        decision="rejected",
                        summary=f"Rejected {definition.name}: {reason}",
                    )
                    return ToolExecuteResult(call=call, output=None, untrusted=True)

                # Mark bound approval consumed atomically before executing external effect.
                connection.execute(
                    "UPDATE approval_requests SET consumed_at = ? WHERE id = ?",
                    (datetime.now(UTC).isoformat(), request.approval_id),
                )

        # Gate 2: Execute registered handler outside DB write lock.
        started = time.perf_counter()
        output: Any | None = None
        error_text: str | None = None
        final_status: ToolExecutionStatus = "succeeded"
        try:
            output = tool_entry.handler(request.arguments)
        except Exception as exc:
            final_status = "failed"
            error_text = f"{type(exc).__name__}: {exc}"[:500]
        duration_ms = max(0, int((time.perf_counter() - started) * 1000))

        with connect_db() as connection:
            call = self._record_call(
                connection,
                tool_name=definition.name,
                connector_id=definition.connector_id,
                task_id=request.task_id,
                approval_id=request.approval_id,
                actor=request.actor,
                risk_level=effective_risk,
                status=final_status,
                action_hash=action_hash,
                arguments=request.arguments,
                output_summary=_truncate_json_summary(output, 800) if output is not None else "",
                error=error_text,
                duration_ms=duration_ms,
            )
            audit_recorder(
                connection,
                event_type="tool.completed" if final_status == "succeeded" else "tool.failed",
                actor=request.actor,
                task_id=request.task_id,
                approval_id=request.approval_id,
                risk_level=effective_risk,
                decision=final_status,
                summary=(
                    f"Tool {definition.name} {final_status} in {duration_ms} ms."
                    if final_status == "succeeded"
                    else f"Tool {definition.name} failed: {error_text}"
                ),
            )
        return ToolExecuteResult(call=call, output=output, untrusted=True)


def _is_expired(iso_timestamp: str) -> bool:
    try:
        return datetime.fromisoformat(iso_timestamp) <= datetime.now(UTC)
    except ValueError:
        return True
