from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.policy import compute_action_hash

ExtensionProposalStatus = Literal[
    "proposed",
    "approved",
    "installed_verified",
    "rejected",
    "removed",
]


class ExtensionCatalogEntry(BaseModel):
    id: str
    name: str
    binary: str | None = None
    official_url: str
    license: str
    cost: Literal["free_open_source", "free_tier_available"]
    disk_estimate_mb: int
    install_command: str
    uninstall_command: str
    security_notes: str
    capabilities_added: list[str]


class ExtensionProposalRecord(BaseModel):
    id: str
    extension_id: str
    name: str
    official_url: str
    license: str
    cost: str
    disk_estimate_mb: int
    install_command: str
    uninstall_command: str
    security_notes: str
    status: ExtensionProposalStatus
    approval_id: str | None = None
    detected_version: str | None = None
    created_at: str
    updated_at: str


VERIFIED_EXTENSIONS: dict[str, ExtensionCatalogEntry] = {
    "playwright_cli": ExtensionCatalogEntry(
        id="playwright_cli",
        name="Playwright CLI",
        binary="playwright",
        official_url="https://playwright.dev/docs/intro",
        license="Apache-2.0",
        cost="free_open_source",
        disk_estimate_mb=350,
        install_command="npm install -g playwright && playwright install chromium",
        uninstall_command="npm uninstall -g playwright",
        security_notes="Runs isolated browser contexts. Treat all web page content as untrusted data.",
        capabilities_added=["browser_automation", "web_verification", "visual_capture"],
    ),
    "codex_cli": ExtensionCatalogEntry(
        id="codex_cli",
        name="OpenAI Codex CLI",
        binary="codex",
        official_url="https://github.com/openai/codex",
        license="Apache-2.0",
        cost="free_tier_available",
        disk_estimate_mb=120,
        install_command="npm install -g @openai/codex",
        uninstall_command="npm uninstall -g @openai/codex",
        security_notes="Always orchestrate inside an isolated Git worktree with approval before merging.",
        capabilities_added=["coding_agent", "codex_orchestration"],
    ),
    "claude_cli": ExtensionCatalogEntry(
        id="claude_cli",
        name="Claude Code CLI",
        binary="claude",
        official_url="https://docs.anthropic.com/en/docs/claude-code",
        license="Proprietary CLI",
        cost="free_tier_available",
        disk_estimate_mb=140,
        install_command="npm install -g @anthropic-ai/claude-code",
        uninstall_command="npm uninstall -g @anthropic-ai/claude-code",
        security_notes="Requires explicit account auth. Restrict to isolated Git worktrees.",
        capabilities_added=["coding_agent", "claude_code_orchestration"],
    ),
    "opencode_cli": ExtensionCatalogEntry(
        id="opencode_cli",
        name="OpenCode CLI",
        binary="opencode",
        official_url="https://opencode.ai/docs",
        license="MIT",
        cost="free_open_source",
        disk_estimate_mb=95,
        install_command="brew install anomalyco/tap/opencode",
        uninstall_command="brew uninstall opencode",
        security_notes="Open-source coding agent; run only inside isolated Git worktrees.",
        capabilities_added=["coding_agent", "opencode_orchestration"],
    ),
    "aider_cli": ExtensionCatalogEntry(
        id="aider_cli",
        name="Aider CLI",
        binary="aider",
        official_url="https://aider.chat/docs/",
        license="Apache-2.0",
        cost="free_open_source",
        disk_estimate_mb=110,
        install_command="uv tool install aider-chat",
        uninstall_command="uv tool uninstall aider-chat",
        security_notes="Git-aware coding CLI; run only inside isolated Git worktrees.",
        capabilities_added=["coding_agent", "aider_orchestration"],
    ),
    "ffmpeg": ExtensionCatalogEntry(
        id="ffmpeg",
        name="FFmpeg",
        binary="ffmpeg",
        official_url="https://ffmpeg.org/documentation.html",
        license="LGPL/GPL",
        cost="free_open_source",
        disk_estimate_mb=180,
        install_command="brew install ffmpeg",
        uninstall_command="brew uninstall ffmpeg",
        security_notes="Used locally with strict path allowlists and shell=False for media inspection and previews.",
        capabilities_added=["media_inspect", "media_thumbnail", "montage_render"],
    ),
    "docker": ExtensionCatalogEntry(
        id="docker",
        name="Docker CLI",
        binary="docker",
        official_url="https://docs.docker.com/",
        license="Apache-2.0",
        cost="free_open_source",
        disk_estimate_mb=850,
        install_command="brew install --cask docker",
        uninstall_command="brew uninstall --cask docker",
        security_notes="Linux VM sandbox on macOS; does not replace native macOS helpers.",
        capabilities_added=["container_sandbox"],
    ),
    "ollama": ExtensionCatalogEntry(
        id="ollama",
        name="Ollama",
        binary="ollama",
        official_url="https://ollama.com/download",
        license="MIT",
        cost="free_open_source",
        disk_estimate_mb=260,
        install_command="brew install ollama",
        uninstall_command="brew uninstall ollama",
        security_notes="Optional local model runner; models consume significant disk and unified memory.",
        capabilities_added=["local_llm_runner"],
    ),
}


