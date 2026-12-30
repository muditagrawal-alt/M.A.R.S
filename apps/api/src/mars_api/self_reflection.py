from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime, timedelta
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.mcp_client import McpServerCreate, create_mcp_server_record, discover_mcp_tools, register_mcp_server_tools
from mars_api.policy import RiskLevel, compute_action_hash, wrap_untrusted_data
from mars_api.tool_broker import ToolBroker

ProposalKind = Literal["extension", "mcp_server", "custom_agent", "ollama_model", "api_config", "lesson"]
ProposalStatus = Literal["pending_approval", "approved_applied", "needs_manual_action", "rejected", "failed"]

# Strictly vetted, hardcoded allowlists so M.A.R.S can NEVER invent arbitrary shell commands.
VETTED_INSTALLERS: dict[str, dict[str, Any]] = {
    "playwright_cli": {
        "name": "Playwright CLI",
        "binary": "playwright",
        "argv": ["npm", "install", "-g", "playwright"],
        "risk": "R3",
        "official_url": "https://playwright.dev/",
        "keywords": ("playwright", "browser", "scrape", "screenshot", "e2e", "web qa"),
        "reason": "Adds isolated headless browser automation and visual page verification.",
    },
    "codex_cli": {
        "name": "OpenAI Codex CLI",
        "binary": "codex",
        "argv": ["npm", "install", "-g", "@openai/codex"],
        "risk": "R3",
        "official_url": "https://github.com/openai/codex",
        "keywords": ("codex", "openai coding"),
        "reason": "Adds headless OpenAI Codex coding-agent execution inside isolated worktrees.",
    },
    "claude_cli": {
        "name": "Claude Code CLI",
        "binary": "claude",
        "argv": ["npm", "install", "-g", "@anthropic-ai/claude-code"],
        "risk": "R3",
        "official_url": "https://docs.anthropic.com/en/docs/claude-code",
        "keywords": ("claude code", "claude_cli", "anthropic cli"),
        "reason": "Adds headless Claude Code CLI orchestration inside isolated worktrees.",
    },
    "aider_cli": {
        "name": "Aider CLI",
        "binary": "aider",
        "argv": ["uv", "tool", "install", "aider-chat"],
        "risk": "R3",
        "official_url": "https://aider.chat/",
        "keywords": ("aider", "git pair"),
        "reason": "Adds free open-source Git-aware coding agent CLI.",
    },
    "yt_dlp": {
        "name": "yt-dlp",
        "binary": "yt-dlp",
        "argv": ["brew", "install", "yt-dlp"],
        "risk": "R2",
        "official_url": "https://github.com/yt-dlp/yt-dlp",
        "keywords": ("yt-dlp", "youtube", "subtitle fetch", "download clip"),
        "reason": "Fetches metadata, subtitles, and authorized clips from public video URLs.",
    },
    "pandoc": {
        "name": "Pandoc",
        "binary": "pandoc",
        "argv": ["brew", "install", "pandoc"],
        "risk": "R2",
        "official_url": "https://pandoc.org/",
        "keywords": ("pandoc", "docx", "epub", "latex", "markdown convert"),
        "reason": "Adds offline conversion across Markdown, DOCX, PDF, HTML, and slides.",
    },
    "imagemagick": {
        "name": "ImageMagick",
        "binary": "magick",
        "argv": ["brew", "install", "imagemagick"],
        "risk": "R2",
        "official_url": "https://imagemagick.org/",
        "keywords": ("imagemagick", "magick", "batch image", "resize photo", "watermark"),
        "reason": "Unlocks fast batch photo processing, thumbnails, and contact sheets.",
    },
    "blender": {
        "name": "Blender",
        "binary": "blender",
        "argv": ["brew", "install", "--cask", "blender"],
        "risk": "R3",
        "official_url": "https://www.blender.org/",
        "keywords": ("blender", "3d", "vfx", "motion graphics", "cgi"),
        "reason": "Enables scriptable 3D product shots, titles, and VFX rendering.",
    },
}

VETTED_MCP_TEMPLATES: dict[str, dict[str, Any]] = {
    "mcp_filesystem_ro": {
        "name": "MCP Filesystem Bridge",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem"],
        "risk": "R3",
        "keywords": ("filesystem mcp", "obsidian", "local vault", "mcp files"),
        "reason": "Connects an explicit local folder (such as an Obsidian vault) through the Tool Broker under R3 approval.",
    },
    "mcp_memory_graph": {
        "name": "MCP Knowledge Graph Memory",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-memory"],
        "risk": "R3",
        "keywords": ("knowledge graph", "memory mcp", "entity memory"),
        "reason": "Adds persistent structured entity memory via official MCP stdio server (R3 gated).",
    },
}

