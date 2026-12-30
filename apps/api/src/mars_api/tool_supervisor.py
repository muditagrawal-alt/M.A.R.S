from __future__ import annotations

import os
import platform
import shutil
import signal
import sqlite3
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.policy import RiskLevel, classify_step_risk

ToolMode = Literal["cli_headless", "app_handoff", "url_handoff"]
SessionStatus = Literal["queued", "running", "succeeded", "failed", "awaiting_user", "cancelled"]


class ExternalToolInfo(BaseModel):
    id: str
    name: str
    category: Literal["ai_assistant", "coding_agent", "design_web", "video_cinema", "dev_platform", "local_ai"]
    available: bool
    running_now: bool
    running_pids: list[int] = Field(default_factory=list)
    mode: ToolMode
    binary_or_app: str | None = None
    official_url: str | None = None
    capabilities: list[str]
    how_mars_communicates: str
    risk_level: RiskLevel = "R2"


class ExternalToolSessionRecord(BaseModel):
    id: str
    tool_id: str
    mode: ToolMode
    prompt: str
    cwd: str | None = None
    status: SessionStatus
    pid: int | None = None
    stdout_tail: str = ""
    stderr_tail: str = ""
    exit_code: int | None = None
    clipboard_copied: bool = False
    summary: str = ""
    created_at: str
    updated_at: str
    finished_at: str | None = None


class ExternalToolDispatchRequest(BaseModel):
    tool_id: str = Field(min_length=1, max_length=64)
    prompt: str = Field(min_length=1, max_length=8000)
    cwd: str | None = Field(default=None, max_length=500)
    timeout_seconds: int = Field(default=180, ge=10, le=900)
    target_url: str | None = Field(default=None, max_length=500)
    open_app: bool = True
    approval_id: str | None = Field(default=None, max_length=80)


_MUTATING_CLI_TOOLS = {"opencode", "codex", "claude_code", "aider"}
_SENSITIVE_DIR_PREFIXES = ("/etc", "/System", "/usr", "/bin", "/sbin", "/var", "/private/etc", "/private/var")
_SENSITIVE_HOME_SUBPATHS = (".ssh", ".aws", ".gnupg", ".config/gcloud", "Library/Keychains")
_STRIPPED_ENV_KEYS = {
    "MARS_REMOTE_API_TOKEN",
    "GEMINI_API_KEY",
    "NVIDIA_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "PEXELS_API_KEY",
    "PIXABAY_API_KEY",
}


_ALLOWED_HANDOFF_DOMAINS = (
    "https://framer.com",
    "https://www.framer.com",
    "https://chatgpt.com",
    "https://claude.ai",
    "https://gemini.google.com",
    "https://github.com",
    "https://www.figma.com",
    "https://www.canva.com",
)


