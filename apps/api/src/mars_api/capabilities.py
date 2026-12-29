from __future__ import annotations

import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from mars_api.policy import RiskLevel

CapabilityCategory = Literal[
    "system_service",
    "cli_tool",
    "ai_agent",
    "desktop_app",
    "integration",
]
CapabilityStatus = Literal[
    "available",
    "enabled",
    "installed",
    "disabled",
    "not_configured",
    "not_connected",
    "missing",
]
GapStatus = Literal["satisfied", "installed_unconnected", "disconnected", "missing"]


class CapabilityItem(BaseModel):
    id: str
    name: str
    category: CapabilityCategory
    status: CapabilityStatus
    version: str | None = None
    risk_level: RiskLevel
    detail: str
    source: Literal["runtime", "host_probe"]
    connector_ready: bool = False
    install_hint: str | None = None
    aliases: list[str] = []


class CapabilityCatalog(BaseModel):
    state: Literal["ready", "partial", "not_connected"]
    message: str
    host_os: str
    host_arch: str
    scanned_at: str
    summary: dict[str, int]
    items: list[CapabilityItem]


class CapabilityGap(BaseModel):
    requirement: str
    status: GapStatus
    matched_capability_id: str | None = None
    matched_name: str | None = None
    version: str | None = None
    detail: str
    recommendation: str


class CapabilityGapReport(BaseModel):
    scanned_at: str
    total_required: int
    satisfied_count: int
    installed_unconnected_count: int
    disconnected_count: int
    missing_count: int
    gaps: list[CapabilityGap]


@dataclass(frozen=True)
class CliProbe:
    id: str
    name: str
    binary: str
    version_args: tuple[str, ...]
    category: CapabilityCategory
    risk_level: RiskLevel
    detail: str
    install_hint: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class AppProbe:
    id: str
    name: str
    bundle: str
    category: CapabilityCategory
    risk_level: RiskLevel
    detail: str
    install_hint: str
    aliases: tuple[str, ...]


CLI_PROBES: tuple[CliProbe, ...] = (
    CliProbe("git", "Git", "git", ("--version",), "cli_tool", "R2", "Version control and isolated Git worktree support.", "Install Xcode Command Line Tools or `brew install git`.", ("git", "version control", "source control", "worktree")),
    CliProbe("python3", "Python 3", "python3", ("--version",), "cli_tool", "R1", "Local Python runtime for backend and scripting workflows.", "Install via `brew install python` or uv.", ("python", "python3", "scripting")),
    CliProbe("uv", "uv", "uv", ("--version",), "cli_tool", "R2", "Fast Python environment and package manager.", "Install via `brew install uv`.", ("uv", "python packaging")),
    CliProbe("node", "Node.js", "node", ("--version",), "cli_tool", "R1", "JavaScript runtime for desktop UI and tooling.", "Install via `brew install node`.", ("node", "nodejs", "javascript", "npm")),
    CliProbe("brew", "Homebrew", "brew", ("--version",), "cli_tool", "R2", "macOS package manager (requires explicit approval before installs).", "Install from brew.sh after reviewing installation steps.", ("homebrew", "brew", "package manager")),
    CliProbe("docker", "Docker CLI", "docker", ("--version",), "cli_tool", "R2", "Container runtime CLI for isolated execution.", "Install Docker Desktop for macOS.", ("docker", "container", "sandbox")),
    CliProbe("ffmpeg", "FFmpeg", "ffmpeg", ("-version",), "cli_tool", "R1", "Local audio and video processing, inspection, and montage rendering.", "Install via `brew install ffmpeg`.", ("ffmpeg", "video", "audio", "media", "montage", "transcode")),
    CliProbe("soffice", "LibreOffice CLI", "soffice", ("--version",), "cli_tool", "R1", "Document conversion and office file automation.", "Install via `brew install --cask libreoffice`.", ("libreoffice", "soffice", "document conversion", "office", "pdf export")),
    CliProbe("ollama", "Ollama", "ollama", ("--version",), "ai_agent", "R1", "Optional local model runner (not enabled by default).", "Install from ollama.com if offline local models are needed.", ("ollama", "local llm", "local model", "qwen")),
    CliProbe("claude_cli", "Claude Code CLI", "claude", ("--version",), "ai_agent", "R2", "External coding agent CLI candidate for future orchestration.", "Install Claude Code CLI from Anthropic if desired.", ("claude code", "claude cli", "coding agent")),
    CliProbe("codex_cli", "Codex CLI", "codex", ("--version",), "ai_agent", "R2", "External coding agent CLI candidate for future orchestration.", "Install OpenAI Codex CLI if desired.", ("codex", "codex cli", "coding agent")),
    CliProbe("opencode_cli", "OpenCode CLI", "opencode", ("--version",), "ai_agent", "R2", "External open-source coding agent CLI candidate.", "Install OpenCode CLI if desired.", ("opencode", "coding agent")),
    CliProbe("aider_cli", "Aider CLI", "aider", ("--version",), "ai_agent", "R2", "External pair-programming CLI candidate.", "Install Aider via `uv tool install aider-chat` if desired.", ("aider", "coding agent")),
    CliProbe("playwright_cli", "Playwright CLI", "playwright", ("--version",), "cli_tool", "R2", "Browser automation runtime for isolated web tasks.", "Install Playwright via npm or uv when browser automation is needed.", ("playwright", "browser automation", "browser", "web scraping", "web automation")),
)

