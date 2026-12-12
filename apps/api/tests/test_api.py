from types import SimpleNamespace

from google import genai
from fastapi.testclient import TestClient

from mars_api import main
from mars_api.models import GeminiProvider, ModelGateway, ProviderResult, TokenUsage


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-test.sqlite3")
    return TestClient(main.app)


def test_health_reports_local_service(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "mars-local-api",
        "version": "0.1.0",
    }


def test_model_status_reports_unconfigured_without_exposing_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "model_gateway", ModelGateway(api_key=None, model="test-model"))
    with make_client(tmp_path, monkeypatch) as client:
        status = client.get("/api/v1/models")
        unavailable = client.post("/api/v1/models/generate", json={"prompt": "Hello"})

    assert status.status_code == 200
    assert status.json()["provider"] == "gemini"
    assert status.json()["model"] == "test-model"
    assert status.json()["status"] == "not_configured"
    assert status.json()["configured"] is False
    assert unavailable.status_code == 503
    assert "GEMINI_API_KEY" in unavailable.json()["detail"]


def test_model_generation_uses_provider_and_records_token_usage(tmp_path, monkeypatch):
    class FakeProvider:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            self.calls.append((prompt, model, max_output_tokens))
            return ProviderResult(
                text="A concise answer.",
                usage=TokenUsage(input_tokens=8, output_tokens=4, total_tokens=12),
            )

    provider = FakeProvider()
    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(api_key="fake-key", model="fake-model", max_output_tokens=128, provider=provider),
    )
    with make_client(tmp_path, monkeypatch) as client:
        generated = client.post(
            "/api/v1/models/generate",
            json={"prompt": "  Explain task planning.  ", "max_output_tokens": 256},
        )
        status = client.get("/api/v1/models")

    assert generated.status_code == 200
    assert generated.json()["text"] == "A concise answer."
    assert generated.json()["usage"] == {"input_tokens": 8, "output_tokens": 4, "total_tokens": 12}
    assert provider.calls == [("Explain task planning.", "fake-model", 128)]
    assert status.json()["configured"] is True
    assert status.json()["requests_today"] == 1
    assert status.json()["input_tokens_today"] == 8
    assert status.json()["output_tokens_today"] == 4
    assert "fake-key" not in str(status.json())
    with main.connect_db() as connection:
        usage_columns = {row["name"] for row in connection.execute("PRAGMA table_info(model_usage)")}
    assert "prompt" not in usage_columns
    assert "response" not in usage_columns


def test_model_generation_rejects_blank_prompt_and_hides_provider_errors(tmp_path, monkeypatch):
    class FailingProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise RuntimeError("sensitive provider detail")

    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(api_key="fake-key", provider=FailingProvider()),
    )
    with make_client(tmp_path, monkeypatch) as client:
        blank = client.post("/api/v1/models/generate", json={"prompt": "   "})
        failed = client.post("/api/v1/models/generate", json={"prompt": "Hello"})

    assert blank.status_code == 422
    assert failed.status_code == 502
    assert failed.json()["detail"] == "The model provider request failed."
    assert "sensitive" not in failed.text


def test_gemini_adapter_uses_stateless_interactions_and_reads_usage(monkeypatch):
    calls = []

    class FakeInteractions:
        def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                output_text="Generated text.",
                usage=SimpleNamespace(total_input_tokens=3, total_output_tokens=5, total_tokens=8),
            )

    class FakeClient:
        def __init__(self, api_key):
            calls.append({"api_key": api_key})
            self.interactions = FakeInteractions()

    monkeypatch.setattr(genai, "Client", FakeClient)

    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    result = GeminiProvider("fake-key").generate("Explain the API.", "test-model", 96, schema)

    assert result.text == "Generated text."
    assert result.usage == TokenUsage(input_tokens=3, output_tokens=5, total_tokens=8)
    assert calls == [
        {"api_key": "fake-key"},
        {
            "model": "test-model",
            "input": "Explain the API.",
            "generation_config": {"max_output_tokens": 96},
            "store": False,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": schema,
            },
        },
    ]