VETTED_OLLAMA_MODELS: dict[str, dict[str, Any]] = {
    "qwen2.5:7b": {
        "name": "Ollama Qwen 2.5 7B (Local Free LLM)",
        "model": "qwen2.5:7b",
        "risk": "R2",
        "keywords": ("offline", "local model", "ollama", "private llm"),
        "reason": "Provides 100% offline text & coding fallback on Apple Silicon with zero API limits.",
    },
    "llama3.2-vision:11b": {
        "name": "Ollama Llama 3.2 Vision (Local Multimodal)",
        "model": "llama3.2-vision:11b",
        "risk": "R2",
        "keywords": ("local vision", "offline image", "llama vision"),
        "reason": "Enables private offline photo/screenshot inspection on-device.",
    },
}

VETTED_ENV_APIS: dict[str, dict[str, Any]] = {
    "github_token": {
        "env_var": "GITHUB_TOKEN",
        "name": "GitHub Personal Access Token (Read-Only)",
        "official_url": "https://github.com/settings/tokens",
        "keywords": ("github", "pull request", "repo api"),
        "reason": "Connects the built-in read-only GitHub REST connector.",
    },
    "pexels_api": {
        "env_var": "PEXELS_API_KEY",
        "name": "Pexels Free 4K B-Roll API",
        "official_url": "https://www.pexels.com/api/",
        "keywords": ("b-roll", "stock video", "stock photo", "pexels"),
        "reason": "Enables free royalty-free stock footage and photography sourcing for video edits.",
    },
    "groq_rotate": {
        "env_var": "GROQ_API_KEY",
        "name": "Groq Free Fallback Key",
        "official_url": "https://console.groq.com/",
        "keywords": ("groq", "fallback", "rate limit", "429"),
        "reason": "Restores fast low-latency fallback when Gemini hits free-tier rate limits.",
    },
    "openrouter_free": {
        "env_var": "OPENROUTER_API_KEY",
        "name": "OpenRouter :free Model Pool",
        "official_url": "https://openrouter.ai/models?max_price=0",
        "keywords": ("openrouter", "backup model", "free model"),
        "reason": "Provides free backup model routing across rotating open-weight providers.",
    },
}


class ReflectionRecord(BaseModel):
    id: str
    task_id: str | None = None
    trigger: str
    performance_score: int
    summary: str
    shortcomings: list[str]
    provider: str
    model: str
    created_at: str


class ImprovementProposalRecord(BaseModel):
    id: str
    reflection_id: str
    kind: ProposalKind
    title: str
    shortcoming: str
    rationale: str
    risk_level: RiskLevel
    action_key: str
    action_payload: dict[str, Any]
    status: ProposalStatus
    approval_id: str | None = None
    result_note: str = ""
    created_at: str
    resolved_at: str | None = None


class ReflectionLessonRecord(BaseModel):
    id: str
    category: str
    lesson: str
    source_reflection_id: str | None = None
    enabled: bool
    created_at: str


class CustomAgentRecord(BaseModel):
    id: str
    name: str
    role: str
    description: str
    accepted_tasks: list[str]
    allowed_tools: list[str]
    model_profile: Literal["fast", "reasoning", "multimodal"] = "reasoning"
    max_risk_autonomous: Literal["R0", "R1"] = "R1"
    enabled: bool = True
    created_at: str


class ReflectionRunRequest(BaseModel):
    task_id: str | None = Field(default=None, max_length=80)
    use_model: bool = True


SELF_REFLECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "shortcomings", "lessons", "proposed_agent"],
    "properties": {
        "summary": {"type": "string"},
        "shortcomings": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "lessons": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["category", "lesson", "shortcoming", "rationale"],
                "properties": {
                    "category": {"type": "string"},
                    "lesson": {"type": "string"},
                    "shortcoming": {"type": "string"},
                    "rationale": {"type": "string"},
                },
            },
        },
        "proposed_agent": {
            "type": "object",
            "additionalProperties": False,
            "required": ["needed", "name", "role", "description", "accepted_tasks", "allowed_tools", "rationale"],
            "properties": {
                "needed": {"type": "boolean"},
                "name": {"type": "string"},
                "role": {"type": "string"},
                "description": {"type": "string"},
                "accepted_tasks": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
                "allowed_tools": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
                "rationale": {"type": "string"},
            },
        },
    },
}