APP_PROBES: tuple[AppProbe, ...] = (
    AppProbe("davinci_resolve", "DaVinci Resolve", "DaVinci Resolve.app", "desktop_app", "R2", "Advanced video editing, colour grading, and timeline production.", "Available from Blackmagic Design.", ("davinci", "davinci resolve", "video editing", "video editor", "montage", "colour grading")),
    AppProbe("docker_desktop", "Docker Desktop", "Docker.app", "desktop_app", "R2", "macOS host app for isolated Linux containers.", "Available from docker.com.", ("docker desktop", "container")),
    AppProbe("vscode", "Visual Studio Code", "Visual Studio Code.app", "desktop_app", "R2", "Code editor and workspace IDE.", "Install via `brew install --cask visual-studio-code`.", ("vscode", "vs code", "visual studio code", "ide", "code editor")),
    AppProbe("libreoffice_app", "LibreOffice", "LibreOffice.app", "desktop_app", "R1", "Office suite for documents, spreadsheets, and presentations.", "Install via `brew install --cask libreoffice`.", ("libreoffice", "documents", "spreadsheet", "presentation")),
    AppProbe("ollama_app", "Ollama App", "Ollama.app", "desktop_app", "R1", "Desktop host for optional local language models.", "Available from ollama.com.", ("ollama app", "local model")),
    AppProbe("opencode_app", "OpenCode App", "OpenCode.app", "desktop_app", "R2", "Desktop coding agent application.", "Available from opencode.ai.", ("opencode app", "coding agent")),
    AppProbe("claude_app", "Claude Desktop", "Claude.app", "desktop_app", "R1", "Desktop AI assistant application.", "Available from claude.ai.", ("claude desktop", "claude app")),
    AppProbe("chatgpt_app", "ChatGPT Desktop", "ChatGPT.app", "desktop_app", "R1", "Desktop AI assistant application.", "Available from openai.com.", ("chatgpt", "chatgpt desktop")),
    AppProbe("gemini_app", "Gemini Desktop", "Gemini.app", "desktop_app", "R1", "Desktop AI assistant application.", "Available from Google.", ("gemini desktop", "gemini app")),
    AppProbe("chrome_app", "Google Chrome", "Google Chrome.app", "desktop_app", "R2", "Web browser usable as a future automation target.", "Install via `brew install --cask google-chrome`.", ("chrome", "google chrome", "web browser")),
    AppProbe("figma_app", "Figma", "Figma.app", "desktop_app", "R2", "UI design and design-system collaboration tool.", "Available from figma.com or via official REST API.", ("figma", "design", "ui design", "wireframe", "design system")),
    AppProbe("framer_app", "Framer", "Framer.app", "desktop_app", "R3", "Website design, CMS, and publishing platform.", "Available from framer.com or web API.", ("framer", "website", "site builder", "publish website")),
    AppProbe("slack_app", "Slack", "Slack.app", "integration", "R3", "Team messaging platform (requires official Slack API connector).", "Install from slack.com; connect via Slack API/OAuth.", ("slack", "messaging", "channels", "chat")),
    AppProbe("discord_app", "Discord", "Discord.app", "integration", "R3", "Community messaging platform (requires official Discord connector).", "Install from discord.com; connect via Discord bot/API.", ("discord", "messaging", "community")),
    AppProbe("whatsapp_app", "WhatsApp", "WhatsApp.app", "integration", "R3", "Personal app detected; automation targets official WhatsApp Business Platform only.", "Use official WhatsApp Business Platform API for approved messaging.", ("whatsapp", "whatsapp business", "messaging")),
)