def test_structured_generation_validates_provider_output(tmp_path, monkeypatch):
    class StructuredProvider:
        def __init__(self):
            self.text = '{"interaction_type":"action"}'
            self.schemas = []

        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            self.schemas.append(response_schema)
            return ProviderResult(
                text=self.text,
                usage=TokenUsage(input_tokens=2, output_tokens=3, total_tokens=5),
            )

    schema = {
        "type": "object",
        "properties": {"interaction_type": {"type": "string", "enum": ["conversation", "action"]}},
        "required": ["interaction_type"],
        "additionalProperties": False,
    }
    provider = StructuredProvider()
    monkeypatch.setattr(main, "model_gateway", ModelGateway(api_key="fake-key", provider=provider))
    with make_client(tmp_path, monkeypatch) as client:
        valid = client.post(
            "/api/v1/models/generate",
            json={"prompt": "Classify this request.", "response_schema": schema},
        )

    assert valid.status_code == 200
    assert valid.json()["structured_data"] == {"interaction_type": "action"}
    assert provider.schemas == [schema]

    provider.text = '{"interaction_type":"unknown"}'
    with make_client(tmp_path, monkeypatch) as client:
        invalid = client.post(
            "/api/v1/models/generate",
            json={"prompt": "Classify this request.", "response_schema": schema},
        )
    assert invalid.status_code == 502
    assert invalid.json()["detail"] == "Structured model output did not match the requested schema."


def test_structured_generation_rejects_invalid_or_remote_schemas(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "model_gateway", ModelGateway(api_key=None))
    with make_client(tmp_path, monkeypatch) as client:
        invalid = client.post(
            "/api/v1/models/generate",
            json={"prompt": "Classify this request.", "response_schema": {"type": "not-a-schema-type"}},
        )
        remote_ref = client.post(
            "/api/v1/models/generate",
            json={
                "prompt": "Classify this request.",
                "response_schema": {"$ref": "https://example.com/schema.json"},
            },
        )

    assert invalid.status_code == 422
    assert remote_ref.status_code == 422


def test_task_create_and_list_persist_in_local_database(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/tasks", json={"objective": "  Review the project brief  "})
        listed = client.get("/api/v1/tasks")

    assert created.status_code == 201
    assert created.json()["title"] == "Review the project brief"
    assert created.json()["status"] == "queued"
    assert "not connected" in created.json()["detail"]
    assert listed.status_code == 200
    assert [task["id"] for task in listed.json()] == [created.json()["id"]]


def test_task_rejects_blank_objective(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        response = client.post("/api/v1/tasks", json={"objective": "   "})

    assert response.status_code == 422
    assert response.json()["detail"] == "Objective must contain text."


def test_task_can_be_inspected_and_unknown_ids_return_not_found(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/tasks", json={"objective": "Review this project"})
        inspected = client.get(f"/api/v1/tasks/{created.json()['id']}")
        missing = client.get("/api/v1/tasks/TASK-MISSING")

    assert inspected.status_code == 200
    assert inspected.json() == created.json()
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Task not found."


def test_queued_task_can_be_cancelled_and_cancellation_is_idempotent(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/tasks", json={"objective": "Prepare a draft"}).json()
        cancelled = client.post(f"/api/v1/tasks/{created['id']}/cancel")
        repeated = client.post(f"/api/v1/tasks/{created['id']}/cancel")
        inspected = client.get(f"/api/v1/tasks/{created['id']}")

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["detail"] == "Cancelled by user before execution."
    assert repeated.json() == cancelled.json()
    assert inspected.json() == cancelled.json()


def test_task_cancellation_returns_not_found_or_conflict_when_unavailable(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/tasks", json={"objective": "Prepare a draft"}).json()
        with main.connect_db() as connection:
            connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (created["id"],))
        running = client.post(f"/api/v1/tasks/{created['id']}/cancel")
        missing = client.post("/api/v1/tasks/TASK-MISSING/cancel")

    assert running.status_code == 409
    assert running.json()["detail"] == "Only queued tasks can be cancelled."
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Task not found."


def test_task_created_event_is_sent_to_connected_websocket(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        with client.websocket_connect("/ws") as socket:
            response = client.post("/api/v1/tasks", json={"objective": "Create a local preview"})
            event = socket.receive_json()

    assert response.status_code == 201
    assert event["type"] == "task.created"
    assert event["task"]["id"] == response.json()["id"]


def test_task_cancelled_event_is_sent_to_connected_websocket(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/tasks", json={"objective": "Create a local preview"}).json()
        with client.websocket_connect("/ws") as socket:
            response = client.post(f"/api/v1/tasks/{created['id']}/cancel")
            event = socket.receive_json()

    assert response.status_code == 200
    assert event["type"] == "task.updated"
    assert event["task"]["status"] == "cancelled"


def test_cors_allows_local_tauri_origin(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        response = client.options(
            "/api/v1/tasks",
            headers={
                "Origin": "tauri://localhost",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "tauri://localhost"