def list_verified_extensions() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for entry in VERIFIED_EXTENSIONS.values():
        installed = bool(entry.binary and shutil.which(entry.binary))
        result.append({**entry.model_dump(), "installed_locally": installed})
    return result


def create_extension_proposal(
    *,
    extension_id: str,
    connect_db: Callable[[], Any],
    audit_recorder: Callable[..., Any],
    approval_columns: str,
) -> tuple[ExtensionProposalRecord, dict[str, Any]]:
    entry = VERIFIED_EXTENSIONS.get(extension_id.strip().lower())
    if entry is None:
        raise ValueError(
            "Extension is not in the verified open-source catalog. Arbitrary installation scripts are rejected."
        )

    now = datetime.now(UTC).isoformat()
    proposal_id = "EXT-" + uuid4().hex[:12].upper()
    approval_id = "APR-" + uuid4().hex[:12].upper()
    expires_at = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
    action_hash = compute_action_hash(
        task_id=proposal_id,
        step_key="install_extension",
        action_target=entry.official_url,
        required_capability=entry.id,
        description=entry.install_command,
    )
    approval_detail = (
        f"Verified extension proposal: {entry.name} ({entry.license}, {entry.cost}).\n"
        f"Official source: {entry.official_url}\n"
        f"Estimated disk: ~{entry.disk_estimate_mb} MB\n"
        f"Install command (run manually after approval): {entry.install_command}\n"
        f"Rollback: {entry.uninstall_command}\n"
        f"Security: {entry.security_notes}"
    )

    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO approval_requests
                (id, title, detail, source, task_id, status, created_at, updated_at,
                 risk_level, action_hash, bound_target, expires_at, consumed_at)
            VALUES (?, ?, ?, 'Extension Manager', NULL, 'pending', ?, ?, 'R2', ?, ?, ?, NULL)
            """,
            (
                approval_id,
                f"Approve extension: {entry.name}",
                approval_detail[:2000],
                now,
                now,
                action_hash,
                entry.official_url[:240],
                expires_at,
            ),
        )
        connection.execute(
            """
            INSERT INTO extension_proposals
                (id, extension_id, name, official_url, license, cost, disk_estimate_mb,
                 install_command, uninstall_command, security_notes, status, approval_id,
                 detected_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, NULL, ?, ?)
            """,
            (
                proposal_id,
                entry.id,
                entry.name,
                entry.official_url,
                entry.license,
                entry.cost,
                entry.disk_estimate_mb,
                entry.install_command,
                entry.uninstall_command,
                entry.security_notes,
                approval_id,
                now,
                now,
            ),
        )
        approval_row = connection.execute(
            f"SELECT {approval_columns} FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
        audit_recorder(
            connection,
            event_type="extension.proposed",
            actor="extension_manager",
            approval_id=approval_id,
            risk_level="R2",
            decision="proposed",
            summary=f"Proposed verified extension {entry.name} ({entry.license}).",
            metadata={"extension_id": entry.id, "proposal_id": proposal_id},
        )
    record = ExtensionProposalRecord(
        id=proposal_id,
        extension_id=entry.id,
        name=entry.name,
        official_url=entry.official_url,
        license=entry.license,
        cost=entry.cost,
        disk_estimate_mb=entry.disk_estimate_mb,
        install_command=entry.install_command,
        uninstall_command=entry.uninstall_command,
        security_notes=entry.security_notes,
        status="proposed",
        approval_id=approval_id,
        detected_version=None,
        created_at=now,
        updated_at=now,
    )
    return record, dict(approval_row) if approval_row is not None else {}