KNOWN_INTEGRATION_STUBS: tuple[dict[str, str | tuple[str, ...]], ...] = (
    {"id": "gmail", "name": "Gmail", "detail": "Email search, reading, drafting, and approval-gated sending.", "aliases": ("gmail", "email", "mail", "inbox")},
    {"id": "google_calendar", "name": "Google Calendar", "detail": "Calendar events, availability checks, and scheduling.", "aliases": ("calendar", "google calendar", "schedule", "meeting", "events")},
    {"id": "github", "name": "GitHub", "detail": "Repositories, issues, pull requests, and CI monitoring.", "aliases": ("github", "pull request", "pr", "issues", "ci")},
    {"id": "notion", "name": "Notion", "detail": "Pages, documentation, and database lookups.", "aliases": ("notion", "wiki", "notes", "knowledge base")},
    {"id": "web_research", "name": "Web Research", "detail": "Live web search, source retrieval, and citation verification.", "aliases": ("web search", "research", "internet search", "search web", "arxiv", "academic research", "citations")},
)

_CACHE_TTL_SECONDS = 60.0
_cached_host_items: list[CapabilityItem] | None = None
_cached_host_time: float = 0.0
_cached_scanned_at: str = ""


def _clean_version(raw: str) -> str | None:
    for line in raw.splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        if cleaned:
            return cleaned[:80]
    return None


def _probe_cli(probe: CliProbe) -> CapabilityItem:
    resolved = shutil.which(probe.binary)
    if not resolved:
        return CapabilityItem(
            id=probe.id,
            name=probe.name,
            category=probe.category,
            status="missing",
            version=None,
            risk_level=probe.risk_level,
            detail=probe.detail,
            source="host_probe",
            connector_ready=False,
            install_hint=probe.install_hint,
            aliases=list(probe.aliases),
        )
    version: str | None = None
    try:
        completed = subprocess.run(
            [resolved, *probe.version_args],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
            shell=False,
        )
        version = _clean_version(completed.stdout or completed.stderr)
    except (OSError, subprocess.SubprocessError):
        version = None
    return CapabilityItem(
        id=probe.id,
        name=probe.name,
        category=probe.category,
        status="installed",
        version=version,
        risk_level=probe.risk_level,
        detail=f"{probe.detail} Installed locally; no M.A.R.S execution connector is wired yet.",
        source="host_probe",
        connector_ready=False,
        install_hint=None,
        aliases=list(probe.aliases),
    )


def _probe_app(probe: AppProbe, app_dirs: tuple[Path, ...]) -> CapabilityItem:
    found = any((app_dir / probe.bundle).exists() for app_dir in app_dirs)
    return CapabilityItem(
        id=probe.id,
        name=probe.name,
        category=probe.category,
        status="installed" if found else "missing",
        version=None,
        risk_level=probe.risk_level,
        detail=(
            f"{probe.detail} Detected on this Mac; no automated connector is registered yet."
            if found
            else f"{probe.detail} Not detected in /Applications."
        ),
        source="host_probe",
        connector_ready=False,
        install_hint=None if found else probe.install_hint,
        aliases=list(probe.aliases),
    )


def probe_host_capabilities(*, force_refresh: bool = False) -> tuple[list[CapabilityItem], str]:
    """Run read-only allowlisted probes for local CLI tools and desktop applications."""
    global _cached_host_items, _cached_host_time, _cached_scanned_at
    now_monotonic = time.monotonic()
    if (
        not force_refresh
        and _cached_host_items is not None
        and (now_monotonic - _cached_host_time) < _CACHE_TTL_SECONDS
    ):
        return _cached_host_items, _cached_scanned_at

    items: list[CapabilityItem] = [_probe_cli(probe) for probe in CLI_PROBES]
    app_dirs = (Path("/Applications"), Path.home() / "Applications")
    if platform.system() == "Darwin":
        items.extend(_probe_app(probe, app_dirs) for probe in APP_PROBES)

    scanned_at = datetime.now(UTC).isoformat()
    _cached_host_items = items
    _cached_host_time = now_monotonic
    _cached_scanned_at = scanned_at
    return items, scanned_at