def _list_running_processes() -> list[tuple[int, str]]:
    try:
        out = subprocess.run(
            ["ps", "-axo", "pid,command"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
            shell=False,
        )
        rows: list[tuple[int, str]] = []
        for line in (out.stdout or "").splitlines()[1:]:
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and parts[0].isdigit():
                rows.append((int(parts[0]), parts[1]))
        return rows
    except Exception:
        return []


def _matching_pids(procs: list[tuple[int, str]], needles: list[str], exclude: list[str] | None = None) -> list[int]:
    lowered = [n.lower() for n in needles]
    excluded = [e.lower() for e in (exclude or [])]
    matched = [
        pid
        for pid, cmd in procs
        if any(needle in cmd.lower() for needle in lowered)
        and "mars-experience" not in cmd.lower()
        and not any(ex in cmd.lower() for ex in excluded)
    ]
    return matched[:8]


def _resolve_cli(*candidates: str) -> str | None:
    for candidate in candidates:
        if "/" in candidate:
            if Path(candidate).is_file() and os.access(candidate, os.X_OK):
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def _app_path(app_name: str) -> str | None:
    for base in ("/Applications", "/System/Applications"):
        p = Path(base) / f"{app_name}.app"
        if p.exists():
            return str(p)
    return None


def discover_external_tools() -> list[ExternalToolInfo]:
    """Discover installed AI, coding, design, and cinema tools plus live running status."""
    procs = _list_running_processes()

    opencode_bin = _resolve_cli("opencode", "/Applications/OpenCode.app/Contents/Resources/opencode-cli")
    codex_bin = _resolve_cli("codex")
    claude_bin = _resolve_cli("claude")
    aider_bin = _resolve_cli("aider")
    ollama_bin = _resolve_cli("ollama")
    gh_bin = _resolve_cli("gh")
    antigravity_cli = _resolve_cli("antigravity-ide", "/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide")
    vscode_cli = _resolve_cli("code", "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code")
    chatgpt_app = _app_path("ChatGPT")
    claude_app = _app_path("Claude")
    gemini_app = _app_path("Gemini")
    framer_app = _app_path("Framer")
    resolve_app = _app_path("DaVinci Resolve")

    def info(
        *,
        tid: str,
        name: str,
        category: ExternalToolInfo.__annotations__["category"],  # type: ignore[valid-type]
        binary_or_app: str | None,
        available: bool,
        needles: list[str],
        mode: ToolMode,
        official_url: str | None,
        capabilities: list[str],
        how: str,
        risk: RiskLevel,
        exclude: list[str] | None = None,
    ) -> ExternalToolInfo:
        pids = _matching_pids(procs, needles, exclude=exclude)
        return ExternalToolInfo(
            id=tid,
            name=name,
            category=category,
            available=available,
            running_now=bool(pids),
            running_pids=pids,
            mode=mode,
            binary_or_app=binary_or_app,
            official_url=official_url,
            capabilities=capabilities,
            how_mars_communicates=how,
            risk_level=risk,
        )

    return [
        info(
            tid="opencode",
            name="OpenCode CLI",
            category="coding_agent",
            binary_or_app=opencode_bin,
            available=opencode_bin is not None,
            needles=["opencode-cli", "/opencode "],
            mode="cli_headless",
            official_url="https://opencode.ai/docs",
            capabilities=["code_edit", "debug", "refactor", "test_run"],
            how="Runs `opencode-cli run <prompt>` headless with live stdout/stderr streaming & PID cancel.",
            risk="R2",
        ),
        info(
            tid="codex",
            name="OpenAI Codex CLI",
            category="coding_agent",
            binary_or_app=codex_bin,
            available=codex_bin is not None,
            needles=["/bin/codex", "@openai/codex"],
            exclude=["chatgpt.app"],
            mode="cli_headless",
            official_url="https://github.com/openai/codex",
            capabilities=["code_edit", "review", "test_run"],
            how="Runs `codex exec <prompt>` headless inside your workspace/worktree with live log tail.",
            risk="R2",
        ),
        info(
            tid="claude_code",
            name="Claude Code CLI",
            category="coding_agent",
            binary_or_app=claude_bin,
            available=claude_bin is not None,
            needles=["claude-code", "/claude -p", "/claude --print"],
            mode="cli_headless",
            official_url="https://docs.anthropic.com/en/docs/claude-code",
            capabilities=["code_edit", "architecture", "review", "test_run"],
            how="Runs `claude -p <prompt>` headless with live stdout/stderr monitoring & cancel.",
            risk="R2",
        ),
        info(
            tid="aider",
            name="Aider CLI",
            category="coding_agent",
            binary_or_app=aider_bin,
            available=aider_bin is not None,
            needles=["/aider"],
            mode="cli_headless",
            official_url="https://aider.chat/docs/",
            capabilities=["code_edit", "git_commit"],
            how="Runs `aider --yes-always --message <prompt>` inside an isolated Git worktree.",
            risk="R2",
        ),
        info(
            tid="ollama",
            name="Ollama (Local LLM)",
            category="local_ai",
            binary_or_app=ollama_bin,
            available=ollama_bin is not None,
            needles=["ollama serve", "Ollama.app"],
            mode="cli_headless",
            official_url="https://ollama.com/",
            capabilities=["offline_chat", "summarize", "local_code"],
            how="Runs `ollama list` or `ollama run <model> <prompt>` privately on Apple Silicon.",
            risk="R0",
        ),
        info(
            tid="github_gh",
            name="GitHub CLI (gh)",
            category="dev_platform",
            binary_or_app=gh_bin,
            available=gh_bin is not None,
            needles=["/gh "],
            mode="cli_headless",
            official_url="https://cli.github.com/",
            capabilities=["repo_status", "pr_list", "issues", "ci_runs"],
            how="Runs read-only `gh` inspection commands safely (writes/pushes remain approval-gated).",
            risk="R0",
        ),
        info(
            tid="antigravity",
            name="Antigravity IDE",
            category="coding_agent",
            binary_or_app=antigravity_cli or _app_path("Antigravity IDE"),
            available=(antigravity_cli is not None) or (_app_path("Antigravity IDE") is not None),
            needles=["Antigravity IDE.app"],
            mode="app_handoff",
            official_url="https://antigravity.google/",
            capabilities=["ide_open", "prompt_handoff", "process_monitor"],
            how="Copies structured brief to clipboard, opens workspace in Antigravity IDE, and tracks live status.",
            risk="R1",
        ),
        info(
            tid="vscode",
            name="Visual Studio Code",
            category="coding_agent",
            binary_or_app=vscode_cli or _app_path("Visual Studio Code"),
            available=(vscode_cli is not None) or (_app_path("Visual Studio Code") is not None),
            needles=["Visual Studio Code.app"],
            mode="app_handoff",
            official_url="https://code.visualstudio.com/",
            capabilities=["ide_open", "prompt_handoff", "process_monitor"],
            how="Opens workspace/files in VS Code with brief ready on clipboard and live PID status.",
            risk="R1",
        ),
        info(
            tid="chatgpt",
            name="ChatGPT Desktop",
            category="ai_assistant",
            binary_or_app=chatgpt_app,
            available=chatgpt_app is not None,
            needles=["ChatGPT.app"],
            mode="app_handoff",
            official_url="https://chatgpt.com/",
            capabilities=["prompt_handoff", "process_monitor", "skydive_assist"],
            how="Copies prompt to clipboard, focuses ChatGPT.app (or chatgpt.com), and monitors running status.",
            risk="R1",
        ),
        info(
            tid="claude_desktop",
            name="Claude Desktop",
            category="ai_assistant",
            binary_or_app=claude_app,
            available=claude_app is not None,
            needles=["Claude.app"],
            mode="app_handoff",
            official_url="https://claude.ai/",
            capabilities=["prompt_handoff", "process_monitor", "mcp_host"],
            how="Copies prompt to clipboard, opens Claude.app, and tracks live running status.",
            risk="R1",
        ),
        info(
            tid="gemini_desktop",
            name="Gemini Desktop",
            category="ai_assistant",
            binary_or_app=gemini_app,
            available=gemini_app is not None,
            needles=["Gemini.app"],
            mode="app_handoff",
            official_url="https://gemini.google.com/",
            capabilities=["prompt_handoff", "process_monitor"],
            how="Copies prompt to clipboard, opens Gemini.app, and tracks live running status.",
            risk="R1",
        ),
        info(
            tid="framer",
            name="Framer",
            category="design_web",
            binary_or_app=framer_app,
            available=True,  # Available via official web workspace & Framer MCP even if desktop app isn't installed.
            needles=["Framer.app"],
            mode="url_handoff" if framer_app is None else "app_handoff",
            official_url="https://www.framer.com/",
            capabilities=["design_brief_handoff", "mcp_ready", "url_launch", "process_monitor"],
            how="Copies structured site brief, opens Framer app or framer.com (or connect Framer MCP in Integrations).",
            risk="R1",
        ),
        info(
            tid="davinci_resolve",
            name="DaVinci Resolve",
            category="video_cinema",
            binary_or_app=resolve_app,
            available=resolve_app is not None,
            needles=["DaVinci Resolve.app/Contents/MacOS/Resolve"],
            mode="app_handoff",
            official_url="https://www.blackmagicdesign.com/products/davinciresolve",
            capabilities=["fcpxml_import", "edl_import", "color_luts", "process_monitor"],
            how="Exports FCPXML/EDL timelines from M.A.R.S Cinematic Studio and launches DaVinci Resolve.",
            risk="R1",
        ),
    ]


def _copy_to_clipboard(text: str) -> bool:
    if platform.system() != "Darwin" or not shutil.which("pbcopy"):
        return False
    try:
        proc = subprocess.run(
            ["pbcopy"],
            input=text,
            text=True,
            timeout=3,
            check=False,
            shell=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _isolated_cli_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV_KEYS}


def _validate_cwd(cwd: str | None, fallback: Path) -> Path:
    if not cwd or not cwd.strip():
        candidate = fallback.resolve()
    else:
        candidate = Path(cwd.strip()).expanduser().resolve()
    if not candidate.is_dir():
        raise ValueError(f"Working directory does not exist: {candidate}")
    cand_str = str(candidate)
    if cand_str == "/" or any(cand_str == p or cand_str.startswith(p + "/") for p in _SENSITIVE_DIR_PREFIXES):
        raise PermissionError(f"Working directory '{cand_str}' is blocked by security policy.")
    home = Path.home().resolve()
    for sub in _SENSITIVE_HOME_SUBPATHS:
        sens = (home / sub).resolve()
        if candidate == sens or str(candidate).startswith(str(sens) + "/"):
            raise PermissionError("Accessing credential directories is blocked by security policy.")
    return candidate


def _tail(text: str, limit: int = 4000) -> str:
    return text[-limit:] if len(text) > limit else text


def _build_cli_argv(tool: ExternalToolInfo, prompt: str) -> list[str]:
    assert tool.binary_or_app is not None
    binary = tool.binary_or_app
    if tool.id == "opencode":
        return [binary, "run", prompt]
    if tool.id == "codex":
        return [binary, "exec", prompt]
    if tool.id == "claude_code":
        return [binary, "-p", prompt]
    if tool.id == "aider":
        return [binary, "--no-auto-commits", "--message", prompt]
    if tool.id == "ollama":
        # Safe read-only default: ask first installed model or list models.
        listed = subprocess.run(
            [binary, "list"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            shell=False,
        )
        lines = [ln.split()[0] for ln in (listed.stdout or "").splitlines()[1:] if ln.strip()]
        if not lines:
            return [binary, "list"]
        return [binary, "run", lines[0], prompt]
    if tool.id == "github_gh":
        lower = prompt.lower()
        if "pr" in lower or "pull" in lower:
            return [binary, "pr", "list", "--limit", "10"]
        if "issue" in lower:
            return [binary, "issue", "list", "--limit", "10"]
        if "run" in lower or "ci" in lower or "workflow" in lower:
            return [binary, "run", "list", "--limit", "10"]
        return [binary, "repo", "list", "--limit", "15"]
    raise ValueError(f"Tool '{tool.id}' does not support headless CLI execution.")


def _row_to_session(row: sqlite3.Row) -> ExternalToolSessionRecord:
    return ExternalToolSessionRecord(
        id=row["id"],
        tool_id=row["tool_id"],
        mode=row["mode"],
        prompt=row["prompt"],
        cwd=row["cwd"],
        status=row["status"],
        pid=row["pid"],
        stdout_tail=row["stdout_tail"] or "",
        stderr_tail=row["stderr_tail"] or "",
        exit_code=row["exit_code"],
        clipboard_copied=bool(row["clipboard_copied"]),
        summary=row["summary"] or "",
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


def list_external_sessions(connect_db: Callable[[], sqlite3.Connection], limit: int = 40) -> list[ExternalToolSessionRecord]:
    with connect_db() as conn:
        rows = conn.execute(
            "SELECT * FROM external_tool_sessions ORDER BY created_at DESC LIMIT ?",
            (max(1, min(limit, 100)),),
        ).fetchall()
    return [_row_to_session(row) for row in rows]


def dispatch_external_tool(
    *,
    payload: ExternalToolDispatchRequest,
    project_root: Path,
    connect_db: Callable[[], sqlite3.Connection],
    emergency_stop_checker: Callable[[sqlite3.Connection], bool],
    audit_recorder: Callable[..., Any],
) -> ExternalToolSessionRecord:
    with connect_db() as conn:
        if emergency_stop_checker(conn):
            raise PermissionError("M.A.R.S is paused by emergency stop.")

    tools = {t.id: t for t in discover_external_tools()}
    tool = tools.get(payload.tool_id)
    if tool is None:
        raise ValueError(f"Unknown external tool '{payload.tool_id}'.")
    if not tool.available:
        raise RuntimeError(f"{tool.name} is not installed on this Mac.")

    risk = classify_step_risk(
        title=f"Dispatch {tool.name}",
        description=payload.prompt,
        action_target=tool.id,
        required_capability=tool.id,
        model_risk_hint=tool.risk_level,
    )
    if risk == "R4":
        raise PermissionError("Blocked by policy: R4 instructions cannot be dispatched to external tools.")

    session_id = "EXT-" + uuid4().hex[:10].upper()
    now = datetime.now(UTC).isoformat()
    cwd = _validate_cwd(payload.cwd, project_root)

    if tool.mode in {"app_handoff", "url_handoff"}:
        copied = _copy_to_clipboard(payload.prompt)
        launched = False
        summary_parts = []
        if copied:
            summary_parts.append("Brief copied to clipboard")
        if payload.open_app and platform.system() == "Darwin":
            if tool.mode == "url_handoff" or (payload.target_url and tool.id == "framer"):
                url = (payload.target_url or tool.official_url or "").strip()
                if url and any(url.startswith(prefix) for prefix in _ALLOWED_HANDOFF_DOMAINS):
                    proc = subprocess.run(["open", url], check=False, shell=False)
                    launched = proc.returncode == 0
                    if launched:
                        summary_parts.append(f"opened {url}")
            elif tool.id in {"antigravity", "vscode"} and tool.binary_or_app and Path(tool.binary_or_app).is_file():
                proc = subprocess.run([tool.binary_or_app, str(cwd)], check=False, shell=False)
                launched = proc.returncode == 0
                if launched:
                    summary_parts.append(f"opened {cwd.name} in {tool.name}")
            elif tool.binary_or_app:
                app_name = Path(tool.binary_or_app).stem
                proc = subprocess.run(["open", "-a", app_name], check=False, shell=False)
                launched = proc.returncode == 0
                if launched:
                    summary_parts.append(f"launched {app_name}")
        summary = ". ".join(summary_parts) or f"Prepared handoff for {tool.name} (paste from clipboard)."

        with connect_db() as conn:
            conn.execute(
                """
                INSERT INTO external_tool_sessions
                    (id, tool_id, mode, prompt, cwd, status, pid, stdout_tail, stderr_tail,
                     exit_code, clipboard_copied, summary, created_at, updated_at, finished_at)
                VALUES (?, ?, ?, ?, ?, 'awaiting_user', NULL, '', '', NULL, ?, ?, ?, ?, NULL)
                """,
                (session_id, tool.id, tool.mode, payload.prompt, str(cwd), int(copied), summary, now, now),
            )
            audit_recorder(
                conn,
                event_type="external_tool.handoff",
                actor="tool_supervisor",
                risk_level=risk,
                decision="awaiting_user",
                summary=f"Handed off task to {tool.name}: {summary[:100]}",
            )
            row = conn.execute("SELECT * FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()
        assert row is not None
        return _row_to_session(row)

    # HITL gate: mutating headless coding CLIs and any R3 prompt require explicit single-use bound approval.
    needs_hitl = (tool.mode == "cli_headless" and tool.id in _MUTATING_CLI_TOOLS) or risk == "R3"
    if tool.mode == "cli_headless" and needs_hitl:
        from datetime import timedelta
        from mars_api.tool_broker import compute_tool_action_hash

        action_hash = compute_tool_action_hash(
            tool_name=f"external:{tool.id}",
            arguments={"prompt": payload.prompt, "cwd": str(cwd)},
        )
        if not payload.approval_id:
            approval_id = "APR-" + uuid4().hex[:12].upper()
            expires = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
            with connect_db() as conn:
                conn.execute(
                    """
                    INSERT INTO approval_requests
                        (id, title, detail, source, task_id, status, created_at, updated_at,
                         risk_level, action_hash, bound_target, expires_at, consumed_at)
                    VALUES (?, ?, ?, 'Tool Supervisor', NULL, 'pending', ?, ?, 'R3', ?, ?, ?, NULL)
                    """,
                    (
                        approval_id,
                        f"Run {tool.name} in {cwd.name}"[:160],
                        f"Tool: {tool.id}\nDirectory: {cwd}\nPrompt:\n{payload.prompt[:1200]}",
                        now,
                        now,
                        action_hash,
                        tool.id,
                        expires,
                    ),
                )
                audit_recorder(
                    conn,
                    event_type="external_tool.approval_required",
                    actor="policy_engine",
                    approval_id=approval_id,
                    risk_level="R3",
                    decision="approval_required",
                    summary=f"Queued HITL approval {approval_id} before running {tool.name}.",
                )
            raise PermissionError(
                f"HITL approval required before running {tool.name}. Approval {approval_id} queued in Approval Inbox."
            )

        with connect_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            ap_row = conn.execute(
                "SELECT id, status, action_hash, expires_at, consumed_at FROM approval_requests WHERE id = ?",
                (payload.approval_id,),
            ).fetchone()
            if ap_row is None or ap_row["status"] != "approved":
                raise PermissionError("Provided approval_id was not found or is not approved.")
            if ap_row["consumed_at"] is not None:
                raise PermissionError("Approval has already been consumed (single-use policy).")
            if ap_row["action_hash"] != action_hash:
                raise PermissionError("Approval action hash does not match this tool, directory, and prompt.")
            try:
                if not ap_row["expires_at"] or datetime.fromisoformat(ap_row["expires_at"]) <= datetime.now(UTC):
                    raise PermissionError("Approval has expired.")
            except ValueError as exc:
                raise PermissionError("Approval expiry is invalid.") from exc
            conn.execute("UPDATE approval_requests SET consumed_at = ? WHERE id = ?", (now, payload.approval_id))

    # Headless CLI execution with background monitoring & live output tail.
    argv = _build_cli_argv(tool, payload.prompt)
    proc = subprocess.Popen(
        argv,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_isolated_cli_env(),
        shell=False,
        start_new_session=True,
    )
    summary = f"Running {tool.name} (PID {proc.pid}) in {cwd.name}."
    with connect_db() as conn:
        conn.execute(
            """
            INSERT INTO external_tool_sessions
                (id, tool_id, mode, prompt, cwd, status, pid, stdout_tail, stderr_tail,
                 exit_code, clipboard_copied, summary, created_at, updated_at, finished_at)
            VALUES (?, ?, 'cli_headless', ?, ?, 'running', ?, '', '', NULL, 0, ?, ?, ?, NULL)
            """,
            (session_id, tool.id, payload.prompt, str(cwd), proc.pid, summary, now, now),
        )
        audit_recorder(
            conn,
            event_type="external_tool.started",
            actor="tool_supervisor",
            risk_level=risk,
            decision="running",
            summary=f"Started {tool.name} (PID {proc.pid}).",
        )
        row = conn.execute("SELECT * FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()

    def _monitor() -> None:
        stdout_buf: list[str] = []
        stderr_buf: list[str] = []

        def _drain(stream: Any, target: list[str]) -> None:
            if stream is None:
                return
            for line in iter(stream.readline, ""):
                target.append(line)
                if len("".join(target)) > 8000:
                    joined = "".join(target)[-6000:]
                    target.clear()
                    target.append(joined)

        t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_buf), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_buf), daemon=True)
        t_out.start()
        t_err.start()

        deadline = time.monotonic() + payload.timeout_seconds
        timed_out = False
        stopped_by_emergency = False
        while proc.poll() is None:
            with connect_db() as check_conn:
                if emergency_stop_checker(check_conn):
                    stopped_by_emergency = True
            if stopped_by_emergency or time.monotonic() > deadline:
                timed_out = not stopped_by_emergency
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except OSError:
                    pass
                time.sleep(0.6)
                if proc.poll() is None:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except OSError:
                        pass
                break
            now_tick = datetime.now(UTC).isoformat()
            with connect_db() as c:
                c.execute(
                    "UPDATE external_tool_sessions SET stdout_tail = ?, stderr_tail = ?, updated_at = ? WHERE id = ? AND status = 'running'",
                    (_tail("".join(stdout_buf)), _tail("".join(stderr_buf)), now_tick, session_id),
                )
            time.sleep(0.8)

        t_out.join(timeout=2)
        t_err.join(timeout=2)
        rc = proc.returncode
        fin = datetime.now(UTC).isoformat()
        with connect_db() as c:
            cur = c.execute("SELECT status FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()
            if cur is not None and cur["status"] == "cancelled":
                return
            status: SessionStatus = (
                "cancelled" if stopped_by_emergency else ("succeeded" if (not timed_out and rc == 0) else "failed")
            )
            end_summary = (
                f"{tool.name} halted because emergency stop was engaged."
                if stopped_by_emergency
                else (
                    f"{tool.name} timed out after {payload.timeout_seconds}s."
                    if timed_out
                    else f"{tool.name} finished with exit code {rc}."
                )
            )
            c.execute(
                """
                UPDATE external_tool_sessions
                SET status = ?, stdout_tail = ?, stderr_tail = ?, exit_code = ?,
                    summary = ?, updated_at = ?, finished_at = ?
                WHERE id = ?
                """,
                (status, _tail("".join(stdout_buf)), _tail("".join(stderr_buf)), rc, end_summary, fin, fin, session_id),
            )

    threading.Thread(target=_monitor, daemon=True).start()
    assert row is not None
    return _row_to_session(row)


def cancel_external_session(
    *,
    session_id: str,
    connect_db: Callable[[], sqlite3.Connection],
) -> ExternalToolSessionRecord:
    now = datetime.now(UTC).isoformat()
    with connect_db() as conn:
        row = conn.execute("SELECT * FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise LookupError("Session not found.")
        pid = row["pid"]
        if pid and row["status"] == "running":
            try:
                os.killpg(os.getpgid(int(pid)), signal.SIGTERM)
            except OSError:
                pass
        conn.execute(
            "UPDATE external_tool_sessions SET status = 'cancelled', summary = 'Cancelled by user.', updated_at = ?, finished_at = ? WHERE id = ?",
            (now, now, session_id),
        )
        updated = conn.execute("SELECT * FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()
    assert updated is not None
    return _row_to_session(updated)


def complete_external_session(
    *,
    session_id: str,
    note: str,
    connect_db: Callable[[], sqlite3.Connection],
) -> ExternalToolSessionRecord:
    now = datetime.now(UTC).isoformat()
    with connect_db() as conn:
        row = conn.execute("SELECT * FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise LookupError("Session not found.")
        conn.execute(
            "UPDATE external_tool_sessions SET status = 'succeeded', summary = ?, updated_at = ?, finished_at = ? WHERE id = ?",
            (note.strip()[:500] or "Marked completed by user.", now, now, session_id),
        )
        updated = conn.execute("SELECT * FROM external_tool_sessions WHERE id = ?", (session_id,)).fetchone()
    assert updated is not None
    return _row_to_session(updated)