def ensure_reflection_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS self_reflections (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            trigger TEXT NOT NULL,
            performance_score INTEGER NOT NULL,
            summary TEXT NOT NULL,
            shortcomings_json TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS improvement_proposals (
            id TEXT PRIMARY KEY,
            reflection_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            shortcoming TEXT NOT NULL,
            rationale TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            action_key TEXT NOT NULL,
            action_payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            approval_id TEXT,
            result_note TEXT NOT NULL,
            created_at TEXT NOT NULL,
            resolved_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reflection_lessons (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            lesson TEXT NOT NULL,
            source_reflection_id TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS custom_agents (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            description TEXT NOT NULL,
            accepted_tasks_json TEXT NOT NULL,
            allowed_tools_json TEXT NOT NULL,
            model_profile TEXT NOT NULL,
            max_risk_autonomous TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """
    )


def get_active_lessons(connect_db: Callable[[], sqlite3.Connection], limit: int = 12) -> list[ReflectionLessonRecord]:
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        rows = conn.execute(
            "SELECT * FROM reflection_lessons WHERE enabled = 1 ORDER BY created_at DESC LIMIT ?",
            (max(1, min(limit, 50)),),
        ).fetchall()
    return [
        ReflectionLessonRecord(
            id=r["id"],
            category=r["category"],
            lesson=r["lesson"],
            source_reflection_id=r["source_reflection_id"],
            enabled=bool(r["enabled"]),
            created_at=r["created_at"],
        )
        for r in rows
    ]


def get_custom_agents(connect_db: Callable[[], sqlite3.Connection]) -> list[CustomAgentRecord]:
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        rows = conn.execute("SELECT * FROM custom_agents WHERE enabled = 1 ORDER BY created_at DESC").fetchall()
    return [
        CustomAgentRecord(
            id=r["id"],
            name=r["name"],
            role=r["role"],
            description=r["description"],
            accepted_tasks=json.loads(r["accepted_tasks_json"] or "[]"),
            allowed_tools=json.loads(r["allowed_tools_json"] or "[]"),
            model_profile=r["model_profile"],
            max_risk_autonomous=r["max_risk_autonomous"],
            enabled=bool(r["enabled"]),
            created_at=r["created_at"],
        )
        for r in rows
    ]


def _proposal_already_tracked(conn: sqlite3.Connection, action_key: str) -> bool:
    row = conn.execute(
        """
        SELECT status FROM improvement_proposals
        WHERE action_key = ? AND status IN ('pending_approval', 'approved_applied', 'rejected')
        LIMIT 1
        """,
        (action_key,),
    ).fetchone()
    return row is not None


def _queue_proposal(
    conn: sqlite3.Connection,
    *,
    reflection_id: str,
    kind: ProposalKind,
    title: str,
    shortcoming: str,
    rationale: str,
    risk_level: RiskLevel,
    action_key: str,
    action_payload: dict[str, Any],
    audit_recorder: Callable[..., Any],
) -> ImprovementProposalRecord | None:
    if _proposal_already_tracked(conn, action_key):
        return None
    now = datetime.now(UTC).isoformat()
    prop_id = "IMP-" + uuid4().hex[:10].upper()
    approval_id = "APR-" + uuid4().hex[:12].upper()
    action_hash = compute_action_hash(
        task_id=prop_id,
        step_key=kind,
        action_target=action_key,
        required_capability=action_key,
        description=rationale,
    )
    expires_at = (datetime.now(UTC) + timedelta(hours=72)).isoformat()
    detail = f"Shortcoming detected: {shortcoming}\n\nProposed improvement: {rationale}\n\nRisk: {risk_level}"
    conn.execute(
        """
        INSERT INTO approval_requests
            (id, title, detail, source, task_id, status, created_at, updated_at,
             risk_level, action_hash, bound_target, expires_at, consumed_at)
        VALUES (?, ?, ?, 'Self-Reflection', NULL, 'pending', ?, ?, ?, ?, ?, ?, NULL)
        """,
        (approval_id, title[:160], detail[:2000], now, now, risk_level, action_hash, action_key[:200], expires_at),
    )
    conn.execute(
        """
        INSERT INTO improvement_proposals
            (id, reflection_id, kind, title, shortcoming, rationale, risk_level,
             action_key, action_payload_json, status, approval_id, result_note, created_at, resolved_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_approval', ?, '', ?, NULL)
        """,
        (
            prop_id,
            reflection_id,
            kind,
            title[:160],
            shortcoming[:500],
            rationale[:800],
            risk_level,
            action_key[:140],
            json.dumps(action_payload, separators=(",", ":")),
            approval_id,
            now,
        ),
    )
    audit_recorder(
        conn,
        event_type="reflection.proposal_created",
        actor="self_reflection",
        approval_id=approval_id,
        risk_level=risk_level,
        decision="pending_approval",
        summary=f"Proposed {kind} upgrade: {title[:90]}",
    )
    return ImprovementProposalRecord(
        id=prop_id,
        reflection_id=reflection_id,
        kind=kind,
        title=title[:160],
        shortcoming=shortcoming[:500],
        rationale=rationale[:800],
        risk_level=risk_level,
        action_key=action_key[:140],
        action_payload=action_payload,
        status="pending_approval",
        approval_id=approval_id,
        result_note="",
        created_at=now,
        resolved_at=None,
    )


def run_self_reflection(
    *,
    trigger: str,
    connect_db: Callable[[], sqlite3.Connection],
    broker: ToolBroker,
    audit_recorder: Callable[..., Any],
    task_id: str | None = None,
    model_invoke: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Inspect recent execution telemetry, detect shortcomings, and propose vetted HITL upgrades."""
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        if task_id:
            tasks = conn.execute("SELECT id, title, status, detail, risk_level FROM tasks WHERE id = ?", (task_id,)).fetchall()
            runs = conn.execute("SELECT * FROM agent_runs WHERE task_id = ? ORDER BY created_at DESC LIMIT 30", (task_id,)).fetchall()
            plans = conn.execute("SELECT task_id, capability_gaps_json FROM task_plans WHERE task_id = ?", (task_id,)).fetchall()
            calls = conn.execute("SELECT * FROM tool_calls WHERE task_id = ? ORDER BY created_at DESC LIMIT 30", (task_id,)).fetchall()
        else:
            tasks = conn.execute("SELECT id, title, status, detail, risk_level FROM tasks ORDER BY created_at DESC LIMIT 20").fetchall()
            runs = conn.execute("SELECT * FROM agent_runs ORDER BY created_at DESC LIMIT 40").fetchall()
            plans = conn.execute("SELECT task_id, capability_gaps_json FROM task_plans ORDER BY created_at DESC LIMIT 20").fetchall()
            calls = conn.execute("SELECT * FROM tool_calls ORDER BY created_at DESC LIMIT 40").fetchall()
        ext_sessions = conn.execute(
            "SELECT tool_id, status, summary FROM external_tool_sessions ORDER BY created_at DESC LIMIT 15"
        ).fetchall()

    # Quantitative performance score (0–100)
    run_total = len(runs)
    run_ok = sum(1 for r in runs if r["status"] == "succeeded")
    run_fail = sum(1 for r in runs if r["status"] in {"failed", "blocked"})
    unverified = sum(1 for r in runs if r["status"] == "succeeded" and not r["verification_passed"])
    call_fail = sum(1 for c in calls if c["status"] in {"failed", "blocked"})
    ext_fail = sum(1 for e in ext_sessions if e["status"] == "failed")

    missing_gaps: list[str] = []
    evidence_corpus_parts: list[str] = []
    for t in tasks:
        evidence_corpus_parts.append(f"{t['title']} {t['detail']}")
    for r in runs:
        if r["status"] in {"failed", "blocked", "paused_for_approval"}:
            evidence_corpus_parts.append(f"{r['agent_id']} {r['status']}: {r['summary']} {r['output'][:200]}")
    for c in calls:
        if c["status"] in {"failed", "blocked"}:
            evidence_corpus_parts.append(f"tool {c['tool_name']} {c['status']}: {c['error'] or ''}")
    for p in plans:
        try:
            gap_obj = json.loads(p["capability_gaps_json"] or "{}")
            for g in gap_obj.get("gaps", []):
                if g.get("status") in {"missing", "disconnected", "installed_unconnected"}:
                    req = str(g.get("requirement") or "")
                    if req:
                        missing_gaps.append(f"{req} ({g.get('status')})")
                        evidence_corpus_parts.append(f"{req} {g.get('detail', '')}")
        except json.JSONDecodeError:
            continue

    corpus_lower = " ".join(evidence_corpus_parts).lower()

    score = 100
    if run_total > 0:
        score -= int(round((run_fail / run_total) * 45))
        score -= int(round((unverified / run_total) * 15))
    score -= min(20, call_fail * 5)
    score -= min(15, len(missing_gaps) * 4)
    score -= min(10, ext_fail * 5)
    score = max(10, min(100, score))

    shortcomings: list[str] = []
    if run_fail:
        shortcomings.append(f"{run_fail} of {run_total} recent agent step(s) failed or were blocked.")
    if unverified:
        shortcomings.append(f"{unverified} completed step(s) did not pass output verification.")
    if call_fail:
        shortcomings.append(f"{call_fail} tool call(s) failed or were blocked by policy/missing registration.")
    if ext_fail:
        shortcomings.append(f"{ext_fail} external CLI tool run(s) ended with failure or timeout.")
    for g in missing_gaps[:5]:
        shortcomings.append(f"Capability gap detected: {g}")

    # Deterministic gap-to-vetted-upgrade matching (never invents unsafe shell commands!)
    candidate_upgrades: list[dict[str, Any]] = []
    for ext_id, meta in VETTED_INSTALLERS.items():
        if shutil.which(meta["binary"]):
            continue
        if any(kw in corpus_lower for kw in meta["keywords"]):
            candidate_upgrades.append(
                {
                    "kind": "extension",
                    "action_key": f"ext:{ext_id}",
                    "title": f"Install {meta['name']}",
                    "shortcoming": f"Tasks referenced '{meta['keywords'][0]}' but `{meta['binary']}` is not installed.",
                    "rationale": meta["reason"],
                    "risk_level": meta["risk"],
                    "payload": {"extension_id": ext_id, "official_url": meta["official_url"]},
                }
            )
    for tpl_id, meta in VETTED_MCP_TEMPLATES.items():
        if any(kw in corpus_lower for kw in meta["keywords"]):
            candidate_upgrades.append(
                {
                    "kind": "mcp_server",
                    "action_key": f"mcp:{tpl_id}",
                    "title": f"Register {meta['name']}",
                    "shortcoming": f"Detected workflow needing {meta['name']} under MCP.",
                    "rationale": meta["reason"],
                    "risk_level": "R3",
                    "payload": {"template_id": tpl_id, "command": meta["command"], "args": meta["args"]},
                }
            )
    if shutil.which("ollama"):
        try:
            olist = subprocess.run(["ollama", "list"], capture_output=True, text=True, timeout=4, check=False, shell=False)
            has_model = len([ln for ln in (olist.stdout or "").splitlines()[1:] if ln.strip()]) > 0
        except Exception:
            has_model = True
        if not has_model:
            candidate_upgrades.append(
                {
                    "kind": "ollama_model",
                    "action_key": "ollama:qwen2.5:7b",
                    "title": "Pull local Ollama model qwen2.5:7b",
                    "shortcoming": "Ollama is installed on this Mac, yet zero local offline models are pulled.",
                    "rationale": VETTED_OLLAMA_MODELS["qwen2.5:7b"]["reason"],
                    "risk_level": "R2",
                    "payload": {"model": "qwen2.5:7b"},
                }
            )
    for api_id, meta in VETTED_ENV_APIS.items():
        if os.getenv(meta["env_var"], "").strip() and api_id != "groq_rotate":
            continue
        if any(kw in corpus_lower for kw in meta["keywords"]):
            candidate_upgrades.append(
                {
                    "kind": "api_config",
                    "action_key": f"api:{api_id}",
                    "title": f"Configure {meta['name']}",
                    "shortcoming": f"Tasks referenced capabilities improved by {meta['env_var']}.",
                    "rationale": meta["reason"],
                    "risk_level": "R2",
                    "payload": {"env_var": meta["env_var"], "official_url": meta["official_url"]},
                }
            )

    summary = (
        f"Performance score {score}/100 across {run_total} agent run(s), {len(calls)} tool call(s), and {len(missing_gaps)} capability gap(s)."
        + (f" Found {len(candidate_upgrades)} vetted upgrade candidate(s)." if candidate_upgrades else "")
    )
    provider = "local_evaluator"
    model_name = "deterministic"
    llm_lessons: list[dict[str, str]] = []
    llm_agent: dict[str, Any] | None = None

    # Deep LLM critique when configured
    if model_invoke is not None and (shortcomings or len(tasks) > 0):
        tool_names = [t.name for t in broker.list_tools() if t.enabled]
        prompt = "\n\n".join(
            [
                "You are the M.A.R.S Self-Reflection & Meta-Learning Engine.",
                "Critically examine recent execution performance, identify real shortcomings, propose concise operational lessons for future Supervisor planning, and ONLY propose a new custom specialist agent if existing roles genuinely miss a recurring workflow.",
                "Guardrail: NEVER suggest bypassing approvals, raising risk ceilings, running sudo/rm, or disabling policies. Allowed tools for any custom agent: "
                + ", ".join(tool_names),
                wrap_untrusted_data("TELEMETRY", "\n".join(shortcomings + evidence_corpus_parts[:10]) or "No failures recorded yet."),
            ]
        )
        try:
            gen = model_invoke(
                prompt=prompt,
                requested_max_output_tokens=900,
                response_schema=SELF_REFLECTION_SCHEMA,
                purpose="general",
            )
            parsed = gen.structured_data or json.loads(gen.text)
            summary = str(parsed.get("summary") or summary)[:600]
            for s in parsed.get("shortcomings", [])[:5]:
                s_clean = str(s).strip()
                if s_clean and s_clean not in shortcomings:
                    shortcomings.append(s_clean)
            llm_lessons = [l for l in parsed.get("lessons", [])[:3] if isinstance(l, dict) and str(l.get("lesson") or "").strip()]
            prop_agent = parsed.get("proposed_agent")
            if isinstance(prop_agent, dict) and prop_agent.get("needed"):
                llm_agent = prop_agent
            provider = getattr(gen, "provider", "gemini")
            model_name = getattr(gen, "model", "")
        except Exception:
            pass

    reflection_id = "REFLECT-" + uuid4().hex[:8].upper()
    now = datetime.now(UTC).isoformat()
    created_proposals: list[ImprovementProposalRecord] = []
    registered_tools = {t.name for t in broker.list_tools() if t.enabled}

    with connect_db() as conn:
        ensure_reflection_tables(conn)
        conn.execute(
            """
            INSERT INTO self_reflections
                (id, task_id, trigger, performance_score, summary, shortcomings_json, provider, model, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (reflection_id, task_id, trigger, score, summary, json.dumps(shortcomings[:10]), provider, model_name, now),
        )
        for item in candidate_upgrades:
            rec = _queue_proposal(
                conn,
                reflection_id=reflection_id,
                kind=item["kind"],
                title=item["title"],
                shortcoming=item["shortcoming"],
                rationale=item["rationale"],
                risk_level=item["risk_level"],
                action_key=item["action_key"],
                action_payload=item["payload"],
                audit_recorder=audit_recorder,
            )
            if rec:
                created_proposals.append(rec)

        for l_item in llm_lessons:
            lesson_text = str(l_item.get("lesson") or "").strip()[:400]
            key_slug = re.sub(r"[^a-z0-9]+", "-", lesson_text.lower())[:48]
            rec = _queue_proposal(
                conn,
                reflection_id=reflection_id,
                kind="lesson",
                title=f"Learn lesson: {lesson_text[:68]}",
                shortcoming=str(l_item.get("shortcoming") or "Recurring planning/execution gap"),
                rationale=str(l_item.get("rationale") or lesson_text),
                risk_level="R1",
                action_key=f"lesson:{key_slug}",
                action_payload={"category": str(l_item.get("category") or "planning")[:40], "lesson": lesson_text},
                audit_recorder=audit_recorder,
            )
            if rec:
                created_proposals.append(rec)

        if llm_agent is not None:
            role_slug = re.sub(r"[^a-z0-9_]+", "_", str(llm_agent.get("role") or "specialist").lower()).strip("_")[:32] or "specialist"
            safe_tools = [t for t in llm_agent.get("allowed_tools", []) if t in registered_tools][:8]
            if safe_tools:
                rec = _queue_proposal(
                    conn,
                    reflection_id=reflection_id,
                    kind="custom_agent",
                    title=f"Add specialist agent: {str(llm_agent.get('name') or role_slug)[:80]}",
                    shortcoming="No existing specialist agent tightly covers this recurring workflow.",
                    rationale=str(llm_agent.get("rationale") or llm_agent.get("description") or ""),
                    risk_level="R2",
                    action_key=f"agent:{role_slug}",
                    action_payload={
                        "name": str(llm_agent.get("name") or role_slug)[:80],
                        "role": role_slug,
                        "description": str(llm_agent.get("description") or "")[:300],
                        "accepted_tasks": [str(x)[:40] for x in llm_agent.get("accepted_tasks", [])[:6]],
                        "allowed_tools": safe_tools,
                        "model_profile": "reasoning",
                        "max_risk_autonomous": "R1",
                    },
                    audit_recorder=audit_recorder,
                )
                if rec:
                    created_proposals.append(rec)

        audit_recorder(
            conn,
            event_type="reflection.completed",
            actor="self_reflection",
            task_id=task_id,
            risk_level="R0",
            decision="completed",
            summary=f"Reflection {reflection_id} score={score}/100, {len(created_proposals)} new HITL upgrade proposal(s).",
        )

    return {
        "reflection": ReflectionRecord(
            id=reflection_id,
            task_id=task_id,
            trigger=trigger,
            performance_score=score,
            summary=summary,
            shortcomings=shortcomings[:10],
            provider=provider,
            model=model_name,
            created_at=now,
        ).model_dump(),
        "proposals_created": [p.model_dump() for p in created_proposals],
    }


def _row_to_proposal(r: sqlite3.Row) -> ImprovementProposalRecord:
    return ImprovementProposalRecord(
        id=r["id"],
        reflection_id=r["reflection_id"],
        kind=r["kind"],
        title=r["title"],
        shortcoming=r["shortcoming"],
        rationale=r["rationale"],
        risk_level=r["risk_level"],
        action_key=r["action_key"],
        action_payload=json.loads(r["action_payload_json"] or "{}"),
        status=r["status"],
        approval_id=r["approval_id"],
        result_note=r["result_note"] or "",
        created_at=r["created_at"],
        resolved_at=r["resolved_at"],
    )


def get_evolution_status(connect_db: Callable[[], sqlite3.Connection]) -> dict[str, Any]:
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        reflections = [
            ReflectionRecord(
                id=r["id"],
                task_id=r["task_id"],
                trigger=r["trigger"],
                performance_score=r["performance_score"],
                summary=r["summary"],
                shortcomings=json.loads(r["shortcomings_json"] or "[]"),
                provider=r["provider"],
                model=r["model"],
                created_at=r["created_at"],
            ).model_dump()
            for r in conn.execute("SELECT * FROM self_reflections ORDER BY created_at DESC LIMIT 20").fetchall()
        ]
        proposals = [
            _row_to_proposal(r).model_dump()
            for r in conn.execute("SELECT * FROM improvement_proposals ORDER BY created_at DESC LIMIT 40").fetchall()
        ]
    lessons = [l.model_dump() for l in get_active_lessons(connect_db, limit=30)]
    custom_agents = [a.model_dump() for a in get_custom_agents(connect_db)]
    latest_score = reflections[0]["performance_score"] if reflections else None
    pending_count = sum(1 for p in proposals if p["status"] == "pending_approval")
    return {
        "latest_score": latest_score,
        "pending_proposals": pending_count,
        "active_lessons_count": len(lessons),
        "custom_agents_count": len(custom_agents),
        "reflections": reflections,
        "proposals": proposals,
        "lessons": lessons,
        "custom_agents": custom_agents,
    }


def approve_and_apply_proposal(
    *,
    proposal_id: str,
    connect_db: Callable[[], sqlite3.Connection],
    broker: ToolBroker,
    emergency_stop_checker: Callable[[sqlite3.Connection], bool],
    audit_recorder: Callable[..., Any],
) -> ImprovementProposalRecord:
    now = datetime.now(UTC).isoformat()
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        if emergency_stop_checker(conn):
            raise PermissionError("M.A.R.S is paused by emergency stop.")
        row = conn.execute("SELECT * FROM improvement_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise LookupError("Improvement proposal not found.")
        if row["status"] != "pending_approval":
            raise RuntimeError(f"Proposal is already {row['status']}.")
        prop = _row_to_proposal(row)
        # Mark linked approval approved & consumed atomically.
        if prop.approval_id:
            conn.execute(
                "UPDATE approval_requests SET status = 'approved', updated_at = ?, consumed_at = ? WHERE id = ?",
                (now, now, prop.approval_id),
            )

    status: ProposalStatus = "approved_applied"
    result_note = ""
    payload = prop.action_payload

    try:
        if prop.kind == "lesson":
            lesson_id = "LES-" + uuid4().hex[:10].upper()
            with connect_db() as conn:
                conn.execute(
                    "INSERT INTO reflection_lessons (id, category, lesson, source_reflection_id, enabled, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                    (lesson_id, str(payload.get("category") or "planning"), str(payload.get("lesson") or prop.rationale), prop.reflection_id, now),
                )
            result_note = f"Activated lesson {lesson_id}; future Supervisor plans now learn from it."

        elif prop.kind == "custom_agent":
            allowed_real = {t.name for t in broker.list_tools() if t.enabled}
            requested = [str(t) for t in payload.get("allowed_tools", []) if str(t) in allowed_real]
            if not requested:
                raise ValueError("Custom agent had no valid enabled tools.")
            agent_id = "custom_" + re.sub(r"[^a-z0-9_]+", "_", str(payload.get("role") or "specialist").lower()).strip("_")[:28]
            max_risk = "R0" if payload.get("max_risk_autonomous") == "R0" else "R1"  # Never allow R2–R4 autonomous!
            with connect_db() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO custom_agents
                        (id, name, role, description, accepted_tasks_json, allowed_tools_json,
                         model_profile, max_risk_autonomous, enabled, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'reasoning', ?, 1, ?)
                    """,
                    (
                        agent_id,
                        str(payload.get("name") or agent_id)[:80],
                        str(payload.get("role") or agent_id)[:40],
                        str(payload.get("description") or prop.rationale)[:300],
                        json.dumps(payload.get("accepted_tasks", [])),
                        json.dumps(requested),
                        max_risk,
                        now,
                    ),
                )
            result_note = f"Registered specialist agent '{agent_id}' (max autonomous risk {max_risk}) with {len(requested)} tool(s)."

        elif prop.kind == "mcp_server":
            tpl_id = str(payload.get("template_id") or "")
            tpl = VETTED_MCP_TEMPLATES.get(tpl_id)
            if tpl is None:
                raise ValueError("MCP template is not in the vetted allowlist.")
            server = create_mcp_server_record(
                McpServerCreate(name=tpl["name"], command=tpl["command"], args=list(tpl["args"]), default_risk_level="R3"),
                connect_db=connect_db,
            )
            try:
                tools = discover_mcp_tools(server.command, server.args)
                count = register_mcp_server_tools(broker, server, tools)
                result_note = f"Registered MCP server {server.id} (R3 gated) and synced {count} tool(s)."
            except Exception as sync_exc:
                status = "needs_manual_action"
                result_note = f"Registered MCP server {server.id}, though initial sync needs setup: {str(sync_exc)[:180]}"

        elif prop.kind == "extension":
            ext_id = str(payload.get("extension_id") or "")
            meta = VETTED_INSTALLERS.get(ext_id)
            if meta is None:
                raise ValueError("Extension is not in the vetted installer allowlist.")
            if shutil.which(meta["binary"]):
                result_note = f"{meta['name']} ({meta['binary']}) is already installed and ready."
            else:
                installer_bin = meta["argv"][0]
                if not shutil.which(installer_bin):
                    status = "needs_manual_action"
                    result_note = f"Install {installer_bin} first or visit {meta['official_url']}."
                else:
                    proc = subprocess.run(
                        list(meta["argv"]),
                        capture_output=True,
                        text=True,
                        timeout=180,
                        check=False,
                        shell=False,
                    )
                    if proc.returncode == 0 and shutil.which(meta["binary"]):
                        result_note = f"Installed and verified {meta['name']} ({meta['binary']})."
                    else:
                        status = "failed"
                        result_note = (proc.stderr or proc.stdout or "Install exited non-zero.").strip()[-300:]

        elif prop.kind == "ollama_model":
            model_name = str(payload.get("model") or "")
            if model_name not in VETTED_OLLAMA_MODELS:
                raise ValueError("Model is not in the vetted local Ollama list.")
            if not shutil.which("ollama"):
                status = "needs_manual_action"
                result_note = "Install Ollama first from https://ollama.com/download."
            else:
                proc = subprocess.run(
                    ["ollama", "pull", model_name],
                    capture_output=True,
                    text=True,
                    timeout=300,
                    check=False,
                    shell=False,
                )
                if proc.returncode == 0:
                    result_note = f"Pulled local Ollama model '{model_name}'."
                else:
                    status = "failed"
                    result_note = (proc.stderr or proc.stdout or "ollama pull failed.").strip()[-260:]

        elif prop.kind == "api_config":
            status = "needs_manual_action"
            result_note = f"Add {payload.get('env_var')} to .env (official signup: {payload.get('official_url')}). M.A.R.S never invents or stores unprovided secrets."
    except Exception as exc:
        status = "failed"
        result_note = str(exc)[:300]

    with connect_db() as conn:
        conn.execute(
            "UPDATE improvement_proposals SET status = ?, result_note = ?, resolved_at = ? WHERE id = ?",
            (status, result_note, now, proposal_id),
        )
        audit_recorder(
            conn,
            event_type=f"reflection.proposal_{status}",
            actor="user",
            approval_id=prop.approval_id,
            risk_level=prop.risk_level,
            decision=status,
            summary=f"{prop.title}: {result_note[:160]}",
        )
        updated = conn.execute("SELECT * FROM improvement_proposals WHERE id = ?", (proposal_id,)).fetchone()
    assert updated is not None
    return _row_to_proposal(updated)


def reject_proposal(
    *,
    proposal_id: str,
    connect_db: Callable[[], sqlite3.Connection],
    audit_recorder: Callable[..., Any],
) -> ImprovementProposalRecord:
    now = datetime.now(UTC).isoformat()
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        row = conn.execute("SELECT * FROM improvement_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise LookupError("Improvement proposal not found.")
        conn.execute(
            "UPDATE improvement_proposals SET status = 'rejected', result_note = 'Declined by user.', resolved_at = ? WHERE id = ?",
            (now, proposal_id),
        )
        if row["approval_id"]:
            conn.execute(
                "UPDATE approval_requests SET status = 'rejected', updated_at = ?, consumed_at = ? WHERE id = ?",
                (now, now, row["approval_id"]),
            )
        audit_recorder(
            conn,
            event_type="reflection.proposal_rejected",
            actor="user",
            approval_id=row["approval_id"],
            risk_level=row["risk_level"],
            decision="rejected",
            summary=f"Declined upgrade proposal: {row['title']}",
        )
        updated = conn.execute("SELECT * FROM improvement_proposals WHERE id = ?", (proposal_id,)).fetchone()
    assert updated is not None
    return _row_to_proposal(updated)