def discover_capabilities(
    *,
    model_configured: bool,
    active_provider: str,
    active_model: str,
    remote_token_configured: bool,
    emergency_stop: bool = False,
    force_refresh: bool = False,
    include_host_probes: bool = True,
) -> CapabilityCatalog:
    """Build the full CapabilityCatalog combining runtime services and host probes."""
    runtime_items: list[CapabilityItem] = [
        CapabilityItem(
            id="local_task_intake",
            name="Local task intake",
            category="system_service",
            status="available",
            risk_level="R0",
            detail="Requests, projects, files, memories, and attachments can be stored locally.",
            source="runtime",
            connector_ready=True,
            aliases=["task", "intake", "local storage", "workspace", "memory", "notes"],
        ),
        CapabilityItem(
            id="supervisor_planning",
            name="Supervisor intent & planning",
            category="system_service",
            status="disabled" if emergency_stop else ("available" if model_configured else "not_configured"),
            risk_level="R1",
            detail=(
                "Paused by emergency stop. Resume from the Control Room to generate plans."
                if emergency_stop
                else (
                    f"Open-domain intent interpretation and DAG planning via {active_provider} ({active_model}). Plans only; does not execute tasks."
                    if model_configured
                    else "Configure Gemini, NVIDIA NIM, or Groq fallback to interpret intent and generate plans."
                )
            ),
            source="runtime",
            connector_ready=model_configured and not emergency_stop,
            aliases=["supervisor", "planning", "plan", "intent", "reasoning", "analysis", "summarisation", "summary"],
        ),
        CapabilityItem(
            id="model_gateway",
            name="Model text generation",
            category="system_service",
            status="disabled" if emergency_stop else ("available" if model_configured else "not_configured"),
            risk_level="R1",
            detail=(
                "Paused by emergency stop."
                if emergency_stop
                else f"{active_provider} · {active_model}"
            ),
            source="runtime",
            connector_ready=model_configured and not emergency_stop,
            aliases=["llm", "model", "text generation", "gemini", "nvidia", "groq", "writing", "drafting"],
        ),
        CapabilityItem(
            id="policy_engine",
            name="Policy engine (R0–R4)",
            category="system_service",
            status="available",
            risk_level="R0",
            detail="Independently classifies risk levels, blocks R4 operations, and creates bound approval requests for R3 steps.",
            source="runtime",
            connector_ready=True,
            aliases=["policy", "governance", "security", "risk"],
        ),
        CapabilityItem(
            id="approval_inbox",
            name="Approval inbox",
            category="system_service",
            status="available",
            risk_level="R0",
            detail="Stores single-use, hash-bound approval requests and decisions; decisions do not execute actions yet.",
            source="runtime",
            connector_ready=True,
            aliases=["approval", "approvals", "human review"],
        ),
        CapabilityItem(
            id="private_remote_api",
            name="Private remote API",
            category="system_service",
            status="enabled" if remote_token_configured else "disabled",
            risk_level="R0",
            detail=(
                "Bearer authentication is configured; use Tailscale Serve for HTTPS mobile access."
                if remote_token_configured
                else "Set MARS_REMOTE_API_TOKEN before exposing the API through Tailscale."
            ),
            source="runtime",
            connector_ready=remote_token_configured,
            aliases=["remote", "tailscale", "mobile api"],
        ),
        CapabilityItem(
            id="task_execution",
            name="Task execution",
            category="system_service",
            status="not_connected",
            risk_level="R2",
            detail="Planned task nodes are saved for review; the agent execution runtime is not connected yet.",
            source="runtime",
            connector_ready=False,
            aliases=["execution", "execute", "automation", "runner"],
        ),
        CapabilityItem(
            id="application_integrations",
            name="Application integrations",
            category="integration",
            status="not_connected",
            risk_level="R3",
            detail="No external application connectors or MCP servers are registered.",
            source="runtime",
            connector_ready=False,
            aliases=["integrations", "mcp", "connectors", "oauth", "api"],
        ),
    ]

    integration_items = [
        CapabilityItem(
            id=str(entry["id"]),
            name=str(entry["name"]),
            category="integration",
            status="not_connected",
            risk_level="R3" if entry["id"] != "web_research" else "R0",
            detail=str(entry["detail"]),
            source="runtime",
            connector_ready=False,
            aliases=list(entry["aliases"]),
        )
        for entry in KNOWN_INTEGRATION_STUBS
    ]

    host_items: list[CapabilityItem] = []
    scanned_at = datetime.now(UTC).isoformat()
    if include_host_probes:
        host_items, scanned_at = probe_host_capabilities(force_refresh=force_refresh)

    all_items = [*runtime_items, *integration_items, *host_items]
    summary = {
        "total": len(all_items),
        "available": sum(1 for item in all_items if item.status in {"available", "enabled"}),
        "installed": sum(1 for item in all_items if item.status == "installed"),
        "not_connected": sum(1 for item in all_items if item.status in {"not_connected", "not_configured", "disabled"}),
        "missing": sum(1 for item in all_items if item.status == "missing"),
    }
    return CapabilityCatalog(
        state="partial",
        message=(
            "This registry reports live runtime readiness and read-only host discovery; "
            "it does not authorize or execute actions."
        ),
        host_os=platform.system(),
        host_arch=platform.machine(),
        scanned_at=scanned_at,
        summary=summary,
        items=all_items,
    )


