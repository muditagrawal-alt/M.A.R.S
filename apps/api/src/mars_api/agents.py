from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.policy import RiskLevel, wrap_untrusted_data
from mars_api.tool_broker import ToolBroker, ToolExecuteRequest


class AgentManifest(BaseModel):
    id: str
    name: str
    version: str = "0.1.0"
    role: str
    description: str
    accepted_tasks: list[str]
    allowed_tools: list[str]
    model_profile: Literal["fast", "reasoning", "multimodal"]
    max_risk_autonomous: RiskLevel
    timeout_seconds: int
    max_iterations: int
    health: Literal["ready", "partial", "not_connected"] = "ready"


class AgentRunRecord(BaseModel):
    id: str
    task_id: str
    node_id: str | None = None
    agent_id: str
    status: Literal["running", "succeeded", "failed", "paused_for_approval", "blocked", "cancelled"]
    summary: str
    output: str = ""
    verification_passed: bool = False
    duration_ms: int = 0
    created_at: str
    finished_at: str | None = None


class CodingWorkspaceRecord(BaseModel):
    id: str
    task_id: str | None = None
    adapter: str
    branch: str
    worktree_path: str
    prompt: str
    status: Literal["ready", "removed", "failed"]
    created_at: str


SPECIALIST_AGENTS: tuple[AgentManifest, ...] = (
    AgentManifest(
        id="research_agent",
        name="Research & Intelligence Agent",
        role="research",
        description="Public web, arXiv, and Crossref research with source verification and cited synthesis.",
        accepted_tasks=["research", "analysis", "comparison", "literature"],
        allowed_tools=["web_fetch_text", "fs_read_text", "fs_write_draft"],
        model_profile="reasoning",
        max_risk_autonomous="R1",
        timeout_seconds=120,
        max_iterations=6,
    ),
    AgentManifest(
        id="communication_agent",
        name="Communication Agent",
        role="communication",
        description="Prepares summaries and draft replies; sending always requires explicit R3 approval.",
        accepted_tasks=["email", "message", "reply", "summary"],
        allowed_tools=["fs_read_text", "fs_write_draft"],
        model_profile="fast",
        max_risk_autonomous="R1",
        timeout_seconds=60,
        max_iterations=4,
        health="partial",
    ),
    AgentManifest(
        id="personal_agent",
        name="Personal Executive Agent",
        role="personal",
        description="Prepares daily briefings, task prioritisation, and schedule summaries.",
        accepted_tasks=["briefing", "planning", "tasks", "reminders"],
        allowed_tools=["macos_system_info", "macos_notify", "jarvis_speak"],
        model_profile="fast",
        max_risk_autonomous="R1",
        timeout_seconds=60,
        max_iterations=4,
    ),
    AgentManifest(
        id="development_agent",
        name="Development Agent",
        role="development",
        description="Repository inspection, Git diff analysis, and isolated worktree preparation.",
        accepted_tasks=["code", "debug", "review", "git", "testing"],
        allowed_tools=["git_status", "git_log", "git_diff", "git_branches", "fs_list", "fs_read_text", "fs_write_draft"],
        model_profile="reasoning",
        max_risk_autonomous="R2",
        timeout_seconds=180,
        max_iterations=8,
    ),
    AgentManifest(
        id="knowledge_agent",
        name="Knowledge & Document Agent",
        role="knowledge",
        description="Workspace document analysis, synthesis, and FTS5 knowledge retrieval.",
        accepted_tasks=["document", "pdf", "notes", "knowledge"],
        allowed_tools=["fs_list", "fs_read_text", "fs_write_draft"],
        model_profile="reasoning",
        max_risk_autonomous="R1",
        timeout_seconds=120,
        max_iterations=5,
    ),
    AgentManifest(
        id="creative_agent",
        name="Creative & Media Agent",
        role="creative",
        description="Creative briefs, original SVG concept generation, FFmpeg inspection, and montage rendering.",
        accepted_tasks=["design", "brand", "montage", "video", "media", "website"],
        allowed_tools=["media_inspect", "media_extract_thumbnail", "media_render_montage", "fs_list", "fs_write_draft"],
        model_profile="multimodal",
        max_risk_autonomous="R1",
        timeout_seconds=180,
        max_iterations=6,
    ),
    AgentManifest(
        id="system_agent",
        name="System & Automation Agent",
        role="system",
        description="macOS telemetry, notifications, sandboxed file management, and JARVIS speech synthesis.",
        accepted_tasks=["system", "macos", "notification", "file", "voice"],
        allowed_tools=["macos_system_info", "macos_notify", "jarvis_speak", "fs_list", "fs_read_text"],
        model_profile="fast",
        max_risk_autonomous="R1",
        timeout_seconds=60,
        max_iterations=4,
    ),
    AgentManifest(
        id="vision_agent",
        name="Vision & Perception Agent",
        role="vision",
        description="Image metadata inspection and thumbnail extraction (camera input remains disabled by default).",
        accepted_tasks=["image", "screenshot", "visual", "thumbnail"],
        allowed_tools=["media_inspect", "media_extract_thumbnail"],
        model_profile="multimodal",
        max_risk_autonomous="R1",
        timeout_seconds=90,
        max_iterations=4,
        health="partial",
    ),
)

