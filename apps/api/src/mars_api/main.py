from __future__ import annotations

import asyncio
import hashlib
from hmac import compare_digest
from ipaddress import ip_address
import json
import os
import re
import sqlite3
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
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from mars_api.models import (
    GenerateRequest,
    GenerateResponse,
    ModelGateway,
    ModelNotConfiguredError,
    ModelProviderError,
    ModelStatus,
    TokenUsage,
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
        connection.execute("UPDATE tasks SET agent = 'Not assigned' WHERE agent = 'Supervisor'")


def row_to_task(row: sqlite3.Row) -> TaskRecord:
    return TaskRecord(**dict(row))


def row_to_project(row: sqlite3.Row) -> ProjectRecord:
    return ProjectRecord(**dict(row))


def row_to_memory(row: sqlite3.Row) -> MemoryRecord:
    return MemoryRecord(**dict(row))


def row_to_project_memory(row: sqlite3.Row) -> ProjectMemoryRecord:
    return ProjectMemoryRecord(**dict(row))


def row_to_approval_request(row: sqlite3.Row) -> ApprovalRequestRecord:
    return ApprovalRequestRecord(**dict(row))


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


app = FastAPI(
    title="M.A.R.S Local API",
    version="0.1.0",
    description="Loopback API contract for the M.A.R.S Experience Plane.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:1420",
        "http://localhost:1420",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ],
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


@app.get("/api/v1/approval-requests", response_model=list[ApprovalRequestRecord])
def list_approval_requests(limit: int = 100) -> list[ApprovalRequestRecord]:
    bounded_limit = max(1, min(limit, MAX_PENDING_APPROVAL_REQUESTS))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT id, title, detail, source, task_id, status, created_at, updated_at FROM approval_requests ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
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
            "SELECT id, title, detail, source, task_id, status, created_at, updated_at FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
        push_tokens = [
            subscription["expo_push_token"]
            for subscription in connection.execute("SELECT expo_push_token FROM push_subscriptions").fetchall()
        ]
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
            "SELECT id, title, detail, source, task_id, status, created_at, updated_at FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail="This approval request has already been resolved.")
        connection.execute(
            "UPDATE approval_requests SET status = ?, updated_at = ? WHERE id = ?",
            (decision, updated_at, approval_id),
        )
        resolved_row = connection.execute(
            "SELECT id, title, detail, source, task_id, status, created_at, updated_at FROM approval_requests WHERE id = ?",
            (approval_id,),
        ).fetchone()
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


@app.post("/api/v1/models/generate", response_model=GenerateResponse)
def generate_text(payload: GenerateRequest) -> GenerateResponse:
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Prompt must contain text.")
    request_id = "GEN-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    if payload.purpose == "voice" and not model_gateway.voice_configured:
        raise HTTPException(
            status_code=503,
            detail="No approved Voice Centre provider is enabled. Configure Gemini or enable the Groq fallback.",
        )
    if payload.purpose == "general" and not model_gateway.configured:
        raise HTTPException(
            status_code=503,
            detail="No enabled model provider is configured. Configure Gemini or NVIDIA, or enable a backend fallback.",
        )

    max_output_tokens = model_gateway.output_token_limit(payload.max_output_tokens)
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
            generate = model_gateway.generate_voice if payload.purpose == "voice" else model_gateway.generate
            result = generate(prompt, max_output_tokens, payload.response_schema)
        except ModelNotConfiguredError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "No approved Voice Centre provider is enabled. Configure Gemini or enable the Groq fallback."
                    if payload.purpose == "voice"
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
        if payload.response_schema is not None:
            try:
                structured_data = json.loads(result.text)
                Draft202012Validator(payload.response_schema).validate(structured_data)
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


@app.get("/api/v1/tasks", response_model=list[TaskRecord])
def list_tasks(limit: int = 50) -> list[TaskRecord]:
    bounded_limit = max(1, min(limit, 100))
    with connect_db() as connection:
        rows = connection.execute(
            "SELECT id, title, detail, status, agent, created_at FROM tasks ORDER BY created_at DESC LIMIT ?",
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
            "SELECT id, title, detail, status, agent, created_at FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return row_to_task(row)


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


@app.post("/api/v1/tasks", response_model=TaskRecord, status_code=201)
async def create_task(payload: TaskCreate) -> TaskRecord:
    objective = payload.objective.strip()
    if not objective:
        raise HTTPException(status_code=422, detail="Objective must contain text.")

    task = TaskRecord(
        id="TASK-" + uuid4().hex[:8].upper(),
        title=objective,
        detail="Saved locally. The execution engine is not connected in this phase.",
        status="queued",
        agent="Not assigned",
        created_at=datetime.now(UTC).isoformat(),
    )
    with connect_db() as connection:
        connection.execute(
            "INSERT INTO tasks (id, title, detail, status, agent, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (task.id, task.title, task.detail, task.status, task.agent, task.created_at),
        )
    await event_hub.broadcast({"type": "task.created", "task": task.model_dump()})
    return task


@app.post("/api/v1/tasks/{task_id}/cancel", response_model=TaskRecord)
async def cancel_task(task_id: str) -> TaskRecord:
    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT id, title, detail, status, agent, created_at FROM tasks WHERE id = ?",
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
        updated_row = connection.execute(
            "SELECT id, title, detail, status, agent, created_at FROM tasks WHERE id = ?",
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