def _normalize_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _match_capability(requirement: str, items: list[CapabilityItem]) -> CapabilityItem | None:
    target = _normalize_token(requirement)
    if not target:
        return None
    target_words = set(target.split())

    # 1. Exact ID or name match
    for item in items:
        if target in {_normalize_token(item.id), _normalize_token(item.name)}:
            return item
    # 2. Exact alias match
    for item in items:
        if any(target == _normalize_token(alias) for alias in item.aliases):
            return item
    # 3. Substring / significant token overlap (prefer available/installed over missing)
    candidates: list[tuple[int, int, CapabilityItem]] = []
    status_rank = {
        "available": 4,
        "enabled": 4,
        "installed": 3,
        "not_connected": 2,
        "not_configured": 2,
        "disabled": 1,
        "missing": 0,
    }
    for item in items:
        phrases = [item.id, item.name, *item.aliases]
        best_score = 0
        for phrase in phrases:
            normalized = _normalize_token(phrase)
            if not normalized:
                continue
            if normalized in target or target in normalized:
                best_score = max(best_score, len(normalized))
                continue
            phrase_words = set(normalized.split())
            overlap = target_words & phrase_words
            if overlap and len(overlap) == len(phrase_words):
                best_score = max(best_score, len(" ".join(overlap)))
        if best_score >= 3:
            candidates.append((best_score, status_rank.get(item.status, 0), item))
    if not candidates:
        return None
    candidates.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    return candidates[0][2]


def analyze_capability_gaps(requirements: list[str], catalog: CapabilityCatalog) -> CapabilityGapReport:
    """Compare required capabilities against the discovered catalog and report gaps truthfully."""
    seen: set[str] = set()
    gaps: list[CapabilityGap] = []
    for raw_req in requirements:
        req = raw_req.strip()
        if not req:
            continue
        key = _normalize_token(req)
        if not key or key in seen:
            continue
        seen.add(key)

        match = _match_capability(req, catalog.items)
        if match is None:
            gaps.append(
                CapabilityGap(
                    requirement=req,
                    status="missing",
                    detail="No matching M.A.R.S service, installed tool, or connector was detected.",
                    recommendation=(
                        "Evaluate an official API, MCP server, or trusted local tool and approve installation "
                        "through a future Extension Manager flow."
                    ),
                )
            )
            continue

        if match.status in {"available", "enabled"}:
            gaps.append(
                CapabilityGap(
                    requirement=req,
                    status="satisfied",
                    matched_capability_id=match.id,
                    matched_name=match.name,
                    version=match.version,
                    detail=match.detail,
                    recommendation="Ready for planning and local intake.",
                )
            )
        elif match.status == "installed":
            gaps.append(
                CapabilityGap(
                    requirement=req,
                    status="installed_unconnected",
                    matched_capability_id=match.id,
                    matched_name=match.name,
                    version=match.version,
                    detail=f"{match.name} is installed locally{f' ({match.version})' if match.version else ''}, but no M.A.R.S connector is wired yet.",
                    recommendation=f"Build or approve a scoped {match.name} adapter in the Tool Broker before executing this step.",
                )
            )
        elif match.status == "missing":
            gaps.append(
                CapabilityGap(
                    requirement=req,
                    status="missing",
                    matched_capability_id=match.id,
                    matched_name=match.name,
                    detail=f"{match.name} was not detected on this host.",
                    recommendation=match.install_hint or f"Review and approve installing {match.name} before proceeding.",
                )
            )
        else:
            gaps.append(
                CapabilityGap(
                    requirement=req,
                    status="disconnected",
                    matched_capability_id=match.id,
                    matched_name=match.name,
                    detail=match.detail,
                    recommendation=(
                        f"Configure or connect {match.name} in Integrations before executing steps that depend on it."
                    ),
                )
            )

    return CapabilityGapReport(
        scanned_at=catalog.scanned_at,
        total_required=len(gaps),
        satisfied_count=sum(1 for g in gaps if g.status == "satisfied"),
        installed_unconnected_count=sum(1 for g in gaps if g.status == "installed_unconnected"),
        disconnected_count=sum(1 for g in gaps if g.status == "disconnected"),
        missing_count=sum(1 for g in gaps if g.status == "missing"),
        gaps=gaps,
    )