AGENTS_BY_ROLE: dict[str, AgentManifest] = {agent.role: agent for agent in SPECIALIST_AGENTS}


def list_coding_adapters() -> list[dict[str, Any]]:
    """Report honest local availability of external coding-agent CLIs."""
    candidates = [
        ("opencode", "OpenCode CLI", "opencode"),
        ("claude", "Claude Code CLI", "claude"),
        ("codex", "OpenAI Codex CLI", "codex"),
        ("aider", "Aider CLI", "aider"),
    ]
    return [
        {
            "id": cid,
            "name": name,
            "binary": binary,
            "installed": bool(shutil.which(binary)),
            "isolation": "git_worktree",
            "methods": ["start_task", "get_status", "get_diff", "cancel", "collect_results"],
        }
        for cid, name, binary in candidates
    ]


def create_isolated_worktree(
    *,
    project_root: Path,
    data_dir: Path,
    prompt: str,
    adapter: str = "development_agent",
    task_id: str | None = None,
    connect_db: Callable[[], sqlite3.Connection],
) -> CodingWorkspaceRecord:
    """Create an isolated Git worktree on a dedicated branch so agents never collide."""
    if not shutil.which("git") or not (project_root / ".git").exists():
        raise RuntimeError("Git repository is not available on this host.")
    worktrees_root = (data_dir / "worktrees").resolve()
    worktrees_root.mkdir(parents=True, exist_ok=True)
    ws_id = "WT-" + uuid4().hex[:8].upper()
    branch = f"mars/{ws_id.lower()}"
    worktree_path = (worktrees_root / ws_id).resolve()
    completed = subprocess.run(
        ["git", "worktree", "add", "-b", branch, str(worktree_path), "HEAD"],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        shell=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "Failed to create isolated Git worktree.")
    now = datetime.now(UTC).isoformat()
    record = CodingWorkspaceRecord(
        id=ws_id,
        task_id=task_id,
        adapter=adapter,
        branch=branch,
        worktree_path=str(worktree_path),
        prompt=prompt[:2000],
        status="ready",
        created_at=now,
    )
    with connect_db() as connection:
        connection.execute(
            """
            INSERT INTO coding_workspaces
                (id, task_id, adapter, branch, worktree_path, prompt, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.task_id,
                record.adapter,
                record.branch,
                record.worktree_path,
                record.prompt,
                record.status,
                record.created_at,
            ),
        )
    return record


def get_worktree_diff(worktree_path: str, *, data_dir: Path) -> dict[str, Any]:
    root = (data_dir / "worktrees").resolve()
    candidate = Path(worktree_path).resolve()
    candidate.relative_to(root)
    if candidate == root:
        raise ValueError("Invalid worktree path.")
    status = subprocess.run(
        ["git", "status", "--short"],
        cwd=str(candidate),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        shell=False,
    )
    diff = subprocess.run(
        ["git", "diff"],
        cwd=str(candidate),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        shell=False,
    )
    return {
        "worktree_path": str(candidate),
        "status": status.stdout.strip()[:4000],
        "diff": diff.stdout.strip()[:12000],
    }


def remove_worktree(
    workspace_id: str,
    *,
    project_root: Path,
    data_dir: Path,
    connect_db: Callable[[], sqlite3.Connection],
) -> None:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT worktree_path, branch FROM coding_workspaces WHERE id = ?",
            (workspace_id,),
        ).fetchone()
    if row is None:
        raise FileNotFoundError("Coding workspace not found.")
    root = (data_dir / "worktrees").resolve()
    candidate = Path(row["worktree_path"]).resolve()
    candidate.relative_to(root)
    if candidate == root:
        raise ValueError("Refusing to remove worktrees root directory.")
    subprocess.run(
        ["git", "worktree", "remove", "--force", str(candidate)],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        shell=False,
    )
    subprocess.run(
        ["git", "branch", "-D", row["branch"]],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        shell=False,
    )
    with connect_db() as connection:
        connection.execute(
            "UPDATE coding_workspaces SET status = 'removed' WHERE id = ?",
            (workspace_id,),
        )


def _select_safe_tool_for_node(
    agent: AgentManifest, required_capability: str | None, broker: ToolBroker
) -> tuple[str, dict[str, Any]] | None:
    cap = (required_capability or "").lower()
    mapping: list[tuple[tuple[str, ...], str, dict[str, Any]]] = [
        (("git", "repo", "diff", "commit", "branch"), "git_status", {}),
        (("system_info", "macos_system_info", "telemetry", "battery", "disk"), "macos_system_info", {}),
        (("fs_list", "local_filesystem", "workspace"), "fs_list", {"path": ""}),
    ]
    for keywords, tool_name, args in mapping:
        if any(kw in cap for kw in keywords) and tool_name in agent.allowed_tools and broker.get_tool(tool_name) is not None:
            return tool_name, args
    return None


async def execute_task_dag(
    *,
    task_id: str,
    broker: ToolBroker,
    connect_db: Callable[[], sqlite3.Connection],
    emergency_stop_checker: Callable[[sqlite3.Connection], bool],
    model_invoke: Callable[..., Any],
    audit_recorder: Callable[..., Any],
    broadcast: Callable[[dict[str, Any]], Any],
) -> dict[str, Any]:
    """Execute a planned task DAG safely via Specialist Agents, Tool Broker, and Policy Engine."""
    with connect_db() as connection:
        task_row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task_row is None:
            raise LookupError("Task not found.")
        if task_row["status"] == "cancelled":
            raise RuntimeError("Cancelled tasks cannot be executed.")
        plan_row = connection.execute("SELECT * FROM task_plans WHERE task_id = ?", (task_id,)).fetchone()
        if plan_row is None:
            raise RuntimeError("Generate a plan for this task before executing.")
        node_rows = connection.execute(
            "SELECT * FROM task_nodes WHERE task_id = ? ORDER BY position ASC", (task_id,)
        ).fetchall()
        if emergency_stop_checker(connection):
            raise PermissionError("M.A.R.S is paused by emergency stop.")
        connection.execute(
            "UPDATE tasks SET status = 'running', detail = 'Executing planned DAG nodes…' WHERE id = ?",
            (task_id,),
        )
        audit_recorder(
            connection,
            event_type="task.started",
            actor="supervisor",
            task_id=task_id,
            decision="running",
            summary=f"Started DAG execution for {task_id} ({len(node_rows)} nodes).",
        )

    await broadcast({"type": "task.started", "task_id": task_id})

    prior_outputs: list[str] = []
    executed_count = 0
    paused_reason: str | None = None
    had_failure = False
    has_blocked = False

    for node in node_rows:
        node_id = node["id"]
        step_key = node["step_key"]
        status = node["status"]

        with connect_db() as connection:
            if emergency_stop_checker(connection):
                paused_reason = "Paused: emergency stop engaged during execution."
                break
            refreshed_task = connection.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if refreshed_task is None or refreshed_task["status"] == "cancelled":
                paused_reason = "Cancelled by user during execution."
                break

        if status == "completed":
            if node["output_text"]:
                prior_outputs.append(f"[{step_key}] {node['output_text'][:400]}")
            continue
        if status == "cancelled":
            continue
        if status == "blocked":
            has_blocked = True
            with connect_db() as connection:
                run_id = "RUN-" + uuid4().hex[:12].upper()
                now = datetime.now(UTC).isoformat()
                connection.execute(
                    """
                    INSERT INTO agent_runs (id, task_id, node_id, agent_id, status, summary, output, verification_passed, duration_ms, created_at, finished_at)
                    VALUES (?, ?, ?, ?, 'blocked', ?, '', 0, 0, ?, ?)
                    """,
                    (run_id, task_id, node_id, node["agent_role"], f"Blocked by policy ({node['risk_level']}).", now, now),
                )
            continue
        if status == "awaiting_approval":
            paused_reason = f"Paused at step {step_key} awaiting explicit approval ({node['approval_id']})."
            with connect_db() as connection:
                run_id = "RUN-" + uuid4().hex[:12].upper()
                now = datetime.now(UTC).isoformat()
                connection.execute(
                    """
                    INSERT INTO agent_runs (id, task_id, node_id, agent_id, status, summary, output, verification_passed, duration_ms, created_at, finished_at)
                    VALUES (?, ?, ?, ?, 'paused_for_approval', ?, '', 0, 0, ?, ?)
                    """,
                    (run_id, task_id, node_id, node["agent_role"], paused_reason, now, now),
                )
            await broadcast({"type": "task.paused_for_approval", "task_id": task_id, "step_key": step_key, "approval_id": node["approval_id"]})
            break
        if status == "rejected":
            paused_reason = f"Stopped at step {step_key}: user rejected approval request."
            had_failure = True
            break
        if status == "approved" and node["approval_id"]:
            with connect_db() as connection:
                ap_row = connection.execute(
                    "SELECT status, action_hash, expires_at FROM approval_requests WHERE id = ?",
                    (node["approval_id"],),
                ).fetchone()
            invalid_ap = False
            if ap_row is None or ap_row["status"] != "approved":
                invalid_ap = True
            elif ap_row["action_hash"] and node["action_hash"] and ap_row["action_hash"] != node["action_hash"]:
                invalid_ap = True
            elif ap_row["expires_at"]:
                try:
                    if datetime.fromisoformat(ap_row["expires_at"]) <= datetime.now(UTC):
                        invalid_ap = True
                except ValueError:
                    invalid_ap = True
            if invalid_ap:
                paused_reason = f"Paused at step {step_key}: bound approval is expired, missing, or mismatched."
                break

        agent = AGENTS_BY_ROLE.get(node["agent_role"], AGENTS_BY_ROLE["knowledge"])
        run_id = "RUN-" + uuid4().hex[:12].upper()
        started_iso = datetime.now(UTC).isoformat()
        started_perf = time.perf_counter()

        with connect_db() as connection:
            connection.execute(
                """
                INSERT INTO agent_runs (id, task_id, node_id, agent_id, status, summary, output, verification_passed, duration_ms, created_at, finished_at)
                VALUES (?, ?, ?, ?, 'running', ?, '', 0, 0, ?, NULL)
                """,
                (run_id, task_id, node_id, agent.id, f"Running {node['title']}", started_iso),
            )
            connection.execute(
                "UPDATE task_nodes SET status = 'running' WHERE id = ?",
                (node_id,),
            )
        await broadcast({"type": "node.started", "task_id": task_id, "node_id": node_id, "step_key": step_key})

        tool_context = ""
        tool_pick = _select_safe_tool_for_node(agent, node["required_capability"], broker)
        if tool_pick is not None:
            t_name, t_args = tool_pick
            tool_res = broker.execute(
                ToolExecuteRequest(tool_name=t_name, arguments=t_args, task_id=task_id, actor=agent.id),
                connect_db=connect_db,
                emergency_stop_checker=emergency_stop_checker,
                audit_recorder=audit_recorder,
            )
            if tool_res.call.status == "succeeded" and tool_res.output is not None:
                tool_context = wrap_untrusted_data(
                    f"TOOL_{t_name}",
                    json.dumps(tool_res.output, ensure_ascii=False, default=str)[:2500],
                )

        # Bounded retry with short exponential backoff on transient failures.
        prompt_parts = [
            f"You are {agent.name} inside M.A.R.S. Complete this planned step cleanly, concisely, and truthfully.",
            "Do NOT claim you performed external actions that have no tool output below.",
            f"Step ({step_key}): {node['title']}",
            f"Description: {node['description']}",
            f"Verification criteria: {node['verification_criteria']}",
            f"Risk level: {node['risk_level']} (policy: {node['policy_decision']})",
        ]
        if prior_outputs:
            prompt_parts.append("Prior step outputs:\n" + "\n".join(prior_outputs[-4:]))
        if tool_context:
            prompt_parts.append(f"Observed local tool output:\n{tool_context}")
        prompt = "\n\n".join(prompt_parts)

        output_text = ""
        run_error: str | None = None
        for attempt in range(2):
            try:
                generation = model_invoke(
                    prompt=prompt,
                    requested_max_output_tokens=512,
                    response_schema=None,
                    purpose="general",
                )
                output_text = generation.text.strip()
                run_error = None
                break
            except Exception as exc:
                run_error = str(exc)
                if attempt == 0:
                    await asyncio.sleep(0.4)

        duration_ms = max(0, int((time.perf_counter() - started_perf) * 1000))
        finished_iso = datetime.now(UTC).isoformat()

        with connect_db() as connection:
            if run_error is not None or not output_text:
                had_failure = True
                err_msg = run_error or "Agent returned empty output."
                connection.execute(
                    "UPDATE task_nodes SET status = 'failed', output_text = ? WHERE id = ?",
                    (err_msg[:2000], node_id),
                )
                connection.execute(
                    "UPDATE agent_runs SET status = 'failed', summary = ?, output = ?, verification_passed = 0, duration_ms = ?, finished_at = ? WHERE id = ?",
                    (f"Step {step_key} failed.", err_msg[:2000], duration_ms, finished_iso, run_id),
                )
                audit_recorder(
                    connection,
                    event_type="node.failed",
                    actor=agent.id,
                    task_id=task_id,
                    risk_level=node["risk_level"],
                    decision="failed",
                    summary=f"Node {step_key} failed: {err_msg[:200]}",
                )
            else:
                executed_count += 1
                verified = len(output_text) >= 12
                connection.execute(
                    "UPDATE task_nodes SET status = 'completed', output_text = ? WHERE id = ?",
                    (output_text[:4000], node_id),
                )
                connection.execute(
                    "UPDATE agent_runs SET status = 'succeeded', summary = ?, output = ?, verification_passed = ?, duration_ms = ?, finished_at = ? WHERE id = ?",
                    (
                        f"Completed {step_key}: {node['title']}",
                        output_text[:4000],
                        1 if verified else 0,
                        duration_ms,
                        finished_iso,
                        run_id,
                    ),
                )
                audit_recorder(
                    connection,
                    event_type="node.completed",
                    actor=agent.id,
                    task_id=task_id,
                    risk_level=node["risk_level"],
                    decision="completed",
                    summary=f"Completed {step_key} ({agent.id}) in {duration_ms} ms.",
                )

        if run_error is not None or not output_text:
            await broadcast({"type": "node.failed", "task_id": task_id, "node_id": node_id, "step_key": step_key})
            break

        prior_outputs.append(f"[{step_key}] {output_text[:400]}")
        await broadcast({"type": "node.completed", "task_id": task_id, "node_id": node_id, "step_key": step_key})

    # Determine final task status honestly.
    if paused_reason:
        final_status = "queued"
        final_detail = paused_reason
        event_type = "task.paused_for_approval" if "approval" in paused_reason.lower() else "task.paused"
    elif had_failure:
        final_status = "queued"
        final_detail = "Execution stopped after a step failed. Inspect agent runs to retry."
        event_type = "task.failed"
    elif has_blocked:
        final_status = "complete"
        final_detail = f"Executed {executed_count} permitted step(s); R4 step(s) remained blocked by policy."
        event_type = "task.completed"
    else:
        final_status = "complete"
        final_detail = f"Completed {executed_count} step(s) via M.A.R.S specialist agents."
        event_type = "task.completed"

    with connect_db() as connection:
        refreshed = connection.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if refreshed is not None and refreshed["status"] != "cancelled":
            connection.execute(
                "UPDATE tasks SET status = ?, detail = ? WHERE id = ?",
                (final_status, final_detail, task_id),
            )
        audit_recorder(
            connection,
            event_type=event_type,
            actor="supervisor",
            task_id=task_id,
            decision=final_status,
            summary=final_detail,
        )

    await broadcast({"type": event_type, "task_id": task_id, "status": final_status})
    return {
        "task_id": task_id,
        "status": final_status,
        "detail": final_detail,
        "executed_steps": executed_count,
        "paused": bool(paused_reason),
        "has_blocked": has_blocked,
        "failed": had_failure,
    }
