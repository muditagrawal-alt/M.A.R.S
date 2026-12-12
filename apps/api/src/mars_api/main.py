from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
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
load_dotenv(PROJECT_ROOT / ".env.local", override=False)
configured_data_dir = Path(os.getenv("MARS_DATA_DIR", "data")).expanduser()
DATA_DIR = configured_data_dir if configured_data_dir.is_absolute() else PROJECT_ROOT / configured_data_dir
DB_PATH = DATA_DIR / "mars-experience.sqlite3"


class TaskCreate(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)


class TaskRecord(BaseModel):
    id: str
    title: str
    detail: str
    status: Literal["queued", "running", "complete", "cancelled"]
    agent: str
    created_at: str


model_gateway = ModelGateway.from_env()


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


def row_to_task(row: sqlite3.Row) -> TaskRecord:
    return TaskRecord(**dict(row))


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
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mars-local-api", "version": app.version}


@app.get("/api/v1/models", response_model=ModelStatus)
def get_model_status() -> ModelStatus:
    today = datetime.now(UTC).date().isoformat()
    with connect_db() as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS requests, COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens
            FROM model_usage WHERE created_at >= ?
            """,
            (today,),
        ).fetchone()
    configured = model_gateway.configured
    return ModelStatus(
        provider="gemini",
        model=model_gateway.model,
        configured=configured,
        status="ready" if configured else "not_configured",
        max_output_tokens=model_gateway.max_output_tokens,
        requests_today=int(row["requests"]),
        input_tokens_today=int(row["input_tokens"]),
        output_tokens_today=int(row["output_tokens"]),
    )


@app.post("/api/v1/models/generate", response_model=GenerateResponse)
def generate_text(payload: GenerateRequest) -> GenerateResponse:
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Prompt must contain text.")
    request_id = "GEN-" + uuid4().hex[:12].upper()
    created_at = datetime.now(UTC).isoformat()
    try:
        result = model_gateway.generate(prompt, payload.max_output_tokens, payload.response_schema)
    except ModelNotConfiguredError as exc:
        raise HTTPException(
            status_code=503,
            detail="Gemini is not configured. Set GEMINI_API_KEY in the backend environment.",
        ) from exc
    except ModelProviderError as exc:
        raise HTTPException(status_code=502, detail="The model provider request failed.") from exc

    with connect_db() as connection:
        connection.execute(
            """
            INSERT INTO model_usage
                (request_id, provider, model, input_tokens, output_tokens, total_tokens, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                "gemini",
                model_gateway.model,
                result.usage.input_tokens,
                result.usage.output_tokens,
                result.usage.total_tokens,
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
        provider="gemini",
        model=model_gateway.model,
        text=result.text,
        structured_data=structured_data,
        usage=result.usage,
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
        agent="Supervisor",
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
    await event_hub.connect(socket)
    try:
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await event_hub.disconnect(socket)
