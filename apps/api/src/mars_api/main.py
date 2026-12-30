from __future__ import annotations

import asyncio
import hashlib
from hmac import compare_digest
from ipaddress import ip_address
import json
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any, Literal
from urllib.request import Request as UrlRequest, urlopen
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from jsonschema import Draft202012Validator, ValidationError as JsonSchemaValidationError
from pydantic import BaseModel, Field, ValidationError as PydanticValidationError
from dotenv import load_dotenv
from mars_api.agents import (
    AgentManifest,
    AgentRunRecord,
    CodingWorkspaceRecord,
    SPECIALIST_AGENTS,
    create_isolated_worktree,
    execute_task_dag,
    get_worktree_diff,
    list_coding_adapters,
    remove_worktree,
)
from mars_api.capabilities import (
    CapabilityCatalog,
    CapabilityGapReport,
    analyze_capability_gaps,
    discover_capabilities,
)
from mars_api.connectors import ConnectorInfo, register_builtin_connectors
from mars_api.creative import (
    CreativeBriefRecord,
    CreativeBriefRequest,
    GeneratedAssetRecord,
    build_morning_briefing,
    generate_creative_brief,
)
from mars_api.free_resources import FreeResourceEntry, list_free_resources
from mars_api.media_reference import (
    MAX_REFERENCE_BYTES,
    ReferenceAnalyzeRequest,
    ReferenceAnalyzeResponse,
    ReferenceMediaRecord,
    analyze_and_deliver_references,
    list_reference_media,
    save_reference_media,
)
from mars_api.tool_supervisor import (
    ExternalToolDispatchRequest,
    ExternalToolInfo,
    ExternalToolSessionRecord,
    cancel_external_session,
    complete_external_session,
    discover_external_tools,
    dispatch_external_tool,
    list_external_sessions,
)
from mars_api.video_editor import (
    CinematicEditRequest,
    CinematicEditResult,
    ResolveStatus,
    probe_davinci_resolve,
    render_cinematic_edit,
)
from mars_api.extensions import (
    ExtensionProposalRecord,
    VERIFIED_EXTENSIONS,
    create_extension_proposal,
    list_verified_extensions,
)
from mars_api.mcp_client import (
    McpServerCreate,
    McpServerRecord,
    create_mcp_server_record,
    discover_mcp_tools,
    register_mcp_server_tools,
)
from mars_api.models import (
    GenerateRequest,
    GenerateResponse,
    ModelGateway,
    ModelNotConfiguredError,
    ModelProviderError,
    ModelStatus,
    TokenUsage,
)
from mars_api.observability import compute_observability_metrics
from mars_api.policy import RiskLevel, classify_step_risk, compute_action_hash
from mars_api.skydive import (
    SkydiveActionProposal,
    SkydiveExecuteRequest,
    SkydiveGuideRequest,
    SkydiveGuideResponse,
    SkydiveStatus,
    execute_skydive_action,
    get_skydive_status,
    propose_skydive_action,
    request_skydive_permissions,
    run_skydive_guide,
)
from mars_api.smart_command import (
    SmartCommandRequest,
    SmartCommandResponse,
    route_smart_command,
)
from mars_api.self_reflection import (
    ImprovementProposalRecord,
    ReflectionRunRequest,
    approve_and_apply_proposal,
    ensure_reflection_tables,
    get_active_lessons,
    get_custom_agents,
    get_evolution_status,
    reject_proposal,
    run_self_reflection,
)
from mars_api.research import (
    ResearchFindingRecord,
    ResearchRequest,
    ResearchSourceRecord,
    run_research_report,
    search_knowledge_fts,
)
from mars_api.supervisor import (
    ContextManifest,
    IntentRecord,
    PlanValidationError,
    SUPERVISOR_OUTPUT_SCHEMA,
    SupervisorPlanDraft,
    build_context_bundle,
    build_supervisor_prompt,
    evaluate_and_finalize_plan,
)
from mars_api.tool_broker import (
    ToolBroker,
    ToolCallRecord,
    ToolDefinition,
    ToolExecuteRequest,
    ToolExecuteResult,
)
from mars_api.voice import (
    SpeakRequest,
    VoiceCatalog,
    list_installed_voices,
    synthesize_jarvis_wav,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]


def load_api_environment(project_root: Path) -> None:
    # Keep .env.local's existing precedence, with .env as a convenient fallback.
    load_dotenv(project_root / ".env.local", override=False)
    load_dotenv(project_root / ".env", override=False)


load_api_environment(PROJECT_ROOT)
configured_data_dir = Path(os.getenv("MARS_DATA_DIR", "data")).expanduser()
DATA_DIR = configured_data_dir if configured_data_dir.is_absolute() else PROJECT_ROOT / configured_data_dir
DB_PATH = DATA_DIR / "mars-experience.sqlite3"


class TaskCreate(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)
    project_id: str | None = Field(default=None, max_length=80)


class TaskPlanRequest(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)
    project_id: str | None = Field(default=None, max_length=80)
    include_personal_preferences: bool = False
    include_project_memory: bool = False
    include_project_files_metadata: bool = False


class ExistingTaskPlanRequest(BaseModel):
    project_id: str | None = Field(default=None, max_length=80)
    include_personal_preferences: bool = False
    include_project_memory: bool = False
    include_project_files_metadata: bool = False


class EmergencyStopRequest(BaseModel):
    reason: str = Field(default="Paused by user from M.A.R.S Control Room.", max_length=400)


class CapabilityGapRequest(BaseModel):
    requirements: list[str] = Field(min_length=1, max_length=30)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)


class MemoryCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=2000)


class MemoryUpdate(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ProjectMemoryCreate(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ProjectMemoryUpdate(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ApprovalRequestCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    detail: str = Field(default="", max_length=2000)
    source: str = Field(default="M.A.R.S", min_length=1, max_length=120)
    task_id: str | None = Field(default=None, max_length=80)


class PushSubscriptionCreate(BaseModel):
    expo_push_token: str = Field(
        min_length=20,
        max_length=230,
        pattern=r"^(?:Exponent|Expo)PushToken\[[A-Za-z0-9_-]{8,200}\]$",
    )


class ProjectRecord(BaseModel):
    id: str
    name: str
    description: str
    status: Literal["active", "archived"]
    created_at: str


class MemoryRecord(BaseModel):
    id: str
    text: str
    created_at: str
    updated_at: str


class ProjectMemoryRecord(BaseModel):
    id: str
    project_id: str
    text: str
    created_at: str
    updated_at: str


class ApprovalRequestRecord(BaseModel):
    id: str
    title: str
    detail: str
    source: str
    task_id: str | None
    status: Literal["pending", "approved", "rejected"]
    created_at: str
    updated_at: str
    risk_level: RiskLevel | None = None
    action_hash: str | None = None
    bound_target: str | None = None
    expires_at: str | None = None
    consumed_at: str | None = None


class TaskNodeRecord(BaseModel):
    id: str
    plan_id: str
    task_id: str
    step_key: str
    position: int
    title: str
    description: str
    agent_role: str
    required_capability: str | None = None
    depends_on: list[str]
    risk_level: RiskLevel
    policy_decision: Literal["plan_only", "requires_approval", "blocked"]
    policy_reason: str
    action_target: str
    verification_criteria: str
    capability_status: str
    status: Literal["planned", "awaiting_approval", "blocked", "approved", "rejected", "running", "completed", "failed", "cancelled"]
    approval_id: str | None = None
    action_hash: str
    output_text: str | None = None
    created_at: str


class TaskPlanRecord(BaseModel):
    id: str
    task_id: str
    intent: IntentRecord
    plan_summary: str
    context_manifest: ContextManifest
    capability_gaps: CapabilityGapReport
    policy_summary: str
    provider: str
    model: str
    overall_risk_level: RiskLevel
    created_at: str


class TaskPlanDetail(BaseModel):
    task: TaskRecord
    plan: TaskPlanRecord
    nodes: list[TaskNodeRecord]
    approvals_created: list[ApprovalRequestRecord] = Field(default_factory=list)


class AuditEventRecord(BaseModel):
    id: str
    event_type: str
    actor: str
    task_id: str | None = None
    approval_id: str | None = None
    risk_level: RiskLevel | None = None
    decision: str | None = None
    summary: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class SystemControlState(BaseModel):
    emergency_stop: bool
    reason: str
    updated_at: str | None = None
    active_provider: str
    active_model: str
    model_configured: bool
    pending_approvals: int
    planned_tasks: int
    queued_tasks: int


class ModelProbeResponse(BaseModel):
    ok: bool
    provider: str
    model: str
    latency_ms: int
    usage: TokenUsage
    detail: str


class TaskAttachmentRecord(BaseModel):
    id: str
    task_id: str
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    created_at: str


class ProjectFileRecord(BaseModel):
    id: str
    project_id: str
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    created_at: str


class TaskRecord(BaseModel):
    id: str
    title: str
    detail: str
    status: Literal["queued", "running", "complete", "cancelled"]
    agent: str
    created_at: str
    project_id: str | None = None
    plan_status: Literal["unplanned", "planned"] = "unplanned"
    risk_level: RiskLevel | None = None
    interaction_type: str | None = None


class RegistryStatus(BaseModel):
    state: Literal["ready", "partial", "not_connected"]
    message: str
    items: list[dict[str, str]]


class TaskLogEntry(BaseModel):
    id: str
    title: str
    status: str
    detail: str
    created_at: str


class TaskLogStatus(BaseModel):
    message: str
    items: list[TaskLogEntry]


MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
MAX_ATTACHMENTS_PER_TASK = 5
MAX_PROJECT_FILES = 50
MAX_PROJECT_MEMORIES = 200
MAX_PENDING_APPROVAL_REQUESTS = 500
MAX_PUSH_SUBSCRIPTIONS = 20
ALLOWED_ATTACHMENT_TYPES = {
    ".csv": {"text/csv", "application/csv", "text/plain", "application/octet-stream"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/octet-stream"},
    ".json": {"application/json", "text/json", "text/plain", "application/octet-stream"},
    ".heic": {"image/heic", "image/heif", "application/octet-stream"},
    ".heif": {"image/heic", "image/heif", "application/octet-stream"},
    ".jpeg": {"image/jpeg", "application/octet-stream"},
    ".jpg": {"image/jpeg", "application/octet-stream"},
    ".md": {"text/markdown", "text/plain", "application/octet-stream"},
    ".pdf": {"application/pdf", "application/octet-stream"},
    ".png": {"image/png", "application/octet-stream"},
    ".txt": {"text/plain", "application/octet-stream"},
    ".webp": {"image/webp", "application/octet-stream"},
}


model_gateway = ModelGateway.from_env()
model_generation_lock = Lock()
tool_broker = ToolBroker()
_registered_data_dir: Path | None = None
_connector_infos: list[ConnectorInfo] = []


def get_tool_broker() -> ToolBroker:
    global _registered_data_dir, _connector_infos
    resolved = DATA_DIR.resolve()
    if _registered_data_dir != resolved:
        _connector_infos = register_builtin_connectors(
            tool_broker,
            data_dir=DATA_DIR,
            project_root=PROJECT_ROOT,
        )
        _registered_data_dir = resolved
    return tool_broker


class EventHub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.lock = asyncio.Lock()

    async def connect(self, socket: WebSocket) -> None:
        await socket.accept()
        async with self.lock:
            self.clients.add(socket)

    async def disconnect(self, socket: WebSocket) -> None:
        async with self.lock:
            self.clients.discard(socket)

    async def broadcast(self, event: dict[str, object]) -> None:
        async with self.lock:
            clients = tuple(self.clients)
        disconnected: list[WebSocket] = []
        for client in clients:
            try:
                await client.send_json(event)
            except Exception:
                disconnected.append(client)
        if disconnected:
            async with self.lock:
                for client in disconnected:
                    self.clients.discard(client)


event_hub = EventHub()


def connect_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def _ensure_column(connection: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def initialize_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect_db() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                detail TEXT NOT NULL,
                status TEXT NOT NULL,
                agent TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        _ensure_column(connection, "tasks", "project_id", "TEXT")
        _ensure_column(connection, "tasks", "plan_status", "TEXT NOT NULL DEFAULT 'unplanned'")
        _ensure_column(connection, "tasks", "risk_level", "TEXT")
        _ensure_column(connection, "tasks", "interaction_type", "TEXT")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS model_usage (
                request_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                total_tokens INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS personal_memories (
                id TEXT PRIMARY KEY,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS project_memories (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS approval_requests (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                detail TEXT NOT NULL,
                source TEXT NOT NULL,
                task_id TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        _ensure_column(connection, "approval_requests", "risk_level", "TEXT")
        _ensure_column(connection, "approval_requests", "action_hash", "TEXT")
        _ensure_column(connection, "approval_requests", "bound_target", "TEXT")
        _ensure_column(connection, "approval_requests", "expires_at", "TEXT")
        _ensure_column(connection, "approval_requests", "consumed_at", "TEXT")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS task_plans (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL UNIQUE,
                intent_json TEXT NOT NULL,
                plan_summary TEXT NOT NULL,
                context_manifest_json TEXT NOT NULL,
                capability_gaps_json TEXT NOT NULL,
                policy_summary TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                overall_risk_level TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS task_nodes (
                id TEXT PRIMARY KEY,
                plan_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                step_key TEXT NOT NULL,
                position INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                agent_role TEXT NOT NULL,
                required_capability TEXT,
                depends_on_json TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                policy_decision TEXT NOT NULL,
                policy_reason TEXT NOT NULL,
                action_target TEXT NOT NULL,
                verification_criteria TEXT NOT NULL,
                capability_status TEXT NOT NULL,
                status TEXT NOT NULL,
                approval_id TEXT,
                action_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(plan_id) REFERENCES task_plans(id) ON DELETE CASCADE,
                FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
            )
            """
        )
        _ensure_column(connection, "task_nodes", "output_text", "TEXT")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_calls (
                id TEXT PRIMARY KEY,
                tool_name TEXT NOT NULL,
                connector_id TEXT NOT NULL,
                task_id TEXT,
                approval_id TEXT,
                actor TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                status TEXT NOT NULL,
                action_hash TEXT NOT NULL,
                arguments_summary TEXT NOT NULL,
                output_summary TEXT NOT NULL,
                error TEXT,
                duration_ms INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS extension_proposals (
                id TEXT PRIMARY KEY,
                extension_id TEXT NOT NULL,
                name TEXT NOT NULL,
                official_url TEXT NOT NULL,
                license TEXT NOT NULL,
                cost TEXT NOT NULL,
                disk_estimate_mb INTEGER NOT NULL,
                install_command TEXT NOT NULL,
                uninstall_command TEXT NOT NULL,
                security_notes TEXT NOT NULL,
                status TEXT NOT NULL,
                approval_id TEXT,
                detected_version TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS mcp_servers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                command TEXT NOT NULL,
                args_json TEXT NOT NULL,
                default_risk_level TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL,
                tools_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                last_synced_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                node_id TEXT,
                agent_id TEXT NOT NULL,
                status TEXT NOT NULL,
                summary TEXT NOT NULL,
                output TEXT NOT NULL,
                verification_passed INTEGER NOT NULL DEFAULT 0,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                finished_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS coding_workspaces (
                id TEXT PRIMARY KEY,
                task_id TEXT,
                adapter TEXT NOT NULL,
                branch TEXT NOT NULL,
                worktree_path TEXT NOT NULL,
                prompt TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS research_findings (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                query TEXT NOT NULL,
                title TEXT NOT NULL,
                summary_markdown TEXT NOT NULL,
                verified_citations_json TEXT NOT NULL,
                unverified_citations_json TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS research_sources (
                id TEXT PRIMARY KEY,
                finding_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                title TEXT NOT NULL,
                authors TEXT NOT NULL,
                url TEXT NOT NULL,
                identifier TEXT NOT NULL,
                published TEXT NOT NULL,
                snippet TEXT NOT NULL,
                credibility TEXT NOT NULL,
                FOREIGN KEY(finding_id) REFERENCES research_findings(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS generated_assets (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                kind TEXT NOT NULL,
                filename TEXT NOT NULL,
                media_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                description TEXT NOT NULL,
                storage_key TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS creative_briefs (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                title TEXT NOT NULL,
                brief_json TEXT NOT NULL,
                asset_id TEXT,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts
            USING fts5(doc_id, kind, project_id, title, body)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                actor TEXT NOT NULL,
                task_id TEXT,
                approval_id TEXT,
                risk_level TEXT,
                decision TEXT,
                summary TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS system_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                expo_push_token TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS task_attachments (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                media_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                storage_key TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS project_files (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                media_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                storage_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS external_tool_sessions (
                id TEXT PRIMARY KEY,
                tool_id TEXT NOT NULL,
                mode TEXT NOT NULL,
                prompt TEXT NOT NULL,
                cwd TEXT,
                status TEXT NOT NULL,
                pid INTEGER,
                stdout_tail TEXT NOT NULL,
                stderr_tail TEXT NOT NULL,
                exit_code INTEGER,
                clipboard_copied INTEGER NOT NULL DEFAULT 0,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                finished_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reference_media (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                kind TEXT NOT NULL,
                media_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                duration_seconds REAL,
                width INTEGER,
                height INTEGER,
                sha256 TEXT NOT NULL,
                storage_key TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        ensure_reflection_tables(connection)
        connection.execute("UPDATE tasks SET agent = 'Not assigned' WHERE agent = 'Supervisor'")


TASK_COLUMNS = "id, title, detail, status, agent, created_at, project_id, plan_status, risk_level, interaction_type"
APPROVAL_COLUMNS = (
    "id, title, detail, source, task_id, status, created_at, updated_at, "
    "risk_level, action_hash, bound_target, expires_at, consumed_at"
)


def row_to_task(row: sqlite3.Row) -> TaskRecord:
    data = dict(row)
    if data.get("plan_status") is None:
        data["plan_status"] = "unplanned"
    return TaskRecord(**data)


def row_to_project(row: sqlite3.Row) -> ProjectRecord:
    return ProjectRecord(**dict(row))


def row_to_memory(row: sqlite3.Row) -> MemoryRecord:
    return MemoryRecord(**dict(row))


def row_to_project_memory(row: sqlite3.Row) -> ProjectMemoryRecord:
    return ProjectMemoryRecord(**dict(row))


def row_to_approval_request(row: sqlite3.Row) -> ApprovalRequestRecord:
    return ApprovalRequestRecord(**dict(row))


def row_to_task_node(row: sqlite3.Row) -> TaskNodeRecord:
    data = dict(row)
    depends_on = json.loads(data.pop("depends_on_json") or "[]")
    return TaskNodeRecord(**data, depends_on=depends_on)


def row_to_task_plan(row: sqlite3.Row) -> TaskPlanRecord:
    return TaskPlanRecord(
        id=row["id"],
        task_id=row["task_id"],
        intent=IntentRecord.model_validate_json(row["intent_json"]),
        plan_summary=row["plan_summary"],
        context_manifest=ContextManifest.model_validate_json(row["context_manifest_json"]),
        capability_gaps=CapabilityGapReport.model_validate_json(row["capability_gaps_json"]),
        policy_summary=row["policy_summary"],
        provider=row["provider"],
        model=row["model"],
        overall_risk_level=row["overall_risk_level"],
        created_at=row["created_at"],
    )


def row_to_audit_event(row: sqlite3.Row) -> AuditEventRecord:
    return AuditEventRecord(
        id=row["id"],
        event_type=row["event_type"],
        actor=row["actor"],
        task_id=row["task_id"],
        approval_id=row["approval_id"],
        risk_level=row["risk_level"],
        decision=row["decision"],
        summary=row["summary"],
        metadata=json.loads(row["metadata_json"] or "{}"),
        created_at=row["created_at"],
    )


def record_audit_event(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    actor: str,
    summary: str,
    task_id: str | None = None,
    approval_id: str | None = None,
    risk_level: RiskLevel | None = None,
    decision: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditEventRecord:
    event = AuditEventRecord(
        id="AUD-" + uuid4().hex[:12].upper(),
        event_type=event_type,
        actor=actor,
        task_id=task_id,
        approval_id=approval_id,
        risk_level=risk_level,
        decision=decision,
        summary=summary[:500],
        metadata=metadata or {},
        created_at=datetime.now(UTC).isoformat(),
    )
    connection.execute(
        """
        INSERT INTO audit_events
            (id, event_type, actor, task_id, approval_id, risk_level, decision, summary, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event.id,
            event.event_type,
            event.actor,
            event.task_id,
            event.approval_id,
            event.risk_level,
            event.decision,
            event.summary,
            json.dumps(event.metadata, separators=(",", ":")),
            event.created_at,
        ),
    )
    return event


def _read_emergency_stop(connection: sqlite3.Connection) -> tuple[bool, str, str | None]:
    rows = {
        row["key"]: (row["value"], row["updated_at"])
        for row in connection.execute(
            "SELECT key, value, updated_at FROM system_state WHERE key IN ('emergency_stop', 'emergency_stop_reason')"
        ).fetchall()
    }
    flag_value, flag_updated = rows.get("emergency_stop", ("false", None))
    reason_value, _ = rows.get("emergency_stop_reason", ("", None))
    return flag_value.lower() == "true", reason_value, flag_updated


def _ensure_not_emergency_stopped() -> None:
    with connect_db() as connection:
        stopped, reason, _ = _read_emergency_stop(connection)
    if stopped:
        detail = f"M.A.R.S is paused by emergency stop. {reason}".strip()
        raise HTTPException(status_code=423, detail=detail)


def row_to_attachment(row: sqlite3.Row) -> TaskAttachmentRecord:
    return TaskAttachmentRecord(**dict(row))


def row_to_project_file(row: sqlite3.Row) -> ProjectFileRecord:
    return ProjectFileRecord(**dict(row))


def safe_attachment_filename(value: str | None) -> str:
    basename = (value or "attachment").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", basename).strip("._")[:120]
    return cleaned or "attachment"


def attachment_signature_is_valid(extension: str, content: bytes) -> bool:
    signatures = {
        ".pdf": lambda data: data.startswith(b"%PDF-"),
        ".png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".webp": lambda data: len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP",
        ".docx": lambda data: data.startswith(b"PK\x03\x04"),
    }
    validate = signatures.get(extension)
    return validate(content) if validate else True


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host in {"localhost", "testclient"}


def remote_request_is_authorized(
    host: str | None,
    authorization: str | None,
    tailscale_identity_present: bool = False,
) -> bool:
    # Tailscale Serve terminates HTTPS and proxies to this loopback service.
    # Its identity headers are stripped from incoming requests and added by
    # Serve, so they distinguish proxied remote traffic from local desktop use.
    if is_loopback_host(host) and not tailscale_identity_present:
        return True
    expected_token = os.getenv("MARS_REMOTE_API_TOKEN", "").strip()
    if not expected_token or not authorization:
        return False
    scheme, _, provided_token = authorization.partition(" ")
    return scheme.lower() == "bearer" and bool(provided_token) and compare_digest(
        expected_token, provided_token.strip()
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_db()
    yield


ALLOWED_BROWSER_ORIGINS = {
    "http://127.0.0.1:1420",
    "http://localhost:1420",
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
}

app = FastAPI(
    title="M.A.R.S Local API",
    version="0.1.0",
    description="Loopback API contract for the M.A.R.S Experience Plane.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_BROWSER_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.middleware("http")
async def authorize_remote_http(request: Request, call_next):
    host = request.client.host if request.client else None
    authorization = request.headers.get("Authorization")
    tailscale_identity_present = bool(request.headers.get("Tailscale-User-Login"))
    if not remote_request_is_authorized(host, authorization, tailscale_identity_present):
        token_configured = bool(os.getenv("MARS_REMOTE_API_TOKEN", "").strip())
        return JSONResponse(
            status_code=401 if token_configured else 403,
            content={"detail": "Authentication required." if token_configured else "Remote API access is disabled."},
            headers={"WWW-Authenticate": "Bearer"} if token_configured else None,
        )
    origin = request.headers.get("Origin")
    if origin and request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin.rstrip("/") not in ALLOWED_BROWSER_ORIGINS:
        return JSONResponse(
            status_code=403,
            content={"detail": "Cross-origin state-changing requests are blocked by security policy."},
        )
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mars-local-api", "version": app.version}


def get_today_model_usage() -> sqlite3.Row:
    today = datetime.now(UTC).date().isoformat()
    with connect_db() as connection:
        return connection.execute(
            """
            SELECT COUNT(*) AS requests,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM model_usage WHERE created_at >= ?
            """,
            (today,),
        ).fetchone()


@app.get("/api/v1/models", response_model=ModelStatus)
def get_model_status() -> ModelStatus:
    row = get_today_model_usage()
    tokens_today = int(row["total_tokens"])
    configured = model_gateway.configured
    return ModelStatus(
        provider=model_gateway.active_provider,
        model=model_gateway.active_model,
        configured=configured,
        status="ready" if configured else "not_configured",
        max_output_tokens=model_gateway.max_output_tokens,
        daily_token_limit=model_gateway.daily_token_limit,
        tokens_today=tokens_today,
        tokens_remaining_today=max(0, model_gateway.daily_token_limit - tokens_today),
        fallback_enabled=model_gateway.fallback_enabled,
        providers=model_gateway.providers_status(),
        requests_today=int(row["requests"]),
        input_tokens_today=int(row["input_tokens"]),
        output_tokens_today=int(row["output_tokens"]),
    )


@app.get("/api/v1/agents", response_model=RegistryStatus)
def list_agents() -> RegistryStatus:
    return RegistryStatus(
        state="not_connected",
        message="No agent execution service is connected.",
        items=[],
    )


@app.get("/api/v1/capabilities", response_model=RegistryStatus)
def list_capabilities() -> RegistryStatus:
    remote_token_configured = bool(os.getenv("MARS_REMOTE_API_TOKEN", "").strip())
    return RegistryStatus(
        state="partial",
        message="This registry reports current service capabilities; it does not authorize actions.",
        items=[
            {"name": "Local task intake", "status": "available", "detail": "Requests can be saved and reviewed locally."},
            {
                "name": "Model text generation",
                "status": "available" if model_gateway.configured else "not_configured",
                "detail": f"{model_gateway.active_provider} · {model_gateway.active_model}",
            },
            {
                "name": "Private remote API",
                "status": "enabled" if remote_token_configured else "disabled",
                "detail": (
                    "Bearer authentication is configured; use Tailscale Serve for HTTPS mobile access."
                    if remote_token_configured
                    else "Set MARS_REMOTE_API_TOKEN before exposing the API through Tailscale."
                ),
            },
            {"name": "Task execution", "status": "not_connected", "detail": "Saved requests are not executed."},
            {"name": "Application integrations", "status": "not_connected", "detail": "No external application connectors are registered."},
        ],
    )


@app.get("/api/v1/integrations", response_model=RegistryStatus)
def list_integrations() -> RegistryStatus:
    return RegistryStatus(
        state="not_connected",
        message="No external application connectors are registered.",
        items=[],
    )


@app.get("/api/v1/system/status", response_model=SystemControlState)
def get_system_status() -> SystemControlState:
    with connect_db() as connection:
        stopped, reason, updated_at = _read_emergency_stop(connection)
        pending_approvals = int(
            connection.execute(
                "SELECT COUNT(*) AS count FROM approval_requests WHERE status = 'pending'"
            ).fetchone()["count"]
        )
        planned_tasks = int(
            connection.execute(
                "SELECT COUNT(*) AS count FROM tasks WHERE plan_status = 'planned' AND status != 'cancelled'"
            ).fetchone()["count"]
        )
        queued_tasks = int(
            connection.execute(
                "SELECT COUNT(*) AS count FROM tasks WHERE status = 'queued'"
            ).fetchone()["count"]
        )
    return SystemControlState(
        emergency_stop=stopped,
        reason=reason,
        updated_at=updated_at,
        active_provider=model_gateway.active_provider,
        active_model=model_gateway.active_model,
        model_configured=model_gateway.configured,
        pending_approvals=pending_approvals,
        planned_tasks=planned_tasks,
        queued_tasks=queued_tasks,
    )


@app.post("/api/v1/system/emergency-stop", response_model=SystemControlState)
async def engage_emergency_stop(payload: EmergencyStopRequest) -> SystemControlState:
    reason = payload.reason.strip() or "Paused by user from M.A.R.S Control Room."
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO system_state (key, value, updated_at) VALUES ('emergency_stop', 'true', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = 'true', updated_at = excluded.updated_at",
            (now,),
        )
        connection.execute(
            "INSERT INTO system_state (key, value, updated_at) VALUES ('emergency_stop_reason', ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (reason, now),
        )
        audit = record_audit_event(
            connection,
            event_type="system.emergency_stop",
            actor="user",
            risk_level="R0",
            decision="paused",
            summary=f"Emergency stop engaged: {reason}",
        )
    await event_hub.broadcast({"type": "system.emergency_stop", "audit": audit.model_dump()})
    return get_system_status()


@app.post("/api/v1/system/resume", response_model=SystemControlState)
async def resume_system() -> SystemControlState:
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO system_state (key, value, updated_at) VALUES ('emergency_stop', 'false', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = 'false', updated_at = excluded.updated_at",
            (now,),
        )
        connection.execute(
            "INSERT INTO system_state (key, value, updated_at) VALUES ('emergency_stop_reason', '', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = '', updated_at = excluded.updated_at",
            (now,),
        )
        audit = record_audit_event(
            connection,
            event_type="system.resumed",
            actor="user",
            risk_level="R0",
            decision="resumed",
            summary="M.A.R.S resumed from emergency stop.",
        )
    await event_hub.broadcast({"type": "system.resumed", "audit": audit.model_dump()})
    return get_system_status()


@app.get("/api/v1/capabilities/discovery", response_model=CapabilityCatalog)
def get_capability_discovery(refresh: bool = False) -> CapabilityCatalog:
    with connect_db() as connection:
        stopped, _, _ = _read_emergency_stop(connection)
    return discover_capabilities(
        model_configured=model_gateway.configured,
        active_provider=model_gateway.active_provider,
        active_model=model_gateway.active_model,
        remote_token_configured=bool(os.getenv("MARS_REMOTE_API_TOKEN", "").strip()),
        emergency_stop=stopped,
        force_refresh=refresh,
    )


@app.post("/api/v1/capabilities/gaps", response_model=CapabilityGapReport)
def check_capability_gaps(payload: CapabilityGapRequest) -> CapabilityGapReport:
    with connect_db() as connection:
        stopped, _, _ = _read_emergency_stop(connection)
    catalog = discover_capabilities(
        model_configured=model_gateway.configured,
        active_provider=model_gateway.active_provider,
        active_model=model_gateway.active_model,
        remote_token_configured=bool(os.getenv("MARS_REMOTE_API_TOKEN", "").strip()),
        emergency_stop=stopped,
    )
    return analyze_capability_gaps(payload.requirements, catalog)


@app.get("/api/v1/audit-events", response_model=list[AuditEventRecord])
def list_audit_events(limit: int = 100) -> list[AuditEventRecord]:
    bounded_limit = max(1, min(limit, 200))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT id, event_type, actor, task_id, approval_id, risk_level, decision, summary, metadata_json, created_at "
            "FROM audit_events ORDER BY created_at DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    return [row_to_audit_event(row) for row in rows]


@app.get("/api/v1/approval-requests", response_model=list[ApprovalRequestRecord])
def list_approval_requests(limit: int = 100) -> list[ApprovalRequestRecord]:
    bounded_limit = max(1, min(limit, MAX_PENDING_APPROVAL_REQUESTS))
    with connect_db() as connection:
        rows = connection.execute(
            f"SELECT {APPROVAL_COLUMNS} FROM approval_requests ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    return [row_to_approval_request(row) for row in rows]


def send_approval_push_notifications(expo_push_tokens: list[str]) -> None:
    if not expo_push_tokens:
        return
    messages = [
        {
            "to": token,
            "title": "M.A.R.S approval waiting",
            "body": "Open M.A.R.S to review a request.",
            "sound": "default",
            "data": {"type": "approval.pending"},
        }
        for token in expo_push_tokens[:100]
    ]
    request = UrlRequest(
        "https://exp.host/--/api/v2/push/send",
        data=json.dumps(messages).encode("utf-8"),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            result = json.loads(response.read())
    except Exception:
        # Push failures must not prevent an approval from being saved.
        return
    tickets = result.get("data", []) if isinstance(result, dict) else []
    stale_tokens: list[str] = []
    for index, ticket in enumerate(tickets):
        details = ticket.get("details") if isinstance(ticket, dict) else None
        if index < len(messages) and isinstance(details, dict) and details.get("error") == "DeviceNotRegistered":
            stale_tokens.append(expo_push_tokens[index])
    if stale_tokens:
        with connect_db() as connection:
            connection.executemany(
                "DELETE FROM push_subscriptions WHERE expo_push_token = ?",
                [(token,) for token in stale_tokens],
            )


@app.post("/api/v1/push-subscriptions", status_code=201)
def create_push_subscription(payload: PushSubscriptionCreate) -> dict[str, bool]:
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        existing = connection.execute(
            "SELECT expo_push_token FROM push_subscriptions WHERE expo_push_token = ?",
            (payload.expo_push_token,),
        ).fetchone()
        if existing is None:
            count = connection.execute("SELECT COUNT(*) AS count FROM push_subscriptions").fetchone()["count"]
            if count >= MAX_PUSH_SUBSCRIPTIONS:
                raise HTTPException(status_code=409, detail="The push subscription limit has been reached.")
        connection.execute(
            "INSERT INTO push_subscriptions (expo_push_token, created_at, updated_at) VALUES (?, ?, ?) ON CONFLICT(expo_push_token) DO UPDATE SET updated_at = excluded.updated_at",
            (payload.expo_push_token, now, now),
        )
    return {"enabled": True}


@app.delete("/api/v1/push-subscriptions", status_code=204)
def delete_push_subscription(payload: PushSubscriptionCreate) -> Response:
    with connect_db() as connection:
        connection.execute("DELETE FROM push_subscriptions WHERE expo_push_token = ?", (payload.expo_push_token,))
    return Response(status_code=204)


@app.post("/api/v1/approval-requests", response_model=ApprovalRequestRecord, status_code=201)
async def create_approval_request(payload: ApprovalRequestCreate, background_tasks: BackgroundTasks) -> ApprovalRequestRecord:
    title = payload.title.strip()
    source = payload.source.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Approval title must contain text.")
    if not source:
        raise HTTPException(status_code=422, detail="Approval source must contain text.")
    approval_id = "APR-" + uuid4().hex[:12].upper()
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if payload.task_id is not None:
            task = connection.execute("SELECT id FROM tasks WHERE id = ?", (payload.task_id,)).fetchone()
            if task is None:
                raise HTTPException(status_code=404, detail="Task not found.")
        pending_count = connection.execute(
            "SELECT COUNT(*) AS count FROM approval_requests WHERE status = 'pending'"
        ).fetchone()["count"]
        if pending_count >= MAX_PENDING_APPROVAL_REQUESTS:
            raise HTTPException(status_code=409, detail="The approval inbox is full.")
        connection.execute(
            "INSERT INTO approval_requests (id, title, detail, source, task_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)",
            (approval_id, title, payload.detail.strip(), source, payload.task_id, now, now),
        )
        row = connection.execute(
            f"SELECT {APPROVAL_COLUMNS} FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
        push_tokens = [
            subscription["expo_push_token"]
            for subscription in connection.execute("SELECT expo_push_token FROM push_subscriptions").fetchall()
        ]
        record_audit_event(
            connection,
            event_type="approval.created",
            actor=source,
            task_id=payload.task_id,
            approval_id=approval_id,
            decision="pending",
            summary=f"Approval requested: {title}",
        )
    assert row is not None
    record = row_to_approval_request(row)
    if push_tokens:
        background_tasks.add_task(send_approval_push_notifications, push_tokens)
    await event_hub.broadcast({"type": "approval.created", "approval": record.model_dump()})
    return record


async def resolve_approval_request(approval_id: str, decision: Literal["approved", "rejected"]) -> ApprovalRequestRecord:
    updated_at = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            f"SELECT {APPROVAL_COLUMNS} FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail="This approval request has already been resolved.")
        expires_at = row["expires_at"]
        if expires_at:
            try:
                if datetime.fromisoformat(expires_at) <= datetime.now(UTC):
                    raise HTTPException(status_code=409, detail="This approval request has expired.")
            except ValueError as exc:
                raise HTTPException(status_code=409, detail="This approval request has an invalid expiry timestamp.") from exc
        consumed_value = updated_at if decision == "rejected" else None
        connection.execute(
            "UPDATE approval_requests SET status = ?, updated_at = ?, consumed_at = ? WHERE id = ?",
            (decision, updated_at, consumed_value, approval_id),
        )
        connection.execute(
            "UPDATE task_nodes SET status = ? WHERE approval_id = ? AND status = 'awaiting_approval'",
            (decision, approval_id),
        )
        resolved_row = connection.execute(
            f"SELECT {APPROVAL_COLUMNS} FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
        record_audit_event(
            connection,
            event_type=f"approval.{decision}",
            actor="user",
            task_id=row["task_id"],
            approval_id=approval_id,
            risk_level=row["risk_level"],
            decision=decision,
            summary=f"Approval {decision}: {row['title']}",
            metadata={"action_hash": row["action_hash"]} if row["action_hash"] else {},
        )
    assert resolved_row is not None
    record = row_to_approval_request(resolved_row)
    await event_hub.broadcast({"type": "approval.updated", "approval": record.model_dump()})
    return record


@app.post("/api/v1/approval-requests/{approval_id}/approve", response_model=ApprovalRequestRecord)
async def approve_approval_request(approval_id: str) -> ApprovalRequestRecord:
    return await resolve_approval_request(approval_id, "approved")


@app.post("/api/v1/approval-requests/{approval_id}/reject", response_model=ApprovalRequestRecord)
async def reject_approval_request(approval_id: str) -> ApprovalRequestRecord:
    return await resolve_approval_request(approval_id, "rejected")


@app.get("/api/v1/approvals", response_model=RegistryStatus)
def list_approvals() -> RegistryStatus:
    return RegistryStatus(
        state="partial",
        message="The local approval inbox is available. Approving or rejecting a request records your decision but does not execute an action.",
        items=[],
    )


@app.get("/api/v1/logs", response_model=TaskLogStatus)
def list_logs(limit: int = 50) -> TaskLogStatus:
    tasks = list_tasks(limit)
    return TaskLogStatus(
        message="Showing saved task history. Tool and execution logs are not available yet.",
        items=[
            TaskLogEntry(
                id=task.id,
                title=task.title,
                status=task.status,
                detail=task.detail,
                created_at=task.created_at,
            )
            for task in tasks
        ],
    )


def _invoke_model_gateway(
    *,
    prompt: str,
    requested_max_output_tokens: int | None,
    response_schema: dict[str, Any] | None = None,
    purpose: Literal["general", "voice"] = "general",
) -> GenerateResponse:
    _ensure_not_emergency_stopped()
    request_id = "GEN-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    if purpose == "voice" and not model_gateway.voice_configured:
        raise HTTPException(
            status_code=503,
            detail="No approved Voice Centre provider is enabled. Configure Gemini or enable the Groq fallback.",
        )
    if purpose == "general" and not model_gateway.configured:
        raise HTTPException(
            status_code=503,
            detail="No enabled model provider is configured. Configure Gemini or NVIDIA, or enable a backend fallback.",
        )

    max_output_tokens = model_gateway.output_token_limit(requested_max_output_tokens)
    estimated_input_tokens = len(prompt.encode("utf-8"))
    reserved_tokens = estimated_input_tokens + max_output_tokens
    with model_generation_lock:
        usage_today = get_today_model_usage()
        tokens_today = int(usage_today["total_tokens"])
        if tokens_today + reserved_tokens > model_gateway.daily_token_limit:
            now = datetime.now(UTC)
            reset_at = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            retry_after = max(1, int((reset_at - now).total_seconds()))
            raise HTTPException(
                status_code=429,
                detail="The daily model token allowance is exhausted.",
                headers={"Retry-After": str(retry_after)},
            )

        try:
            generate = model_gateway.generate_voice if purpose == "voice" else model_gateway.generate
            result = generate(prompt, max_output_tokens, response_schema)
        except ModelNotConfiguredError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "No approved Voice Centre provider is enabled. Configure Gemini or enable the Groq fallback."
                    if purpose == "voice"
                    else "No enabled model provider is configured. Configure Gemini or NVIDIA, or enable a backend fallback."
                ),
            ) from exc
        except ModelProviderError as exc:
            if exc.status_code == 429:
                headers = {"Retry-After": str(max(1, int(exc.retry_after)))} if exc.retry_after else None
                raise HTTPException(
                    status_code=429,
                    detail="The model provider rate limit was reached.",
                    headers=headers,
                ) from exc
            if exc.status_code is None and exc.retryable:
                raise HTTPException(
                    status_code=503,
                    detail="Could not connect to the model provider. Check network access from the MARS host and try again.",
                ) from exc
            status_code = 503 if exc.retryable else 502
            raise HTTPException(status_code=status_code, detail="The model provider request failed.") from exc

        usage_estimated = result.usage.total_tokens == 0
        usage = result.usage
        if usage_estimated:
            input_tokens = max(usage.input_tokens, estimated_input_tokens)
            output_tokens = max(usage.output_tokens, max_output_tokens)
            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=input_tokens + output_tokens,
            )
        with connect_db() as connection:
            connection.execute(
                """
                INSERT INTO model_usage
                    (request_id, provider, model, input_tokens, output_tokens, total_tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    result.provider,
                    result.model,
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.total_tokens,
                    created_at,
                ),
            )
        structured_data: Any | None = None
        if response_schema is not None:
            try:
                structured_data = json.loads(result.text)
                Draft202012Validator(response_schema).validate(structured_data)
            except (json.JSONDecodeError, JsonSchemaValidationError) as exc:
                raise HTTPException(
                    status_code=502,
                    detail="Structured model output did not match the requested schema.",
                ) from exc
    return GenerateResponse(
        request_id=request_id,
        provider=result.provider,
        model=result.model,
        text=result.text,
        structured_data=structured_data,
        usage=usage,
        usage_estimated=usage_estimated,
        created_at=created_at,
    )


@app.post("/api/v1/models/generate", response_model=GenerateResponse)
def generate_text(payload: GenerateRequest) -> GenerateResponse:
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Prompt must contain text.")
    return _invoke_model_gateway(
        prompt=prompt,
        requested_max_output_tokens=payload.max_output_tokens,
        response_schema=payload.response_schema,
        purpose=payload.purpose,
    )


@app.post("/api/v1/models/probe", response_model=ModelProbeResponse)
def probe_model_provider() -> ModelProbeResponse:
    started = time.perf_counter()
    result = _invoke_model_gateway(
        prompt="Reply with ok.",
        requested_max_output_tokens=16,
        purpose="general",
    )
    latency_ms = max(0, int((time.perf_counter() - started) * 1000))
    with connect_db() as connection:
        record_audit_event(
            connection,
            event_type="model.probe",
            actor="user",
            risk_level="R0",
            decision="ok",
            summary=f"Model provider connectivity verified ({result.provider} · {result.model} · {latency_ms} ms).",
            metadata={"provider": result.provider, "model": result.model, "latency_ms": latency_ms},
        )
    return ModelProbeResponse(
        ok=True,
        provider=result.provider,
        model=result.model,
        latency_ms=latency_ms,
        usage=result.usage,
        detail=f"Connected to {result.provider} ({result.model}) in {latency_ms} ms.",
    )


@app.get("/api/v1/tasks", response_model=list[TaskRecord])
def list_tasks(limit: int = 50) -> list[TaskRecord]:
    bounded_limit = max(1, min(limit, 100))
    with connect_db() as connection:
        rows = connection.execute(
            f"SELECT {TASK_COLUMNS} FROM tasks ORDER BY created_at DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    return [row_to_task(row) for row in rows]


@app.get("/api/v1/projects", response_model=list[ProjectRecord])
def list_projects(limit: int = 50) -> list[ProjectRecord]:
    bounded_limit = max(1, min(limit, 100))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT id, name, description, status, created_at FROM projects ORDER BY created_at DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    return [row_to_project(row) for row in rows]


@app.get("/api/v1/memories", response_model=list[MemoryRecord])
def list_memories(limit: int = 500) -> list[MemoryRecord]:
    bounded_limit = max(1, min(limit, 500))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT id, text, created_at, updated_at FROM personal_memories ORDER BY updated_at DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    return [row_to_memory(row) for row in rows]


@app.post("/api/v1/memories", response_model=MemoryRecord, status_code=201)
async def create_memory(payload: MemoryCreate) -> MemoryRecord:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Preference must contain text.")
    memory_id = payload.id or "MEM-" + uuid4().hex[:12].upper()
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT id, text, created_at, updated_at FROM personal_memories WHERE id = ?",
            (memory_id,),
        ).fetchone()
        if existing is not None:
            if existing["text"] != text:
                raise HTTPException(status_code=409, detail="A different preference already uses this ID.")
            return row_to_memory(existing)
        count = connection.execute("SELECT COUNT(*) AS count FROM personal_memories").fetchone()["count"]
        if count >= 500:
            raise HTTPException(status_code=409, detail="The profile can store at most 500 preferences.")
        connection.execute(
            "INSERT INTO personal_memories (id, text, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (memory_id, text, now, now),
        )
        row = connection.execute(
            "SELECT id, text, created_at, updated_at FROM personal_memories WHERE id = ?",
            (memory_id,),
        ).fetchone()
    assert row is not None
    record = row_to_memory(row)
    await event_hub.broadcast({"type": "memory.created", "memory": record.model_dump()})
    return record


@app.patch("/api/v1/memories/{memory_id}", response_model=MemoryRecord)
async def update_memory(memory_id: str, payload: MemoryUpdate) -> MemoryRecord:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Preference must contain text.")
    updated_at = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        cursor = connection.execute(
            "UPDATE personal_memories SET text = ?, updated_at = ? WHERE id = ?",
            (text, updated_at, memory_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Preference not found.")
        row = connection.execute(
            "SELECT id, text, created_at, updated_at FROM personal_memories WHERE id = ?",
            (memory_id,),
        ).fetchone()
    assert row is not None
    record = row_to_memory(row)
    await event_hub.broadcast({"type": "memory.updated", "memory": record.model_dump()})
    return record


@app.delete("/api/v1/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: str) -> Response:
    with connect_db() as connection:
        cursor = connection.execute("DELETE FROM personal_memories WHERE id = ?", (memory_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Preference not found.")
    await event_hub.broadcast({"type": "memory.deleted", "id": memory_id})
    return Response(status_code=204)


@app.get("/api/v1/projects/{project_id}", response_model=ProjectRecord)
def get_project(project_id: str) -> ProjectRecord:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT id, name, description, status, created_at FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return row_to_project(row)


@app.post("/api/v1/projects", response_model=ProjectRecord, status_code=201)
def create_project(payload: ProjectCreate) -> ProjectRecord:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Project name must contain text.")
    project = ProjectRecord(
        id="PROJ-" + uuid4().hex[:8].upper(),
        name=name,
        description=payload.description.strip(),
        status="active",
        created_at=datetime.now(UTC).isoformat(),
    )
    with connect_db() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, description, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (project.id, project.name, project.description, project.status, project.created_at),
        )
    return project


@app.post("/api/v1/projects/{project_id}/archive", response_model=ProjectRecord)
def archive_project(project_id: str) -> ProjectRecord:
    with connect_db() as connection:
        connection.execute("UPDATE projects SET status = 'archived' WHERE id = ?", (project_id,))
        row = connection.execute(
            "SELECT id, name, description, status, created_at FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return row_to_project(row)


@app.get("/api/v1/projects/{project_id}/memories", response_model=list[ProjectMemoryRecord])
def list_project_memories(project_id: str, limit: int = 200) -> list[ProjectMemoryRecord]:
    bounded_limit = max(1, min(limit, MAX_PROJECT_MEMORIES))
    with connect_db() as connection:
        project = connection.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        rows = connection.execute(
            "SELECT id, project_id, text, created_at, updated_at FROM project_memories WHERE project_id = ? ORDER BY updated_at DESC LIMIT ?",
            (project_id, bounded_limit),
        ).fetchall()
    return [row_to_project_memory(row) for row in rows]


@app.post("/api/v1/projects/{project_id}/memories", response_model=ProjectMemoryRecord, status_code=201)
async def create_project_memory(project_id: str, payload: ProjectMemoryCreate) -> ProjectMemoryRecord:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Project memory must contain text.")
    memory_id = "PMEM-" + uuid4().hex[:12].upper()
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM project_memories WHERE project_id = ?", (project_id,)
        ).fetchone()["count"]
        if count >= MAX_PROJECT_MEMORIES:
            raise HTTPException(status_code=409, detail="A project can store at most 200 memories.")
        connection.execute(
            "INSERT INTO project_memories (id, project_id, text, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (memory_id, project_id, text, now, now),
        )
        row = connection.execute(
            "SELECT id, project_id, text, created_at, updated_at FROM project_memories WHERE id = ?",
            (memory_id,),
        ).fetchone()
    assert row is not None
    record = row_to_project_memory(row)
    await event_hub.broadcast({"type": "project.memory.created", "memory": record.model_dump()})
    return record


@app.patch("/api/v1/projects/{project_id}/memories/{memory_id}", response_model=ProjectMemoryRecord)
async def update_project_memory(
    project_id: str, memory_id: str, payload: ProjectMemoryUpdate
) -> ProjectMemoryRecord:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Project memory must contain text.")
    updated_at = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        cursor = connection.execute(
            "UPDATE project_memories SET text = ?, updated_at = ? WHERE project_id = ? AND id = ?",
            (text, updated_at, project_id, memory_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Project memory not found.")
        row = connection.execute(
            "SELECT id, project_id, text, created_at, updated_at FROM project_memories WHERE project_id = ? AND id = ?",
            (project_id, memory_id),
        ).fetchone()
    assert row is not None
    record = row_to_project_memory(row)
    await event_hub.broadcast({"type": "project.memory.updated", "memory": record.model_dump()})
    return record


@app.delete("/api/v1/projects/{project_id}/memories/{memory_id}", status_code=204)
async def delete_project_memory(project_id: str, memory_id: str) -> Response:
    with connect_db() as connection:
        cursor = connection.execute(
            "DELETE FROM project_memories WHERE project_id = ? AND id = ?", (project_id, memory_id)
        )
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Project memory not found.")
    await event_hub.broadcast({"type": "project.memory.deleted", "project_id": project_id, "id": memory_id})
    return Response(status_code=204)


@app.get("/api/v1/projects/{project_id}/files", response_model=list[ProjectFileRecord])
def list_project_files(project_id: str, limit: int = 100) -> list[ProjectFileRecord]:
    bounded_limit = max(1, min(limit, MAX_PROJECT_FILES))
    with connect_db() as connection:
        project = connection.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        rows = connection.execute(
            "SELECT id, project_id, filename, media_type, size_bytes, sha256, created_at FROM project_files WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, bounded_limit),
        ).fetchall()
    return [row_to_project_file(row) for row in rows]


@app.post("/api/v1/projects/{project_id}/files", response_model=ProjectFileRecord, status_code=201)
async def upload_project_file(project_id: str, file: UploadFile = File(...)) -> ProjectFileRecord:
    with connect_db() as connection:
        project = connection.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM project_files WHERE project_id = ?", (project_id,)
        ).fetchone()["count"]
    if count >= MAX_PROJECT_FILES:
        raise HTTPException(status_code=409, detail="A project can contain at most 50 files.")

    filename = safe_attachment_filename(file.filename)
    extension = Path(filename).suffix.lower()
    media_type = (file.content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
    if extension not in ALLOWED_ATTACHMENT_TYPES or media_type not in ALLOWED_ATTACHMENT_TYPES[extension]:
        raise HTTPException(status_code=415, detail="Use a PDF, DOCX, TXT, Markdown, CSV, JSON, PNG, JPEG, HEIC, HEIF, or WebP file.")

    content = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if not content:
        raise HTTPException(status_code=422, detail="The selected file is empty.")
    if len(content) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Project files must be 15 MB or smaller.")
    if not attachment_signature_is_valid(extension, content):
        raise HTTPException(status_code=415, detail="The file content does not match its extension.")

    file_id = "FILE-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    storage_key = f"project-files/{file_id}{extension}"
    data_root = DATA_DIR.resolve()
    project_file_directory = DATA_DIR / "project-files"
    project_file_directory.mkdir(parents=True, exist_ok=True)
    resolved_directory = project_file_directory.resolve()
    try:
        resolved_directory.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Project file storage must remain inside the configured data directory.") from exc
    stored_path = resolved_directory / f"{file_id}{extension}"
    stored_path.write_bytes(content)

    try:
        with connect_db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            project = connection.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
            count = connection.execute(
                "SELECT COUNT(*) AS count FROM project_files WHERE project_id = ?", (project_id,)
            ).fetchone()["count"]
            if project is None:
                raise HTTPException(status_code=404, detail="Project not found.")
            if count >= MAX_PROJECT_FILES:
                raise HTTPException(status_code=409, detail="A project can contain at most 50 files.")
            connection.execute(
                "INSERT INTO project_files (id, project_id, filename, media_type, size_bytes, sha256, storage_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (file_id, project_id, filename, media_type, len(content), hashlib.sha256(content).hexdigest(), storage_key, created_at),
            )
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    record = ProjectFileRecord(
        id=file_id,
        project_id=project_id,
        filename=filename,
        media_type=media_type,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        created_at=created_at,
    )
    await event_hub.broadcast({"type": "project.files.updated", "project_id": project_id})
    return record


@app.get("/api/v1/projects/{project_id}/files/{file_id}/download")
def download_project_file(project_id: str, file_id: str) -> FileResponse:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT storage_key, filename, media_type FROM project_files WHERE project_id = ? AND id = ?",
            (project_id, file_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project file not found.")
    data_root = DATA_DIR.resolve()
    stored_path = (DATA_DIR / row["storage_key"]).resolve()
    try:
        stored_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Project file storage path is invalid.") from exc
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Project file is missing from local storage.")
    return FileResponse(stored_path, media_type=row["media_type"], filename=row["filename"])


@app.delete("/api/v1/projects/{project_id}/files/{file_id}", status_code=204)
async def delete_project_file(project_id: str, file_id: str) -> Response:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT storage_key FROM project_files WHERE project_id = ? AND id = ?",
            (project_id, file_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Project file not found.")
        data_root = DATA_DIR.resolve()
        stored_path = (DATA_DIR / row["storage_key"]).resolve()
        try:
            stored_path.relative_to(data_root)
        except ValueError as exc:
            raise HTTPException(status_code=500, detail="Project file storage path is invalid.") from exc
        stored_path.unlink(missing_ok=True)
        connection.execute(
            "DELETE FROM project_files WHERE project_id = ? AND id = ?", (project_id, file_id)
        )
    await event_hub.broadcast({"type": "project.files.updated", "project_id": project_id})
    return Response(status_code=204)


@app.get("/api/v1/tasks/{task_id}", response_model=TaskRecord)
def get_task(task_id: str) -> TaskRecord:
    with connect_db() as connection:
        row = connection.execute(
            f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return row_to_task(row)


def _load_opt_in_context(
    *,
    project_id: str | None,
    include_personal_preferences: bool,
    include_project_memory: bool,
    include_project_files_metadata: bool,
) -> tuple[str, ContextManifest]:
    project_data: dict[str, Any] | None = None
    project_files: list[dict[str, Any]] = []
    project_memories: list[str] = []
    personal_preferences: list[str] = []
    with connect_db() as connection:
        if project_id:
            project_row = connection.execute(
                "SELECT id, name, description, status, created_at FROM projects WHERE id = ?",
                (project_id,),
            ).fetchone()
            if project_row is None:
                raise HTTPException(status_code=404, detail="Project not found.")
            project_data = dict(project_row)
            if include_project_files_metadata:
                project_files = [
                    dict(row)
                    for row in connection.execute(
                        "SELECT filename, media_type, size_bytes FROM project_files WHERE project_id = ? ORDER BY created_at DESC LIMIT 30",
                        (project_id,),
                    ).fetchall()
                ]
            if include_project_memory:
                project_memories = [
                    row["text"]
                    for row in connection.execute(
                        "SELECT text FROM project_memories WHERE project_id = ? ORDER BY updated_at DESC LIMIT 20",
                        (project_id,),
                    ).fetchall()
                ]
        if include_personal_preferences:
            personal_preferences = [
                row["text"]
                for row in connection.execute(
                    "SELECT text FROM personal_memories ORDER BY updated_at DESC LIMIT 20"
                ).fetchall()
            ]
    return build_context_bundle(
        project=project_data,
        project_files=project_files,
        project_memories=project_memories,
        personal_preferences=personal_preferences,
        include_project_memory=include_project_memory,
        include_personal_preferences=include_personal_preferences,
        include_project_files_metadata=include_project_files_metadata,
    )


def _persist_task_plan(
    *,
    connection: sqlite3.Connection,
    task_id: str,
    evaluated: Any,
    context_manifest: ContextManifest,
    provider: str,
    model: str,
    now: str,
) -> tuple[TaskPlanRecord, list[TaskNodeRecord], list[ApprovalRequestRecord]]:
    plan_id = "PLAN-" + uuid4().hex[:12].upper()
    connection.execute(
        """
        INSERT INTO task_plans
            (id, task_id, intent_json, plan_summary, context_manifest_json, capability_gaps_json,
             policy_summary, provider, model, overall_risk_level, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            plan_id,
            task_id,
            evaluated.intent.model_dump_json(),
            evaluated.plan_summary,
            context_manifest.model_dump_json(),
            evaluated.capability_gaps.model_dump_json(),
            evaluated.policy_summary,
            provider,
            model,
            evaluated.overall_risk_level,
            now,
        ),
    )
    created_approvals: list[ApprovalRequestRecord] = []
    node_records: list[TaskNodeRecord] = []
    for step in evaluated.steps:
        approval_id: str | None = None
        if step.policy_decision == "blocked":
            node_status = "blocked"
        elif step.requires_approval:
            node_status = "awaiting_approval"
            pending_count = connection.execute(
                "SELECT COUNT(*) AS count FROM approval_requests WHERE status = 'pending'"
            ).fetchone()["count"]
            if pending_count >= MAX_PENDING_APPROVAL_REQUESTS:
                raise HTTPException(status_code=409, detail="The approval inbox is full.")
            approval_id = "APR-" + uuid4().hex[:12].upper()
            expires_at = (
                datetime.now(UTC) + timedelta(hours=step.expires_in_hours or 24)
            ).isoformat()
            approval_detail = (
                f"{step.description}\n\n"
                f"Target: {step.action_target}\n"
                f"Risk: {step.risk_level} — {step.policy_reason}"
            )
            connection.execute(
                """
                INSERT INTO approval_requests
                    (id, title, detail, source, task_id, status, created_at, updated_at,
                     risk_level, action_hash, bound_target, expires_at, consumed_at)
                VALUES (?, ?, ?, 'Policy Engine', ?, 'pending', ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    approval_id,
                    step.title[:160],
                    approval_detail[:2000],
                    task_id,
                    now,
                    now,
                    step.risk_level,
                    step.action_hash,
                    step.action_target[:240],
                    expires_at,
                ),
            )
            approval_row = connection.execute(
                f"SELECT {APPROVAL_COLUMNS} FROM approval_requests WHERE id = ?",
                (approval_id,),
            ).fetchone()
            assert approval_row is not None
            created_approvals.append(row_to_approval_request(approval_row))
        else:
            node_status = "planned"

        node_id = "NODE-" + uuid4().hex[:12].upper()
        connection.execute(
            """
            INSERT INTO task_nodes
                (id, plan_id, task_id, step_key, position, title, description, agent_role,
                 required_capability, depends_on_json, risk_level, policy_decision, policy_reason,
                 action_target, verification_criteria, capability_status, status, approval_id,
                 action_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                node_id,
                plan_id,
                task_id,
                step.step_key,
                step.position,
                step.title,
                step.description,
                step.agent_role,
                step.required_capability,
                json.dumps(step.depends_on, separators=(",", ":")),
                step.risk_level,
                step.policy_decision,
                step.policy_reason,
                step.action_target,
                step.verification_criteria,
                step.capability_status,
                node_status,
                approval_id,
                step.action_hash,
                now,
            ),
        )
        node_records.append(
            TaskNodeRecord(
                id=node_id,
                plan_id=plan_id,
                task_id=task_id,
                step_key=step.step_key,
                position=step.position,
                title=step.title,
                description=step.description,
                agent_role=step.agent_role,
                required_capability=step.required_capability,
                depends_on=step.depends_on,
                risk_level=step.risk_level,
                policy_decision=step.policy_decision,
                policy_reason=step.policy_reason,
                action_target=step.action_target,
                verification_criteria=step.verification_criteria,
                capability_status=step.capability_status,
                status=node_status,
                approval_id=approval_id,
                action_hash=step.action_hash,
                created_at=now,
            )
        )

    plan_record = TaskPlanRecord(
        id=plan_id,
        task_id=task_id,
        intent=evaluated.intent,
        plan_summary=evaluated.plan_summary,
        context_manifest=context_manifest,
        capability_gaps=evaluated.capability_gaps,
        policy_summary=evaluated.policy_summary,
        provider=provider,
        model=model,
        overall_risk_level=evaluated.overall_risk_level,
        created_at=now,
    )
    return plan_record, node_records, created_approvals


def _run_supervisor_planning(
    *,
    task_id: str,
    objective: str,
    project_id: str | None,
    include_personal_preferences: bool,
    include_project_memory: bool,
    include_project_files_metadata: bool,
) -> tuple[Any, ContextManifest, GenerateResponse]:
    context_text, context_manifest = _load_opt_in_context(
        project_id=project_id,
        include_personal_preferences=include_personal_preferences,
        include_project_memory=include_project_memory,
        include_project_files_metadata=include_project_files_metadata,
    )
    catalog = discover_capabilities(
        model_configured=model_gateway.configured,
        active_provider=model_gateway.active_provider,
        active_model=model_gateway.active_model,
        remote_token_configured=bool(os.getenv("MARS_REMOTE_API_TOKEN", "").strip()),
        emergency_stop=False,
    )
    prompt = build_supervisor_prompt(
        objective=objective,
        context_text=context_text,
        catalog=catalog,
        learned_lessons=[lesson.lesson for lesson in get_active_lessons(connect_db, limit=8)],
    )
    generation = _invoke_model_gateway(
        prompt=prompt,
        requested_max_output_tokens=min(model_gateway.max_output_tokens, 2048),
        response_schema=SUPERVISOR_OUTPUT_SCHEMA,
        purpose="general",
    )
    try:
        draft = SupervisorPlanDraft.model_validate(generation.structured_data)
        evaluated = evaluate_and_finalize_plan(task_id=task_id, draft=draft, catalog=catalog)
    except (PydanticValidationError, PlanValidationError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Generated plan could not be validated: {exc}",
        ) from exc
    return evaluated, context_manifest, generation


@app.post("/api/v1/tasks/plan", response_model=TaskPlanDetail, status_code=201)
async def create_and_plan_task(
    payload: TaskPlanRequest, background_tasks: BackgroundTasks
) -> TaskPlanDetail:
    objective = payload.objective.strip()
    if not objective:
        raise HTTPException(status_code=422, detail="Objective must contain text.")
    _ensure_not_emergency_stopped()
    task_id = "TASK-" + uuid4().hex[:8].upper()
    evaluated, context_manifest, generation = _run_supervisor_planning(
        task_id=task_id,
        objective=objective,
        project_id=payload.project_id,
        include_personal_preferences=payload.include_personal_preferences,
        include_project_memory=payload.include_project_memory,
        include_project_files_metadata=payload.include_project_files_metadata,
    )
    now = datetime.now(UTC).isoformat()
    detail_text = f"Planned ({len(evaluated.steps)} steps · {evaluated.overall_risk_level}). Execution services are not connected yet."
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO tasks
                (id, title, detail, status, agent, created_at, project_id, plan_status, risk_level, interaction_type)
            VALUES (?, ?, ?, 'queued', 'Supervisor (plan only)', ?, ?, 'planned', ?, ?)
            """,
            (
                task_id,
                objective,
                detail_text,
                now,
                payload.project_id,
                evaluated.overall_risk_level,
                evaluated.intent.interaction_type,
            ),
        )
        plan_record, node_records, created_approvals = _persist_task_plan(
            connection=connection,
            task_id=task_id,
            evaluated=evaluated,
            context_manifest=context_manifest,
            provider=generation.provider,
            model=generation.model,
            now=now,
        )
        record_audit_event(
            connection,
            event_type="task.planned",
            actor="supervisor",
            task_id=task_id,
            risk_level=evaluated.overall_risk_level,
            decision="planned",
            summary=f"Planned {len(node_records)} steps for {task_id} ({evaluated.intent.interaction_type}, {evaluated.overall_risk_level}).",
            metadata={
                "provider": generation.provider,
                "model": generation.model,
                "approvals_created": len(created_approvals),
                "context_items": len(context_manifest.items),
            },
        )
        push_tokens = [
            subscription["expo_push_token"]
            for subscription in connection.execute("SELECT expo_push_token FROM push_subscriptions").fetchall()
        ]
        task_row = connection.execute(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?", (task_id,)).fetchone()
    assert task_row is not None
    task_record = row_to_task(task_row)
    if created_approvals and push_tokens:
        background_tasks.add_task(send_approval_push_notifications, push_tokens)
    await event_hub.broadcast({"type": "task.created", "task": task_record.model_dump()})
    await event_hub.broadcast({"type": "task.planned", "task_id": task_id, "plan_id": plan_record.id})
    for approval in created_approvals:
        await event_hub.broadcast({"type": "approval.created", "approval": approval.model_dump()})
    return TaskPlanDetail(
        task=task_record,
        plan=plan_record,
        nodes=node_records,
        approvals_created=created_approvals,
    )


@app.post("/api/v1/tasks/{task_id}/plan", response_model=TaskPlanDetail)
async def plan_existing_task(
    task_id: str, payload: ExistingTaskPlanRequest, background_tasks: BackgroundTasks
) -> TaskPlanDetail:
    _ensure_not_emergency_stopped()
    with connect_db() as connection:
        row = connection.execute(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    existing = row_to_task(row)
    if existing.status != "queued":
        raise HTTPException(status_code=409, detail="Only queued tasks can be planned.")
    if existing.plan_status == "planned":
        raise HTTPException(status_code=409, detail="This task already has a plan.")

    effective_project_id = payload.project_id or existing.project_id
    evaluated, context_manifest, generation = _run_supervisor_planning(
        task_id=task_id,
        objective=existing.title,
        project_id=effective_project_id,
        include_personal_preferences=payload.include_personal_preferences,
        include_project_memory=payload.include_project_memory,
        include_project_files_metadata=payload.include_project_files_metadata,
    )
    now = datetime.now(UTC).isoformat()
    detail_text = f"Planned ({len(evaluated.steps)} steps · {evaluated.overall_risk_level}). Execution services are not connected yet."
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        check_row = connection.execute(
            "SELECT status, plan_status FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if check_row is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        if check_row["status"] != "queued":
            raise HTTPException(status_code=409, detail="Only queued tasks can be planned.")
        if check_row["plan_status"] == "planned":
            raise HTTPException(status_code=409, detail="This task already has a plan.")
        plan_record, node_records, created_approvals = _persist_task_plan(
            connection=connection,
            task_id=task_id,
            evaluated=evaluated,
            context_manifest=context_manifest,
            provider=generation.provider,
            model=generation.model,
            now=now,
        )
        connection.execute(
            """
            UPDATE tasks
            SET detail = ?, agent = 'Supervisor (plan only)', project_id = ?, plan_status = 'planned',
                risk_level = ?, interaction_type = ?
            WHERE id = ?
            """,
            (
                detail_text,
                effective_project_id,
                evaluated.overall_risk_level,
                evaluated.intent.interaction_type,
                task_id,
            ),
        )
        record_audit_event(
            connection,
            event_type="task.planned",
            actor="supervisor",
            task_id=task_id,
            risk_level=evaluated.overall_risk_level,
            decision="planned",
            summary=f"Planned {len(node_records)} steps for {task_id} ({evaluated.intent.interaction_type}, {evaluated.overall_risk_level}).",
            metadata={
                "provider": generation.provider,
                "model": generation.model,
                "approvals_created": len(created_approvals),
            },
        )
        push_tokens = [
            subscription["expo_push_token"]
            for subscription in connection.execute("SELECT expo_push_token FROM push_subscriptions").fetchall()
        ]
        updated_row = connection.execute(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?", (task_id,)).fetchone()
    assert updated_row is not None
    task_record = row_to_task(updated_row)
    if created_approvals and push_tokens:
        background_tasks.add_task(send_approval_push_notifications, push_tokens)
    await event_hub.broadcast({"type": "task.planned", "task_id": task_id, "plan_id": plan_record.id})
    await event_hub.broadcast({"type": "task.updated", "task": task_record.model_dump()})
    for approval in created_approvals:
        await event_hub.broadcast({"type": "approval.created", "approval": approval.model_dump()})
    return TaskPlanDetail(
        task=task_record,
        plan=plan_record,
        nodes=node_records,
        approvals_created=created_approvals,
    )


@app.get("/api/v1/tasks/{task_id}/plan", response_model=TaskPlanDetail)
def get_task_plan(task_id: str) -> TaskPlanDetail:
    with connect_db() as connection:
        task_row = connection.execute(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task_row is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        plan_row = connection.execute(
            "SELECT * FROM task_plans WHERE task_id = ?", (task_id,)
        ).fetchone()
        if plan_row is None:
            raise HTTPException(status_code=404, detail="No plan has been generated for this task.")
        node_rows = connection.execute(
            "SELECT * FROM task_nodes WHERE task_id = ? ORDER BY position ASC", (task_id,)
        ).fetchall()
    return TaskPlanDetail(
        task=row_to_task(task_row),
        plan=row_to_task_plan(plan_row),
        nodes=[row_to_task_node(row) for row in node_rows],
        approvals_created=[],
    )


@app.get("/api/v1/tasks/{task_id}/attachments", response_model=list[TaskAttachmentRecord])
def list_task_attachments(task_id: str) -> list[TaskAttachmentRecord]:
    with connect_db() as connection:
        task = connection.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        rows = connection.execute(
            "SELECT id, task_id, filename, media_type, size_bytes, sha256, created_at FROM task_attachments WHERE task_id = ? ORDER BY created_at ASC",
            (task_id,),
        ).fetchall()
    return [row_to_attachment(row) for row in rows]


@app.post("/api/v1/tasks/{task_id}/attachments", response_model=TaskAttachmentRecord, status_code=201)
async def upload_task_attachment(task_id: str, file: UploadFile = File(...)) -> TaskAttachmentRecord:
    with connect_db() as connection:
        task = connection.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM task_attachments WHERE task_id = ?", (task_id,)
        ).fetchone()["count"]
    if count >= MAX_ATTACHMENTS_PER_TASK:
        raise HTTPException(status_code=409, detail="A request can have at most five attachments.")

    filename = safe_attachment_filename(file.filename)
    extension = Path(filename).suffix.lower()
    media_type = (file.content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
    if extension not in ALLOWED_ATTACHMENT_TYPES or media_type not in ALLOWED_ATTACHMENT_TYPES[extension]:
        raise HTTPException(status_code=415, detail="Use a PDF, DOCX, TXT, Markdown, CSV, JSON, PNG, JPEG, HEIC, HEIF, or WebP file.")

    content = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if not content:
        raise HTTPException(status_code=422, detail="The selected file is empty.")
    if len(content) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Attachments must be 15 MB or smaller.")
    if not attachment_signature_is_valid(extension, content):
        raise HTTPException(status_code=415, detail="The file content does not match its extension.")

    attachment_id = "ATT-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    storage_key = f"attachments/{attachment_id}{extension}"
    data_root = DATA_DIR.resolve()
    attachment_directory = (DATA_DIR / "attachments")
    attachment_directory.mkdir(parents=True, exist_ok=True)
    resolved_directory = attachment_directory.resolve()
    try:
        resolved_directory.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Attachment storage must remain inside the configured data directory.") from exc
    stored_path = resolved_directory / f"{attachment_id}{extension}"
    stored_path.write_bytes(content)

    try:
        with connect_db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            task = connection.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)).fetchone()
            count = connection.execute(
                "SELECT COUNT(*) AS count FROM task_attachments WHERE task_id = ?", (task_id,)
            ).fetchone()["count"]
            if task is None:
                raise HTTPException(status_code=404, detail="Task not found.")
            if count >= MAX_ATTACHMENTS_PER_TASK:
                raise HTTPException(status_code=409, detail="A request can have at most five attachments.")
            connection.execute(
                "INSERT INTO task_attachments (id, task_id, filename, media_type, size_bytes, sha256, storage_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (attachment_id, task_id, filename, media_type, len(content), hashlib.sha256(content).hexdigest(), storage_key, created_at),
            )
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    record = TaskAttachmentRecord(
        id=attachment_id,
        task_id=task_id,
        filename=filename,
        media_type=media_type,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        created_at=created_at,
    )
    await event_hub.broadcast({"type": "task.attachments.updated", "task_id": task_id})
    return record


@app.get("/api/v1/tasks/{task_id}/attachments/{attachment_id}/download")
def download_task_attachment(task_id: str, attachment_id: str) -> FileResponse:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT storage_key, filename, media_type FROM task_attachments WHERE task_id = ? AND id = ?",
            (task_id, attachment_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task attachment not found.")
    data_root = DATA_DIR.resolve()
    stored_path = (DATA_DIR / row["storage_key"]).resolve()
    try:
        stored_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Attachment storage path is invalid.") from exc
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Task attachment is missing from local storage.")
    return FileResponse(stored_path, media_type=row["media_type"], filename=row["filename"])


@app.delete("/api/v1/tasks/{task_id}/attachments/{attachment_id}", status_code=204)
async def delete_task_attachment(task_id: str, attachment_id: str) -> Response:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT storage_key FROM task_attachments WHERE task_id = ? AND id = ?",
            (task_id, attachment_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Task attachment not found.")
        data_root = DATA_DIR.resolve()
        stored_path = (DATA_DIR / row["storage_key"]).resolve()
        try:
            stored_path.relative_to(data_root)
        except ValueError as exc:
            raise HTTPException(status_code=500, detail="Attachment storage path is invalid.") from exc
        stored_path.unlink(missing_ok=True)
        connection.execute(
            "DELETE FROM task_attachments WHERE task_id = ? AND id = ?", (task_id, attachment_id)
        )
    await event_hub.broadcast({"type": "task.attachments.updated", "task_id": task_id})
    return Response(status_code=204)


@app.post("/api/v1/tasks", response_model=TaskRecord, status_code=201)
async def create_task(payload: TaskCreate) -> TaskRecord:
    objective = payload.objective.strip()
    if not objective:
        raise HTTPException(status_code=422, detail="Objective must contain text.")

    with connect_db() as connection:
        if payload.project_id is not None:
            project = connection.execute(
                "SELECT id FROM projects WHERE id = ?", (payload.project_id,)
            ).fetchone()
            if project is None:
                raise HTTPException(status_code=404, detail="Project not found.")
        task = TaskRecord(
            id="TASK-" + uuid4().hex[:8].upper(),
            title=objective,
            detail="Saved locally. The execution engine is not connected in this phase.",
            status="queued",
            agent="Not assigned",
            created_at=datetime.now(UTC).isoformat(),
            project_id=payload.project_id,
            plan_status="unplanned",
        )
        connection.execute(
            """
            INSERT INTO tasks
                (id, title, detail, status, agent, created_at, project_id, plan_status, risk_level, interaction_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task.id,
                task.title,
                task.detail,
                task.status,
                task.agent,
                task.created_at,
                task.project_id,
                task.plan_status,
                task.risk_level,
                task.interaction_type,
            ),
        )
        record_audit_event(
            connection,
            event_type="task.created",
            actor="user",
            task_id=task.id,
            risk_level="R0",
            decision="queued",
            summary=f"Task saved locally: {task.id}",
        )
    await event_hub.broadcast({"type": "task.created", "task": task.model_dump()})
    return task


@app.post("/api/v1/tasks/{task_id}/cancel", response_model=TaskRecord)
async def cancel_task(task_id: str) -> TaskRecord:
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Task not found.")

        task = row_to_task(row)
        if task.status == "cancelled":
            return task
        if task.status != "queued":
            raise HTTPException(status_code=409, detail="Only queued tasks can be cancelled.")

        updated_detail = "Cancelled by user before execution."
        connection.execute(
            "UPDATE tasks SET status = ?, detail = ? WHERE id = ? AND status = ?",
            ("cancelled", updated_detail, task_id, "queued"),
        )
        connection.execute(
            "UPDATE task_nodes SET status = 'cancelled' WHERE task_id = ? AND status IN ('planned', 'awaiting_approval')",
            (task_id,),
        )
        record_audit_event(
            connection,
            event_type="task.cancelled",
            actor="user",
            task_id=task_id,
            decision="cancelled",
            summary=f"Task cancelled before execution: {task_id}",
        )
        updated_row = connection.execute(
            f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchone()

    assert updated_row is not None
    updated_task = row_to_task(updated_row)
    await event_hub.broadcast({"type": "task.updated", "task": updated_task.model_dump()})
    return updated_task


@app.websocket("/ws")
async def websocket_events(socket: WebSocket) -> None:
    host = socket.client.host if socket.client else None
    tailscale_identity_present = bool(socket.headers.get("Tailscale-User-Login"))
    if not remote_request_is_authorized(
        host, socket.headers.get("Authorization"), tailscale_identity_present
    ):
        await socket.close(code=4401, reason="Authentication required.")
        return
    await event_hub.connect(socket)
    try:
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await event_hub.disconnect(socket)


# ---------------------------------------------------------------------------
# Phase 3: Tool Broker
# ---------------------------------------------------------------------------


@app.get("/api/v1/tools", response_model=list[ToolDefinition])
def list_registered_tools() -> list[ToolDefinition]:
    return get_tool_broker().list_tools()


@app.post("/api/v1/tools/execute", response_model=ToolExecuteResult)
async def execute_tool(payload: ToolExecuteRequest) -> ToolExecuteResult:
    result = get_tool_broker().execute(
        payload,
        connect_db=connect_db,
        emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
        audit_recorder=record_audit_event,
    )
    await event_hub.broadcast({"type": "tool.executed", "call": result.call.model_dump()})
    if (
        result.call.status == "succeeded"
        and isinstance(result.output, dict)
        and isinstance(result.output.get("asset_filename"), str)
        and isinstance(result.output.get("asset_path"), str)
    ):
        asset_name = result.output["asset_filename"]
        asset_key = result.output["asset_path"]
        media_type = (
            "video/mp4"
            if asset_name.endswith(".mp4")
            else "audio/wav"
            if asset_name.endswith(".wav")
            else "image/jpeg"
            if asset_name.endswith(".jpg")
            else "image/svg+xml"
            if asset_name.endswith(".svg")
            else "application/octet-stream"
        )
        with connect_db() as connection:
            connection.execute(
                """
                INSERT INTO generated_assets
                    (id, project_id, kind, filename, media_type, size_bytes, description, storage_key, created_at)
                VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "AST-" + uuid4().hex[:10].upper(),
                    result.call.tool_name,
                    asset_name,
                    media_type,
                    int(result.output.get("size_bytes") or 0),
                    f"Generated by Tool Broker ({result.call.tool_name})",
                    asset_key,
                    datetime.now(UTC).isoformat(),
                ),
            )
    return result


@app.get("/api/v1/tool-calls", response_model=list[ToolCallRecord])
def list_tool_calls(limit: int = 50) -> list[ToolCallRecord]:
    bounded = max(1, min(limit, 200))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT * FROM tool_calls ORDER BY created_at DESC LIMIT ?", (bounded,)
        ).fetchall()
    return [ToolCallRecord(**dict(row)) for row in rows]


# ---------------------------------------------------------------------------
# Phase 4: Extension Manager
# ---------------------------------------------------------------------------


class ExtensionProposeRequest(BaseModel):
    extension_id: str = Field(min_length=1, max_length=80)


@app.get("/api/v1/extensions/catalog")
def get_extension_catalog() -> list[dict[str, Any]]:
    return list_verified_extensions()


@app.get("/api/v1/extensions/proposals", response_model=list[ExtensionProposalRecord])
def list_extension_proposals() -> list[ExtensionProposalRecord]:
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT * FROM extension_proposals ORDER BY created_at DESC LIMIT 100"
        ).fetchall()
    return [ExtensionProposalRecord(**dict(row)) for row in rows]


@app.post("/api/v1/extensions/propose", response_model=ExtensionProposalRecord, status_code=201)
async def propose_extension(payload: ExtensionProposeRequest) -> ExtensionProposalRecord:
    try:
        record, approval_dict = create_extension_proposal(
            extension_id=payload.extension_id,
            connect_db=connect_db,
            audit_recorder=record_audit_event,
            approval_columns=APPROVAL_COLUMNS,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if approval_dict:
        await event_hub.broadcast({"type": "approval.created", "approval": approval_dict})
    return record


@app.post("/api/v1/extensions/proposals/{proposal_id}/verify", response_model=ExtensionProposalRecord)
def verify_extension_proposal(proposal_id: str) -> ExtensionProposalRecord:
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        row = connection.execute(
            "SELECT * FROM extension_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Extension proposal not found.")
        approval_status = None
        if row["approval_id"]:
            ap_row = connection.execute(
                "SELECT status FROM approval_requests WHERE id = ?", (row["approval_id"],)
            ).fetchone()
            approval_status = ap_row["status"] if ap_row else None
        if approval_status != "approved":
            raise HTTPException(status_code=409, detail="Approve this extension proposal in the Approval Inbox first.")
        entry = VERIFIED_EXTENSIONS.get(row["extension_id"])
        import shutil as _shutil

        detected_version = None
        if entry and entry.binary and _shutil.which(entry.binary):
            import subprocess as _sp

            try:
                out = _sp.run([entry.binary, "--version"], capture_output=True, text=True, timeout=3, check=False, shell=False)
                detected_version = ((out.stdout or out.stderr).splitlines() or [""])[0][:80]
            except Exception:
                detected_version = "installed"
            new_status = "installed_verified"
        else:
            new_status = "approved"
        connection.execute(
            "UPDATE extension_proposals SET status = ?, detected_version = ?, updated_at = ? WHERE id = ?",
            (new_status, detected_version, now, proposal_id),
        )
        updated = connection.execute(
            "SELECT * FROM extension_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
        record_audit_event(
            connection,
            event_type="extension.verified",
            actor="extension_manager",
            approval_id=row["approval_id"],
            risk_level="R2",
            decision=new_status,
            summary=f"Extension {row['name']} verification state: {new_status}",
        )
    assert updated is not None
    return ExtensionProposalRecord(**dict(updated))


@app.post("/api/v1/extensions/proposals/{proposal_id}/remove", response_model=ExtensionProposalRecord)
def remove_extension_proposal(proposal_id: str) -> ExtensionProposalRecord:
    now = datetime.now(UTC).isoformat()
    with connect_db() as connection:
        row = connection.execute(
            "SELECT * FROM extension_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Extension proposal not found.")
        connection.execute(
            "UPDATE extension_proposals SET status = 'removed', updated_at = ? WHERE id = ?",
            (now, proposal_id),
        )
        updated = connection.execute(
            "SELECT * FROM extension_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
    assert updated is not None
    return ExtensionProposalRecord(**dict(updated))


# ---------------------------------------------------------------------------
# Phase 5: Integration Registry & MCP Client
# ---------------------------------------------------------------------------


@app.get("/api/v1/integrations/registry", response_model=list[ConnectorInfo])
def get_integration_registry() -> list[ConnectorInfo]:
    get_tool_broker()
    return _connector_infos


def _row_to_mcp(row: sqlite3.Row) -> McpServerRecord:
    return McpServerRecord(
        id=row["id"],
        name=row["name"],
        command=row["command"],
        args=json.loads(row["args_json"] or "[]"),
        default_risk_level=row["default_risk_level"],
        enabled=bool(row["enabled"]),
        status=row["status"],
        tools_count=int(row["tools_count"] or 0),
        last_error=row["last_error"],
        last_synced_at=row["last_synced_at"],
        created_at=row["created_at"],
    )


@app.get("/api/v1/mcp/servers", response_model=list[McpServerRecord])
def list_mcp_servers() -> list[McpServerRecord]:
    with connect_db() as connection:
        rows = connection.execute("SELECT * FROM mcp_servers ORDER BY created_at DESC").fetchall()
    return [_row_to_mcp(row) for row in rows]


@app.post("/api/v1/mcp/servers", response_model=McpServerRecord, status_code=201)
def register_mcp_server(payload: McpServerCreate) -> McpServerRecord:
    try:
        record = create_mcp_server_record(payload, connect_db=connect_db)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with connect_db() as connection:
        record_audit_event(
            connection,
            event_type="mcp.registered",
            actor="user",
            risk_level=record.default_risk_level,
            decision="registered",
            summary=f"Registered MCP server {record.name} ({record.id}).",
        )
    return record


@app.post("/api/v1/mcp/servers/{server_id}/sync", response_model=McpServerRecord)
def sync_mcp_server(server_id: str) -> McpServerRecord:
    with connect_db() as connection:
        row = connection.execute("SELECT * FROM mcp_servers WHERE id = ?", (server_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="MCP server not found.")
    server = _row_to_mcp(row)
    now = datetime.now(UTC).isoformat()
    try:
        tools = discover_mcp_tools(server.command, server.args)
        count = register_mcp_server_tools(get_tool_broker(), server, tools)
        status, error = "connected", None
    except Exception as exc:
        count, status, error = 0, "error", str(exc)[:300]
    with connect_db() as connection:
        connection.execute(
            "UPDATE mcp_servers SET status = ?, tools_count = ?, last_error = ?, last_synced_at = ? WHERE id = ?",
            (status, count, error, now, server_id),
        )
        updated = connection.execute("SELECT * FROM mcp_servers WHERE id = ?", (server_id,)).fetchone()
    assert updated is not None
    return _row_to_mcp(updated)


@app.delete("/api/v1/mcp/servers/{server_id}", status_code=204)
def delete_mcp_server(server_id: str) -> Response:
    with connect_db() as connection:
        cursor = connection.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="MCP server not found.")
    get_tool_broker().unregister_by_connector(f"mcp:{server_id}")
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Phase 6: Specialist Agents, DAG Executor & Coding-Agent Orchestrator
# ---------------------------------------------------------------------------


class CodingWorkspaceCreate(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)
    adapter: str = Field(default="development_agent", max_length=60)
    task_id: str | None = Field(default=None, max_length=80)


@app.get("/api/v1/agents/manifests", response_model=list[AgentManifest])
def get_agent_manifests() -> list[AgentManifest]:
    custom = [
        AgentManifest(
            id=a.id,
            name=a.name,
            role=a.role,
            description=a.description,
            accepted_tasks=a.accepted_tasks,
            allowed_tools=a.allowed_tools,
            model_profile=a.model_profile,
            max_risk_autonomous=a.max_risk_autonomous,
            timeout_seconds=120,
            max_iterations=5,
            health="ready",
        )
        for a in get_custom_agents(connect_db)
    ]
    return [*SPECIALIST_AGENTS, *custom]


@app.get("/api/v1/agents/coding-adapters")
def get_coding_adapters() -> list[dict[str, Any]]:
    return list_coding_adapters()


@app.get("/api/v1/coding-workspaces", response_model=list[CodingWorkspaceRecord])
def list_coding_workspaces() -> list[CodingWorkspaceRecord]:
    with connect_db() as connection:
        rows = connection.execute("SELECT * FROM coding_workspaces ORDER BY created_at DESC LIMIT 50").fetchall()
    return [CodingWorkspaceRecord(**dict(row)) for row in rows]


@app.post("/api/v1/coding-workspaces", response_model=CodingWorkspaceRecord, status_code=201)
def create_coding_workspace(payload: CodingWorkspaceCreate) -> CodingWorkspaceRecord:
    _ensure_not_emergency_stopped()
    try:
        return create_isolated_worktree(
            project_root=PROJECT_ROOT,
            data_dir=DATA_DIR,
            prompt=payload.prompt,
            adapter=payload.adapter,
            task_id=payload.task_id,
            connect_db=connect_db,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/coding-workspaces/{workspace_id}/diff")
def inspect_coding_workspace_diff(workspace_id: str) -> dict[str, Any]:
    with connect_db() as connection:
        row = connection.execute("SELECT worktree_path FROM coding_workspaces WHERE id = ?", (workspace_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Coding workspace not found.")
    try:
        return get_worktree_diff(row["worktree_path"], data_dir=DATA_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/v1/coding-workspaces/{workspace_id}", status_code=204)
def delete_coding_workspace(workspace_id: str) -> Response:
    try:
        remove_worktree(workspace_id, project_root=PROJECT_ROOT, data_dir=DATA_DIR, connect_db=connect_db)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Coding workspace not found.") from exc
    return Response(status_code=204)


@app.post("/api/v1/tasks/{task_id}/execute")
async def execute_planned_task(task_id: str) -> dict[str, Any]:
    try:
        result = await execute_task_dag(
            task_id=task_id,
            broker=get_tool_broker(),
            connect_db=connect_db,
            emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
            model_invoke=_invoke_model_gateway,
            audit_recorder=record_audit_event,
            broadcast=event_hub.broadcast,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    # Automatically self-reflect after every task execution without failing the task result.
    try:
        reflection = run_self_reflection(
            trigger=f"post_task:{task_id}",
            task_id=task_id,
            connect_db=connect_db,
            broker=get_tool_broker(),
            audit_recorder=record_audit_event,
            model_invoke=_invoke_model_gateway if (result.get("failed") or result.get("has_blocked")) else None,
        )
        result["reflection"] = reflection["reflection"]
        result["upgrade_proposals_created"] = len(reflection["proposals_created"])
        if reflection["proposals_created"]:
            await event_hub.broadcast({"type": "approval.created", "source": "self_reflection"})
    except Exception:
        pass
    return result


@app.get("/api/v1/agent-runs", response_model=list[AgentRunRecord])
def list_agent_runs(task_id: str | None = None, limit: int = 50) -> list[AgentRunRecord]:
    bounded = max(1, min(limit, 200))
    with connect_db() as connection:
        if task_id:
            rows = connection.execute(
                "SELECT * FROM agent_runs WHERE task_id = ? ORDER BY created_at DESC LIMIT ?",
                (task_id, bounded),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM agent_runs ORDER BY created_at DESC LIMIT ?", (bounded,)
            ).fetchall()
    return [AgentRunRecord(**{**dict(row), "verification_passed": bool(row["verification_passed"])}) for row in rows]


# ---------------------------------------------------------------------------
# Phase 7: Research Intelligence, FTS5 Search, Creative Briefs & Assets
# ---------------------------------------------------------------------------


@app.get("/api/v1/search")
def search_knowledge(q: str = "", limit: int = 20) -> dict[str, Any]:
    query = q.strip()
    if not query:
        return {"query": "", "results": []}
    with connect_db() as connection:
        results = search_knowledge_fts(connection, query, limit=limit)
    return {"query": query, "results": results}


@app.get("/api/v1/research", response_model=list[ResearchFindingRecord])
def list_research_reports(limit: int = 30) -> list[ResearchFindingRecord]:
    bounded = max(1, min(limit, 100))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT * FROM research_findings ORDER BY created_at DESC LIMIT ?", (bounded,)
        ).fetchall()
        items: list[ResearchFindingRecord] = []
        for row in rows:
            src_rows = connection.execute(
                "SELECT * FROM research_sources WHERE finding_id = ?", (row["id"],)
            ).fetchall()
            items.append(
                ResearchFindingRecord(
                    id=row["id"],
                    project_id=row["project_id"],
                    query=row["query"],
                    title=row["title"],
                    summary_markdown=row["summary_markdown"],
                    verified_citations=json.loads(row["verified_citations_json"] or "[]"),
                    unverified_citations=json.loads(row["unverified_citations_json"] or "[]"),
                    provider=row["provider"],
                    model=row["model"],
                    sources=[ResearchSourceRecord(**dict(s)) for s in src_rows],
                    created_at=row["created_at"],
                )
            )
    return items


@app.post("/api/v1/research", response_model=ResearchFindingRecord, status_code=201)
def create_research_report(payload: ResearchRequest) -> ResearchFindingRecord:
    try:
        return run_research_report(
            payload,
            connect_db=connect_db,
            model_invoke=_invoke_model_gateway,
            audit_recorder=record_audit_event,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/creative/briefs", response_model=list[CreativeBriefRecord])
def list_creative_briefs(limit: int = 30) -> list[CreativeBriefRecord]:
    bounded = max(1, min(limit, 100))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT cb.*, ga.filename AS asset_filename FROM creative_briefs cb "
            "LEFT JOIN generated_assets ga ON ga.id = cb.asset_id "
            "ORDER BY cb.created_at DESC LIMIT ?",
            (bounded,),
        ).fetchall()
    return [
        CreativeBriefRecord(
            id=row["id"],
            project_id=row["project_id"],
            title=row["title"],
            brief=json.loads(row["brief_json"] or "{}"),
            asset_id=row["asset_id"],
            asset_filename=row["asset_filename"],
            provider=row["provider"],
            model=row["model"],
            created_at=row["created_at"],
        )
        for row in rows
    ]


@app.post("/api/v1/creative/briefs", response_model=CreativeBriefRecord, status_code=201)
def create_creative_brief_route(payload: CreativeBriefRequest) -> CreativeBriefRecord:
    try:
        return generate_creative_brief(
            payload,
            data_dir=DATA_DIR,
            connect_db=connect_db,
            model_invoke=_invoke_model_gateway,
            audit_recorder=record_audit_event,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/assets", response_model=list[GeneratedAssetRecord])
def list_generated_assets(limit: int = 50) -> list[GeneratedAssetRecord]:
    bounded = max(1, min(limit, 100))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT id, project_id, kind, filename, media_type, size_bytes, description, created_at "
            "FROM generated_assets ORDER BY created_at DESC LIMIT ?",
            (bounded,),
        ).fetchall()
    return [GeneratedAssetRecord(**dict(row)) for row in rows]


@app.get("/api/v1/assets/{asset_id}/download")
def download_generated_asset(asset_id: str) -> FileResponse:
    with connect_db() as connection:
        row = connection.execute(
            "SELECT storage_key, filename, media_type FROM generated_assets WHERE id = ?",
            (asset_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Asset not found.")
    data_root = DATA_DIR.resolve()
    stored_path = (DATA_DIR / row["storage_key"]).resolve()
    try:
        stored_path.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Asset path is invalid.") from exc
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Asset file is missing from local storage.")
    return FileResponse(
        stored_path,
        media_type=row["media_type"],
        filename=row["filename"],
        headers={"X-Content-Type-Options": "nosniff"},
    )


# ---------------------------------------------------------------------------
# Phase 8: JARVIS Voice Synthesis & Executive Briefing
# ---------------------------------------------------------------------------


@app.get("/api/v1/voice/voices", response_model=VoiceCatalog)
def get_voice_catalog() -> VoiceCatalog:
    return list_installed_voices()


@app.post("/api/v1/voice/speak")
def speak_jarvis(payload: SpeakRequest) -> Response:
    try:
        wav_bytes, used_voice = synthesize_jarvis_wav(
            payload.text,
            voice=payload.voice,
            rate_wpm=payload.rate_wpm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={"X-Mars-Voice": used_voice, "Cache-Control": "no-store"},
    )


@app.post("/api/v1/briefing")
def generate_morning_briefing(use_model: bool = True) -> dict[str, Any]:
    return build_morning_briefing(
        connect_db=connect_db,
        model_invoke=_invoke_model_gateway if (use_model and model_gateway.configured) else None,
    )


# ---------------------------------------------------------------------------
# Phase 10: Observability Metrics
# ---------------------------------------------------------------------------


@app.get("/api/v1/metrics")
def get_metrics() -> dict[str, Any]:
    with connect_db() as connection:
        return compute_observability_metrics(connection)


# ---------------------------------------------------------------------------
# Skydive (live screen vision, HUD guidance, and policy-gated control)
# ---------------------------------------------------------------------------


def _invoke_vision_gateway(
    *,
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/png",
    requested_max_output_tokens: int = 1024,
    response_schema: dict[str, Any] | None = None,
) -> GenerateResponse:
    _ensure_not_emergency_stopped()
    request_id = "VIS-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    max_output_tokens = model_gateway.output_token_limit(requested_max_output_tokens)
    reserved_tokens = 1200 + max_output_tokens
    with model_generation_lock:
        usage_today = get_today_model_usage()
        if int(usage_today["total_tokens"]) + reserved_tokens > model_gateway.daily_token_limit:
            raise HTTPException(status_code=429, detail="The daily model token allowance is exhausted.")
        try:
            result = model_gateway.generate_vision(
                prompt,
                image_bytes,
                mime_type,
                max_output_tokens,
                response_schema,
            )
        except ModelNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ModelProviderError as exc:
            raise HTTPException(status_code=503 if exc.retryable else 502, detail=str(exc)) from exc
        usage_estimated = result.usage.total_tokens == 0
        usage = result.usage
        if usage_estimated:
            usage = TokenUsage(input_tokens=1200, output_tokens=max_output_tokens, total_tokens=1200 + max_output_tokens)
        with connect_db() as connection:
            connection.execute(
                """
                INSERT INTO model_usage
                    (request_id, provider, model, input_tokens, output_tokens, total_tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (request_id, result.provider, result.model, usage.input_tokens, usage.output_tokens, usage.total_tokens, created_at),
            )
    return GenerateResponse(
        request_id=request_id,
        provider=result.provider,
        model=result.model,
        text=result.text,
        structured_data=None,
        usage=usage,
        usage_estimated=usage_estimated,
        created_at=created_at,
    )


@app.get("/api/v1/skydive/status", response_model=SkydiveStatus)
def skydive_status() -> SkydiveStatus:
    return get_skydive_status(PROJECT_ROOT)


@app.post("/api/v1/skydive/request-permissions", response_model=SkydiveStatus)
def skydive_request_permissions() -> SkydiveStatus:
    return request_skydive_permissions(PROJECT_ROOT)


@app.get("/api/v1/skydive/captures/{capture_id}")
def get_skydive_capture(capture_id: str) -> FileResponse:
    if not re.fullmatch(r"SKY-[A-F0-9]{10}", capture_id):
        raise HTTPException(status_code=400, detail="Invalid capture ID.")
    captures_dir = (DATA_DIR / "skydive-captures").resolve()
    target = (captures_dir / f"{capture_id}.png").resolve()
    try:
        target.relative_to(captures_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid capture path.") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Capture not found.")
    return FileResponse(target, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})


@app.post("/api/v1/skydive/guide", response_model=SkydiveGuideResponse)
def skydive_guide(payload: SkydiveGuideRequest) -> SkydiveGuideResponse:
    _ensure_not_emergency_stopped()
    try:
        return run_skydive_guide(
            question=payload.question,
            project_root=PROJECT_ROOT,
            data_dir=DATA_DIR,
            vision_invoke=_invoke_vision_gateway,
            connect_db=connect_db,
            audit_recorder=record_audit_event,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/skydive/propose-action", response_model=SkydiveActionProposal)
def skydive_propose_action(payload: SkydiveGuideRequest) -> SkydiveActionProposal:
    _ensure_not_emergency_stopped()
    try:
        return propose_skydive_action(
            objective=payload.question,
            project_root=PROJECT_ROOT,
            data_dir=DATA_DIR,
            vision_invoke=_invoke_vision_gateway,
            connect_db=connect_db,
            audit_recorder=record_audit_event,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/skydive/execute-action")
def skydive_execute_action(payload: SkydiveExecuteRequest) -> dict[str, Any]:
    try:
        return execute_skydive_action(
            payload=payload,
            project_root=PROJECT_ROOT,
            connect_db=connect_db,
            emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
            audit_recorder=record_audit_event,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Smart Voice Auto-Router ("Mars, ..." -> silence detect -> auto-execute!)
# ---------------------------------------------------------------------------


@app.post("/api/v1/smart-command", response_model=SmartCommandResponse)
async def execute_smart_command(
    payload: SmartCommandRequest, background_tasks: BackgroundTasks
) -> SmartCommandResponse:
    transcript = payload.transcript.strip()
    if not transcript:
        raise HTTPException(status_code=422, detail="Prompt must contain text.")
    _ensure_not_emergency_stopped()
    broker = get_tool_broker()
    safe_tools = [t.name for t in broker.list_tools() if t.risk_level in {"R0", "R1", "R2"} and t.enabled]
    routed = route_smart_command(
        transcript=transcript,
        persona=payload.persona,
        available_tools=safe_tools,
        model_invoke=_invoke_model_gateway,
    )
    data = routed["data"]
    mode = str(data.get("mode") or "conversation")
    objective = str(data.get("objective") or transcript).strip()[:1000]
    direct_reply = str(data.get("direct_reply") or "At your service.").strip()
    hint = str(data.get("risk_hint") or "R0")
    if hint not in {"R0", "R1", "R2", "R3", "R4"}:
        hint = "R0"
    risk_level: RiskLevel = classify_step_risk(
        title=objective,
        description=transcript,
        action_target=str(data.get("tool_name") or mode),
        model_risk_hint=hint,  # type: ignore[arg-type]
    )

    with connect_db() as connection:
        record_audit_event(
            connection,
            event_type="voice.smart_command",
            actor=payload.source,
            risk_level=risk_level,
            decision=mode,
            summary=f"Smart voice routed '{objective[:80]}' -> {mode} ({risk_level}).",
        )

    if risk_level == "R4":
        return SmartCommandResponse(
            mode="blocked",
            objective=objective,
            spoken_reply="I cannot carry that out. High-impact system operations are blocked by safety policy.",
            detail="Blocked by R4 policy.",
            risk_level="R4",
        )

    if mode == "briefing":
        brief = build_morning_briefing(connect_db=connect_db, model_invoke=_invoke_model_gateway)
        return SmartCommandResponse(
            mode="briefing",
            objective=objective,
            spoken_reply=brief["spoken_text"],
            detail="Generated morning briefing.",
            risk_level="R0",
            payload=brief,
        )

    if mode == "skydive_guide":
        try:
            guide = run_skydive_guide(
                question=objective,
                project_root=PROJECT_ROOT,
                data_dir=DATA_DIR,
                vision_invoke=_invoke_vision_gateway,
                connect_db=connect_db,
                audit_recorder=record_audit_event,
            )
            return SmartCommandResponse(
                mode="skydive_guide",
                objective=objective,
                spoken_reply=guide.spoken_reply,
                detail=guide.summary,
                risk_level="R0",
                payload=guide.model_dump(),
            )
        except PermissionError as exc:
            return SmartCommandResponse(
                mode="conversation",
                objective=objective,
                spoken_reply="Screen Recording permission is required before I can inspect your display. Open Skydive to grant access.",
                detail=str(exc),
                risk_level="R0",
            )

    if mode == "tool_action":
        from mars_api.tool_broker import compute_tool_action_hash

        tool_name = str(data.get("tool_name") or "").strip()
        try:
            tool_args = json.loads(data.get("tool_args_json") or "{}")
            if not isinstance(tool_args, dict):
                tool_args = {}
        except json.JSONDecodeError:
            tool_args = {}
        registered = broker.get_tool(tool_name)
        if registered is None or not registered.definition.enabled:
            return SmartCommandResponse(
                mode="conversation",
                objective=objective,
                spoken_reply=direct_reply or f"I do not have an enabled local tool named {tool_name or 'that'} right now.",
                detail=f"Tool '{tool_name}' unavailable.",
                risk_level="R0",
            )
        if registered is not None:
            effective_risk = registered.definition.risk_level
            if effective_risk == "R4":
                return SmartCommandResponse(
                    mode="blocked",
                    objective=objective,
                    spoken_reply="That tool action is blocked by safety policy.",
                    detail=f"Blocked R4 tool {tool_name}.",
                    risk_level="R4",
                )
            if effective_risk == "R3" or risk_level == "R3":
                approval_id = "APR-" + uuid4().hex[:12].upper()
                now = datetime.now(UTC).isoformat()
                action_hash = compute_tool_action_hash(
                    tool_name=tool_name,
                    arguments=tool_args,
                )
                with connect_db() as connection:
                    connection.execute(
                        """
                        INSERT INTO approval_requests
                            (id, title, detail, source, task_id, status, created_at, updated_at,
                             risk_level, action_hash, bound_target, expires_at, consumed_at)
                        VALUES (?, ?, ?, 'Smart Voice', NULL, 'pending', ?, ?, 'R3', ?, ?, ?, NULL)
                        """,
                        (
                            approval_id,
                            objective[:160],
                            f"Voice request requires explicit approval before running {tool_name}.\nArgs: {json.dumps(tool_args)[:400]}",
                            now,
                            now,
                            action_hash,
                            tool_name,
                            (datetime.now(UTC) + timedelta(hours=24)).isoformat(),
                        ),
                    )
                await event_hub.broadcast({"type": "approval.created", "approval_id": approval_id})
                return SmartCommandResponse(
                    mode="approval_needed",
                    objective=objective,
                    spoken_reply="That action requires your approval first. I have queued it in the approval inbox.",
                    detail=f"Approval {approval_id} created for {tool_name}.",
                    risk_level="R3",
                    payload={"approval_id": approval_id, "tool_name": tool_name, "arguments": tool_args},
                )

            result = broker.execute(
                ToolExecuteRequest(tool_name=tool_name, arguments=tool_args, actor=payload.source),
                connect_db=connect_db,
                emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
                audit_recorder=record_audit_event,
            )
            await event_hub.broadcast({"type": "tool.executed", "call": result.call.model_dump()})
            if result.call.status == "succeeded":
                summary_gen = _invoke_model_gateway(
                    prompt=(
                        "Summarize this local tool output in 1–2 calm, crisp British JARVIS sentences for spoken playback (no markdown).\n"
                        f"User request: {objective}\nTool ({tool_name}) output:\n{json.dumps(result.output, default=str)[:2000]}"
                    ),
                    requested_max_output_tokens=160,
                    purpose="general",
                )
                return SmartCommandResponse(
                    mode="tool_action",
                    objective=objective,
                    spoken_reply=summary_gen.text.strip(),
                    detail=f"Executed {tool_name} ({result.call.duration_ms} ms).",
                    risk_level=result.call.risk_level,
                    payload={"call": result.call.model_dump(), "output": result.output},
                )
            return SmartCommandResponse(
                mode="tool_action",
                objective=objective,
                spoken_reply=f"I attempted {tool_name}, though it encountered an error.",
                detail=result.call.error or "Tool failed.",
                risk_level=result.call.risk_level,
                payload={"call": result.call.model_dump()},
            )

    if mode == "research":
        finding = run_research_report(
            ResearchRequest(query=objective),
            connect_db=connect_db,
            model_invoke=_invoke_model_gateway,
            audit_recorder=record_audit_event,
        )
        first_line = finding.summary_markdown.replace("#", "").strip().splitlines()[0][:240]
        return SmartCommandResponse(
            mode="research",
            objective=objective,
            spoken_reply=f"Research complete with {len(finding.sources)} sources and {len(finding.verified_citations)} verified citations. {first_line}",
            detail=f"Saved research report {finding.id}.",
            risk_level="R0",
            payload={"finding_id": finding.id, "title": finding.title},
        )

    if mode == "creative":
        brief = generate_creative_brief(
            CreativeBriefRequest(prompt=objective, generate_svg_concept=True),
            data_dir=DATA_DIR,
            connect_db=connect_db,
            model_invoke=_invoke_model_gateway,
            audit_recorder=record_audit_event,
        )
        return SmartCommandResponse(
            mode="creative",
            objective=objective,
            spoken_reply=f"Creative brief ready: {brief.title}. {brief.brief.get('concept_summary', '')[:200]}",
            detail=f"Saved brief {brief.id}.",
            risk_level="R1",
            payload={"brief_id": brief.id, "title": brief.title, "asset_id": brief.asset_id},
        )

    if mode == "plan_and_run":
        planned = await create_and_plan_task(
            TaskPlanRequest(objective=objective),
            background_tasks,
        )
        run_res = await execute_task_dag(
            task_id=planned.task.id,
            broker=broker,
            connect_db=connect_db,
            emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
            model_invoke=_invoke_model_gateway,
            audit_recorder=record_audit_event,
            broadcast=event_hub.broadcast,
        )
        return SmartCommandResponse(
            mode="plan_and_run",
            objective=objective,
            spoken_reply=f"Understood. I planned {len(planned.nodes)} steps for {planned.task.id}. {run_res['detail']}",
            detail=run_res["detail"],
            task_id=planned.task.id,
            risk_level=planned.plan.overall_risk_level,
            payload=run_res,
        )

    return SmartCommandResponse(
        mode="conversation",
        objective=objective,
        spoken_reply=direct_reply,
        detail=f"Answered via {routed['provider']} ({routed['model']}).",
        risk_level="R0",
    )


# ---------------------------------------------------------------------------
# Free Resources Directory, External Tool Supervisor, DaVinci Studio & Reference Analyzer
# ---------------------------------------------------------------------------


def _invoke_multimodal_gateway(
    *,
    prompt: str,
    media_parts: list[tuple[bytes, str]],
    requested_max_output_tokens: int | None = 1400,
    response_schema: dict[str, Any] | None = None,
) -> GenerateResponse:
    _ensure_not_emergency_stopped()
    request_id = "MM-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    max_output_tokens = model_gateway.output_token_limit(requested_max_output_tokens)
    reserved_tokens = 1200 * max(1, len(media_parts)) + max_output_tokens
    with model_generation_lock:
        usage_today = get_today_model_usage()
        if int(usage_today["total_tokens"]) + reserved_tokens > model_gateway.daily_token_limit:
            raise HTTPException(status_code=429, detail="The daily model token allowance is exhausted.")
        try:
            result = model_gateway.generate_multimodal(
                prompt=prompt,
                media_parts=media_parts,
                requested_max_output_tokens=max_output_tokens,
                response_schema=response_schema,
            )
        except ModelNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ModelProviderError as exc:
            raise HTTPException(status_code=503 if exc.retryable else 502, detail=str(exc)) from exc
        usage_estimated = result.usage.total_tokens == 0
        usage = result.usage
        if usage_estimated:
            in_est = 1200 * max(1, len(media_parts))
            usage = TokenUsage(input_tokens=in_est, output_tokens=max_output_tokens, total_tokens=in_est + max_output_tokens)
        with connect_db() as connection:
            connection.execute(
                """
                INSERT INTO model_usage
                    (request_id, provider, model, input_tokens, output_tokens, total_tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (request_id, result.provider, result.model, usage.input_tokens, usage.output_tokens, usage.total_tokens, created_at),
            )
    return GenerateResponse(
        request_id=request_id,
        provider=result.provider,
        model=result.model,
        text=result.text,
        structured_data=None,
        usage=usage,
        usage_estimated=usage_estimated,
        created_at=created_at,
    )


@app.get("/api/v1/resources/free", response_model=list[FreeResourceEntry])
def get_free_resources() -> list[FreeResourceEntry]:
    return list_free_resources()


@app.get("/api/v1/external-tools", response_model=list[ExternalToolInfo])
def get_external_tools() -> list[ExternalToolInfo]:
    return discover_external_tools()


@app.get("/api/v1/external-tools/sessions", response_model=list[ExternalToolSessionRecord])
def get_external_tool_sessions(limit: int = 40) -> list[ExternalToolSessionRecord]:
    return list_external_sessions(connect_db, limit=limit)


@app.post("/api/v1/external-tools/dispatch", response_model=ExternalToolSessionRecord, status_code=201)
async def dispatch_to_external_tool(payload: ExternalToolDispatchRequest) -> ExternalToolSessionRecord:
    try:
        record = dispatch_external_tool(
            payload=payload,
            project_root=PROJECT_ROOT,
            connect_db=connect_db,
            emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
            audit_recorder=record_audit_event,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await event_hub.broadcast({"type": "external_tool.updated", "session": record.model_dump()})
    return record


@app.post("/api/v1/external-tools/sessions/{session_id}/cancel", response_model=ExternalToolSessionRecord)
async def cancel_external_tool_session(session_id: str) -> ExternalToolSessionRecord:
    try:
        record = cancel_external_session(session_id=session_id, connect_db=connect_db)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await event_hub.broadcast({"type": "external_tool.updated", "session": record.model_dump()})
    return record


class CompleteSessionRequest(BaseModel):
    note: str = Field(default="Completed.", max_length=500)


@app.post("/api/v1/external-tools/sessions/{session_id}/complete", response_model=ExternalToolSessionRecord)
async def complete_external_tool_session(
    session_id: str, payload: CompleteSessionRequest
) -> ExternalToolSessionRecord:
    try:
        record = complete_external_session(session_id=session_id, note=payload.note, connect_db=connect_db)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await event_hub.broadcast({"type": "external_tool.updated", "session": record.model_dump()})
    return record


@app.get("/api/v1/studio/resolve-status", response_model=ResolveStatus)
def studio_resolve_status() -> ResolveStatus:
    return probe_davinci_resolve()


@app.post("/api/v1/studio/open-resolve")
def studio_open_resolve() -> dict[str, Any]:
    _ensure_not_emergency_stopped()
    import platform as _platform
    import subprocess as _subprocess

    status = probe_davinci_resolve()
    if not status.installed or _platform.system() != "Darwin":
        raise HTTPException(status_code=404, detail="DaVinci Resolve is not installed on this Mac.")
    proc = _subprocess.run(["open", "-a", "DaVinci Resolve"], check=False, shell=False)
    return {"ok": proc.returncode == 0, "status": status.model_dump()}


@app.post("/api/v1/studio/cinematic-edit", response_model=CinematicEditResult, status_code=201)
def studio_cinematic_edit(payload: CinematicEditRequest) -> CinematicEditResult:
    _ensure_not_emergency_stopped()
    try:
        return render_cinematic_edit(
            payload=payload,
            data_dir=DATA_DIR,
            connect_db=connect_db,
            audit_recorder=record_audit_event,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/references", response_model=list[ReferenceMediaRecord])
def get_references(limit: int = 50) -> list[ReferenceMediaRecord]:
    return list_reference_media(connect_db, limit=limit)


@app.post("/api/v1/references/upload", response_model=ReferenceMediaRecord, status_code=201)
async def upload_reference_media(file: UploadFile = File(...)) -> ReferenceMediaRecord:
    content = await file.read(MAX_REFERENCE_BYTES + 1)
    try:
        return save_reference_media(
            filename=file.filename or "reference",
            content=content,
            data_dir=DATA_DIR,
            connect_db=connect_db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/references/{ref_id}/download")
def download_reference_media(ref_id: str) -> FileResponse:
    if not re.fullmatch(r"REF-[A-F0-9]{10}", ref_id):
        raise HTTPException(status_code=400, detail="Invalid reference ID.")
    with connect_db() as conn:
        row = conn.execute("SELECT filename, media_type, storage_key FROM reference_media WHERE id = ?", (ref_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Reference not found.")
    ref_dir = (DATA_DIR / "reference-media").resolve()
    target = (DATA_DIR / row["storage_key"]).resolve()
    try:
        target.relative_to(ref_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid storage path.") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Reference file missing from storage.")
    return FileResponse(
        target,
        media_type=row["media_type"],
        filename=row["filename"],
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.delete("/api/v1/references/{ref_id}", status_code=204)
def delete_reference_media(ref_id: str) -> Response:
    if not re.fullmatch(r"REF-[A-F0-9]{10}", ref_id):
        raise HTTPException(status_code=400, detail="Invalid reference ID.")
    with connect_db() as conn:
        row = conn.execute("SELECT storage_key FROM reference_media WHERE id = ?", (ref_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Reference not found.")
        ref_dir = (DATA_DIR / "reference-media").resolve()
        target = (DATA_DIR / row["storage_key"]).resolve()
        try:
            target.relative_to(ref_dir)
            target.unlink(missing_ok=True)
        except ValueError:
            pass
        conn.execute("DELETE FROM reference_media WHERE id = ?", (ref_id,))
    return Response(status_code=204)


@app.post("/api/v1/references/analyze-and-deliver", response_model=ReferenceAnalyzeResponse)
def analyze_references_endpoint(payload: ReferenceAnalyzeRequest) -> ReferenceAnalyzeResponse:
    _ensure_not_emergency_stopped()
    try:
        return analyze_and_deliver_references(
            payload=payload,
            data_dir=DATA_DIR,
            connect_db=connect_db,
            multimodal_invoke=_invoke_multimodal_gateway,
            audit_recorder=record_audit_event,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Self-Reflection & HITL Capability Evolution Loop
# ---------------------------------------------------------------------------


def _read_emergency_stop_flag() -> bool:
    with connect_db() as conn:
        return _read_emergency_stop(conn)[0]


@app.get("/api/v1/reflections/status")
def reflections_status() -> dict[str, Any]:
    return get_evolution_status(connect_db)


@app.post("/api/v1/reflections/run")
async def reflections_run(payload: ReflectionRunRequest) -> dict[str, Any]:
    use_model = payload.use_model and model_gateway.configured and not _read_emergency_stop_flag()
    result = run_self_reflection(
        trigger="manual" if not payload.task_id else f"manual:{payload.task_id}",
        task_id=payload.task_id,
        connect_db=connect_db,
        broker=get_tool_broker(),
        audit_recorder=record_audit_event,
        model_invoke=_invoke_model_gateway if use_model else None,
    )
    if result["proposals_created"]:
        await event_hub.broadcast({"type": "approval.created", "source": "self_reflection"})
    return result


@app.post("/api/v1/reflections/proposals/{proposal_id}/approve-and-apply", response_model=ImprovementProposalRecord)
async def reflections_approve_and_apply(proposal_id: str) -> ImprovementProposalRecord:
    try:
        record = approve_and_apply_proposal(
            proposal_id=proposal_id,
            connect_db=connect_db,
            broker=get_tool_broker(),
            emergency_stop_checker=lambda conn: _read_emergency_stop(conn)[0],
            audit_recorder=record_audit_event,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await event_hub.broadcast({"type": "approval.updated", "source": "self_reflection", "proposal_id": proposal_id})
    return record


@app.post("/api/v1/reflections/proposals/{proposal_id}/reject", response_model=ImprovementProposalRecord)
async def reflections_reject(proposal_id: str) -> ImprovementProposalRecord:
    try:
        record = reject_proposal(
            proposal_id=proposal_id,
            connect_db=connect_db,
            audit_recorder=record_audit_event,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await event_hub.broadcast({"type": "approval.updated", "source": "self_reflection", "proposal_id": proposal_id})
    return record


@app.delete("/api/v1/reflections/lessons/{lesson_id}", status_code=204)
def reflections_delete_lesson(lesson_id: str) -> Response:
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        cur = conn.execute("DELETE FROM reflection_lessons WHERE id = ?", (lesson_id,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    return Response(status_code=204)


@app.delete("/api/v1/reflections/custom-agents/{agent_id}", status_code=204)
def reflections_delete_custom_agent(agent_id: str) -> Response:
    with connect_db() as conn:
        ensure_reflection_tables(conn)
        cur = conn.execute("DELETE FROM custom_agents WHERE id = ?", (agent_id,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Custom agent not found.")
    return Response(status_code=204)
