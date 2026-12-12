import hashlib
import json
import os
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

from google import genai
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from mars_api import main
from mars_api import models as model_adapters
from mars_api import dev as api_dev
from mars_api.models import (
    GeminiProvider,
    GroqProvider,
    ModelGateway,
    ModelProviderError,
    NvidiaProvider,
    ProviderResult,
    TokenUsage,
)


def test_local_environment_loading_supports_env_and_preserves_local_precedence(tmp_path, monkeypatch):
    variable = "MARS_TEST_PROVIDER_ENV_VALUE"
    monkeypatch.delenv(variable, raising=False)
    (tmp_path / ".env.local").write_text(f"{variable}=from-local\n")
    (tmp_path / ".env").write_text(f"{variable}=from-env\n")

    main.load_api_environment(tmp_path)

    assert os.environ[variable] == "from-local"


def make_client(tmp_path, monkeypatch, client_address=("testclient", 50000)):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-test.sqlite3")
    return TestClient(main.app, client=client_address)


def test_health_reports_local_service(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "mars-local-api",
        "version": "0.1.0",
    }


def test_experience_registries_report_live_capability_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "model_gateway", ModelGateway(api_key=None, model="test-model"))
    monkeypatch.delenv("MARS_REMOTE_API_HOST", raising=False)
    monkeypatch.delenv("MARS_REMOTE_API_TOKEN", raising=False)
    with make_client(tmp_path, monkeypatch) as client:
        agents = client.get("/api/v1/agents").json()
        capabilities = client.get("/api/v1/capabilities").json()
        integrations = client.get("/api/v1/integrations").json()
        approvals = client.get("/api/v1/approvals").json()

    assert agents == {
        "state": "not_connected",
        "message": "No agent execution service is connected.",
        "items": [],
    }
    assert capabilities["state"] == "partial"
    assert {item["name"]: item["status"] for item in capabilities["items"]} == {
        "Local task intake": "available",
        "Model text generation": "not_configured",
        "Private remote API": "disabled",
        "Task execution": "not_connected",
        "Application integrations": "not_connected",
    }
    assert integrations["items"] == []
    assert "No external application connectors" in integrations["message"]
    assert approvals["items"] == []
    assert approvals["state"] == "partial"
    assert "records your decision" in approvals["message"]
    assert "does not execute an action" in approvals["message"]


def test_database_migration_removes_unassigned_supervisor_placeholder(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-test.sqlite3")
    main.initialize_db()
    with main.connect_db() as connection:
        connection.execute(
            "INSERT INTO tasks (id, title, detail, status, agent, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("TASK-LEGACY", "Old request", "Saved locally.", "queued", "Supervisor", "2026-12-12T00:00:00+00:00"),
        )

    main.initialize_db()

    with main.connect_db() as connection:
        agent = connection.execute("SELECT agent FROM tasks WHERE id = ?", ("TASK-LEGACY",)).fetchone()["agent"]
    assert agent == "Not assigned"


def test_logs_expose_saved_task_history_and_label_missing_execution_logs(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/tasks", json={"objective": "Review the project brief"})
        logs = client.get("/api/v1/logs?limit=1")

    assert created.status_code == 201
    assert logs.status_code == 200
    assert logs.json()["items"][0]["id"] == created.json()["id"]
    assert logs.json()["items"][0]["status"] == "queued"
    assert "Tool and execution logs are not available yet" in logs.json()["message"]


def test_projects_can_be_created_listed_and_archived(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post(
            "/api/v1/projects",
            json={"name": "  M.A.R.S research  ", "description": "  Project context  "},
        )
        project = created.json()
        listed = client.get("/api/v1/projects")
        inspected = client.get(f"/api/v1/projects/{project['id']}")
        archived = client.post(f"/api/v1/projects/{project['id']}/archive")
        listed_after_archive = client.get("/api/v1/projects")
        missing = client.post("/api/v1/projects/PROJ-UNKNOWN/archive")

    assert created.status_code == 201
    assert project["name"] == "M.A.R.S research"
    assert project["description"] == "Project context"
    assert project["status"] == "active"
    assert listed.json()[0]["id"] == project["id"]
    assert inspected.status_code == 200
    assert archived.json()["status"] == "archived"
    assert listed_after_archive.json()[0]["status"] == "archived"
    assert missing.status_code == 404


def test_personal_memories_can_be_created_listed_updated_and_deleted(tmp_path, monkeypatch):
    memory_id = "local-pref-001"
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/memories", json={"id": memory_id, "text": "  Keep updates concise.  "})
        listed = client.get("/api/v1/memories")
        retried = client.post("/api/v1/memories", json={"id": memory_id, "text": "Keep updates concise."})
        conflict = client.post("/api/v1/memories", json={"id": memory_id, "text": "Use long reports."})
        updated = client.patch(f"/api/v1/memories/{memory_id}", json={"text": "  Use short project updates.  "})
        deleted = client.delete(f"/api/v1/memories/{memory_id}")
        listed_after_delete = client.get("/api/v1/memories")
        missing = client.delete(f"/api/v1/memories/{memory_id}")

    assert created.status_code == 201
    assert created.json()["text"] == "Keep updates concise."
    assert created.json()["created_at"] == created.json()["updated_at"]
    assert listed.json()[0]["id"] == memory_id
    assert retried.status_code == 201
    assert retried.json()["id"] == memory_id
    assert conflict.status_code == 409
    assert updated.status_code == 200
    assert updated.json()["text"] == "Use short project updates."
    assert updated.json()["updated_at"] >= updated.json()["created_at"]
    assert deleted.status_code == 204
    assert listed_after_delete.json() == []
    assert missing.status_code == 404


def test_personal_memory_rejects_blank_and_oversized_preferences(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        blank = client.post("/api/v1/memories", json={"text": "   "})
        oversized = client.post("/api/v1/memories", json={"text": "x" * 2001})

    assert blank.status_code == 422
    assert blank.json()["detail"] == "Preference must contain text."
    assert oversized.status_code == 422


def test_project_files_are_stored_listed_downloaded_and_deleted_locally(tmp_path, monkeypatch):
    contents = b"Research notes for this project."
    with make_client(tmp_path, monkeypatch) as client:
        project = client.post("/api/v1/projects", json={"name": "Travel research"}).json()
        uploaded = client.post(
            f"/api/v1/projects/{project['id']}/files",
            files={"file": ("../../research-notes.txt", contents, "text/plain")},
        )
        record = uploaded.json()
        listed = client.get(f"/api/v1/projects/{project['id']}/files")
        downloaded = client.get(f"/api/v1/projects/{project['id']}/files/{record['id']}/download")
        deleted = client.delete(f"/api/v1/projects/{project['id']}/files/{record['id']}")
        listed_after_delete = client.get(f"/api/v1/projects/{project['id']}/files")
        missing = client.get(f"/api/v1/projects/{project['id']}/files/{record['id']}/download")

    assert uploaded.status_code == 201
    assert record["filename"] == "research-notes.txt"
    assert record["project_id"] == project["id"]
    assert record["size_bytes"] == len(contents)
    assert record["sha256"] == hashlib.sha256(contents).hexdigest()
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == record["id"]
    assert downloaded.status_code == 200
    assert downloaded.content == contents
    assert "research-notes.txt" in downloaded.headers["content-disposition"]
    assert deleted.status_code == 204
    assert listed_after_delete.json() == []
    assert missing.status_code == 404
    assert list((tmp_path / "project-files").glob("*")) == []


def test_project_files_enforce_file_type_size_and_project_ownership(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        project = client.post("/api/v1/projects", json={"name": "Writing"}).json()
        unsupported = client.post(
            f"/api/v1/projects/{project['id']}/files",
            files={"file": ("run.exe", b"not executable", "application/octet-stream")},
        )
        oversized = client.post(
            f"/api/v1/projects/{project['id']}/files",
            files={"file": ("large.txt", b"x" * (main.MAX_ATTACHMENT_BYTES + 1), "text/plain")},
        )
        missing_project = client.post(
            "/api/v1/projects/PROJ-MISSING/files",
            files={"file": ("note.txt", b"notes", "text/plain")},
        )

    assert unsupported.status_code == 415
    assert oversized.status_code == 413
    assert missing_project.status_code == 404


def test_project_memories_are_project_scoped_editable_and_deletable(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        project = client.post("/api/v1/projects", json={"name": "Research"}).json()
        other_project = client.post("/api/v1/projects", json={"name": "Writing"}).json()
        created = client.post(
            f"/api/v1/projects/{project['id']}/memories",
            json={"text": "  Compare energy storage options.  "},
        )
        record = created.json()
        listed = client.get(f"/api/v1/projects/{project['id']}/memories")
        other_list = client.get(f"/api/v1/projects/{other_project['id']}/memories")
        updated = client.patch(
            f"/api/v1/projects/{project['id']}/memories/{record['id']}",
            json={"text": "Compare sodium and lithium storage."},
        )
        wrong_project = client.patch(
            f"/api/v1/projects/{other_project['id']}/memories/{record['id']}",
            json={"text": "This must not move across projects."},
        )
        deleted = client.delete(f"/api/v1/projects/{project['id']}/memories/{record['id']}")
        listed_after_delete = client.get(f"/api/v1/projects/{project['id']}/memories")

    assert created.status_code == 201
    assert record["project_id"] == project["id"]
    assert record["text"] == "Compare energy storage options."
    assert listed.json() == [record]
    assert other_list.json() == []
    assert updated.status_code == 200
    assert updated.json()["text"] == "Compare sodium and lithium storage."
    assert wrong_project.status_code == 404
    assert deleted.status_code == 204
    assert listed_after_delete.json() == []


def test_project_memories_reject_blank_oversized_and_missing_project(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        project = client.post("/api/v1/projects", json={"name": "Research"}).json()
        blank = client.post(
            f"/api/v1/projects/{project['id']}/memories", json={"text": "   "}
        )
        oversized = client.post(
            f"/api/v1/projects/{project['id']}/memories", json={"text": "x" * 2001}
        )
        missing_project = client.post(
            "/api/v1/projects/PROJ-MISSING/memories", json={"text": "Notes"}
        )
        missing_list = client.get("/api/v1/projects/PROJ-MISSING/memories")

    assert blank.status_code == 422
    assert oversized.status_code == 422
    assert missing_project.status_code == 404
    assert missing_list.status_code == 404


def test_approval_requests_are_listed_and_can_be_approved_or_rejected(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        task = client.post("/api/v1/tasks", json={"objective": "Publish the report"}).json()
        created = client.post(
            "/api/v1/approval-requests",
            json={"title": "Publish report", "detail": "This action will share the report.", "source": "Supervisor", "task_id": task["id"]},
        )
        record = created.json()
        listed = client.get("/api/v1/approval-requests")
        approved = client.post(f"/api/v1/approval-requests/{record['id']}/approve")
        duplicate_decision = client.post(f"/api/v1/approval-requests/{record['id']}/reject")
        second = client.post("/api/v1/approval-requests", json={"title": "Delete draft"}).json()
        rejected = client.post(f"/api/v1/approval-requests/{second['id']}/reject")
        missing = client.post("/api/v1/approval-requests/APR-MISSING/approve")
        final_list = client.get("/api/v1/approval-requests")

    assert created.status_code == 201
    assert record["status"] == "pending"
    assert record["title"] == "Publish report"
    assert record["task_id"] == task["id"]
    assert listed.json()[0]["id"] == record["id"]
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert duplicate_decision.status_code == 409
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert missing.status_code == 404
    assert {entry["status"] for entry in final_list.json()} == {"approved", "rejected"}


def test_approval_requests_validate_title_and_task_reference(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        blank = client.post("/api/v1/approval-requests", json={"title": "   "})
        missing_task = client.post(
            "/api/v1/approval-requests",
            json={"title": "Approve", "task_id": "TASK-MISSING"},
        )

    assert blank.status_code == 422
    assert missing_task.status_code == 404


def test_expo_push_subscription_is_idempotent_and_can_be_removed(tmp_path, monkeypatch):
    expo_token = "ExponentPushToken[DeviceToken-1234567890]"
    with make_client(tmp_path, monkeypatch) as client:
        created = client.post("/api/v1/push-subscriptions", json={"expo_push_token": expo_token})
        refreshed = client.post("/api/v1/push-subscriptions", json={"expo_push_token": expo_token})
        removed = client.request("DELETE", "/api/v1/push-subscriptions", json={"expo_push_token": expo_token})
        removed_again = client.request("DELETE", "/api/v1/push-subscriptions", json={"expo_push_token": expo_token})
        invalid = client.post("/api/v1/push-subscriptions", json={"expo_push_token": "not-a-push-token"})

    assert created.status_code == 201
    assert created.json() == {"enabled": True}
    assert expo_token not in created.text
    assert refreshed.status_code == 201
    assert removed.status_code == 204
    assert removed_again.status_code == 204
    assert invalid.status_code == 422


def test_approval_push_contains_generic_notice_without_request_details(tmp_path, monkeypatch):
    expo_token = "ExponentPushToken[DeviceToken-1234567890]"
    sent_messages = []

    class FakePushResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return json.dumps({"data": [{"status": "ok", "id": "test-ticket"}]}).encode()

    def fake_urlopen(request, timeout):
        assert request.full_url == "https://exp.host/--/api/v2/push/send"
        assert timeout == 5
        sent_messages.extend(json.loads(request.data))
        return FakePushResponse()

    monkeypatch.setattr(main, "urlopen", fake_urlopen)
    with make_client(tmp_path, monkeypatch) as client:
        subscribed = client.post("/api/v1/push-subscriptions", json={"expo_push_token": expo_token})
        created = client.post(
            "/api/v1/approval-requests",
            json={"title": "Confidential approval title", "detail": "Confidential request details."},
        )

    assert subscribed.status_code == 201
    assert created.status_code == 201
    assert sent_messages == [{
        "to": expo_token,
        "title": "M.A.R.S approval waiting",
        "body": "Open M.A.R.S to review a request.",
        "sound": "default",
        "data": {"type": "approval.pending"},
    }]
    assert "Confidential" not in json.dumps(sent_messages)


def test_project_name_must_contain_text(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        blank = client.post("/api/v1/projects", json={"name": "   "})

    assert blank.status_code == 422
    assert blank.json()["detail"] == "Project name must contain text."


def test_task_attachments_are_type_checked_stored_and_listed_locally(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        task = client.post("/api/v1/tasks", json={"objective": "Review this document"}).json()
        uploaded = client.post(
            f"/api/v1/tasks/{task['id']}/attachments",
            files={"file": ("../../notes.txt", b"Private project notes", "text/plain")},
        )
        listed = client.get(f"/api/v1/tasks/{task['id']}/attachments")
        rejected = client.post(
            f"/api/v1/tasks/{task['id']}/attachments",
            files={"file": ("program.exe", b"not allowed", "application/octet-stream")},
        )

    assert uploaded.status_code == 201
    record = uploaded.json()
    assert record["filename"] == "notes.txt"
    assert record["task_id"] == task["id"]
    assert record["size_bytes"] == len(b"Private project notes")
    assert record["sha256"] == hashlib.sha256(b"Private project notes").hexdigest()
    stored_files = list((tmp_path / "attachments").glob("*"))
    assert len(stored_files) == 1
    assert stored_files[0].read_bytes() == b"Private project notes"
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [record["id"]]
    assert rejected.status_code == 415


def test_task_attachment_enforces_size_and_count_limits(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        task = client.post("/api/v1/tasks", json={"objective": "Review attachments"}).json()
        oversized = client.post(
            f"/api/v1/tasks/{task['id']}/attachments",
            files={"file": ("large.txt", b"x" * (main.MAX_ATTACHMENT_BYTES + 1), "text/plain")},
        )
        uploads = [
            client.post(
                f"/api/v1/tasks/{task['id']}/attachments",
                files={"file": (f"note-{index}.txt", f"note {index}".encode(), "text/plain")},
            )
            for index in range(main.MAX_ATTACHMENTS_PER_TASK)
        ]
        sixth = client.post(
            f"/api/v1/tasks/{task['id']}/attachments",
            files={"file": ("extra.txt", b"extra", "text/plain")},
        )

    assert oversized.status_code == 413
    assert all(response.status_code == 201 for response in uploads)
    assert sixth.status_code == 409


def test_remote_http_api_requires_a_bearer_token_and_keeps_loopback_access(tmp_path, monkeypatch):
    monkeypatch.delenv("MARS_REMOTE_API_TOKEN", raising=False)
    with make_client(tmp_path, monkeypatch, ("100.64.0.20", 50000)) as remote_client:
        disabled = remote_client.get("/health")
    assert disabled.status_code == 403
    assert disabled.json()["detail"] == "Remote API access is disabled."

    monkeypatch.setenv("MARS_REMOTE_API_TOKEN", "test-remote-token")
    with make_client(tmp_path, monkeypatch, ("100.64.0.20", 50000)) as remote_client:
        missing = remote_client.get("/health")
        invalid = remote_client.get("/health", headers={"Authorization": "Bearer wrong-token"})
        authorized = remote_client.get("/health", headers={"Authorization": "Bearer test-remote-token"})
    with make_client(tmp_path, monkeypatch) as loopback_client:
        local = loopback_client.get("/health")

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert authorized.status_code == 200
    assert local.status_code == 200
    assert "test-remote-token" not in authorized.text


def test_tailscale_serve_proxy_requires_bearer_token_even_when_upstream_is_loopback(tmp_path, monkeypatch):
    monkeypatch.setenv("MARS_REMOTE_API_TOKEN", "test-remote-token")
    with make_client(tmp_path, monkeypatch, ("127.0.0.1", 50000)) as proxied_client:
        missing = proxied_client.get("/health", headers={"Tailscale-User-Login": "user@example.com"})
        authorized = proxied_client.get(
            "/health",
            headers={
                "Tailscale-User-Login": "user@example.com",
                "Authorization": "Bearer test-remote-token",
            },
        )
        with pytest.raises(WebSocketDisconnect) as websocket_missing:
            with proxied_client.websocket_connect(
                "/ws", headers={"Tailscale-User-Login": "user@example.com"}
            ):
                pass
        with proxied_client.websocket_connect(
            "/ws",
            headers={
                "Tailscale-User-Login": "user@example.com",
                "Authorization": "Bearer test-remote-token",
            },
        ):
            pass

    assert missing.status_code == 401
    assert authorized.status_code == 200
    assert websocket_missing.value.code == 4401


def test_dev_launcher_rejects_non_tailscale_remote_binds_and_missing_tokens(monkeypatch):
    monkeypatch.setenv("MARS_REMOTE_API_HOST", "192.168.1.10")
    monkeypatch.setenv("MARS_REMOTE_API_TOKEN", "test-token")
    with pytest.raises(ValueError, match="Tailscale IPv4"):
        api_dev.main()

    monkeypatch.setenv("MARS_REMOTE_API_HOST", "100.100.1.2")
    monkeypatch.delenv("MARS_REMOTE_API_TOKEN", raising=False)
    with pytest.raises(ValueError, match="MARS_REMOTE_API_TOKEN"):
        api_dev.main()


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
    assert status.json()["daily_token_limit"] == 100_000
    assert status.json()["tokens_remaining_today"] == 100_000
    assert unavailable.status_code == 503
    assert "No enabled model provider" in unavailable.json()["detail"]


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


def test_voice_generation_uses_gemini_even_when_nvidia_is_general_primary(tmp_path, monkeypatch):
    class FakeProvider:
        def __init__(self, text):
            self.text = text
            self.calls = []

        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            self.calls.append((prompt, model, max_output_tokens))
            return ProviderResult(text=self.text, usage=TokenUsage(total_tokens=4))

    nvidia = FakeProvider("NVIDIA response")
    gemini = FakeProvider("Gemini response")
    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(
            api_key=None,
            model="nvidia-model",
            provider=nvidia,
            primary_provider_name="nvidia",
            nvidia_model="nvidia-model",
            gemini_model="gemini-model",
            gemini_provider=gemini,
        ),
    )

    with make_client(tmp_path, monkeypatch) as client:
        response = client.post(
            "/api/v1/models/generate",
            json={"prompt": "A message the user submitted.", "purpose": "voice"},
        )

    assert response.status_code == 200
    assert response.json()["provider"] == "gemini"
    assert response.json()["text"] == "Gemini response"
    assert gemini.calls == [("A message the user submitted.", "gemini-model", 1024)]
    assert nvidia.calls == []


def test_voice_generation_requires_gemini_or_enabled_groq(tmp_path, monkeypatch):
    class ForbiddenProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise AssertionError("NVIDIA must not receive explicit Voice Centre prompts.")

    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(
            api_key=None,
            provider=ForbiddenProvider(),
            primary_provider_name="nvidia",
            gemini_provider=None,
            nvidia_model="nvidia-model",
            gemini_configured=False,
        ),
    )

    with make_client(tmp_path, monkeypatch) as client:
        response = client.post(
            "/api/v1/models/generate",
            json={"prompt": "A message the user submitted.", "purpose": "voice"},
        )

    assert response.status_code == 503
    assert response.json()["detail"] == "No approved Voice Centre provider is enabled. Configure Gemini or enable the Groq fallback."


def test_voice_generation_can_use_an_enabled_groq_fallback(tmp_path, monkeypatch):
    class FakeProvider:
        def __init__(self, text):
            self.text = text
            self.calls = []

        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            self.calls.append((prompt, model, max_output_tokens))
            return ProviderResult(text=self.text, usage=TokenUsage(total_tokens=4))

    nvidia = FakeProvider("NVIDIA response")
    groq = FakeProvider("Groq response")
    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(
            api_key=None,
            provider=nvidia,
            primary_provider_name="nvidia",
            fallback_provider=groq,
            fallback_model="groq-model",
            fallback_enabled=True,
            gemini_provider=None,
        ),
    )

    with make_client(tmp_path, monkeypatch) as client:
        response = client.post(
            "/api/v1/models/generate",
            json={"prompt": "A message the user submitted.", "purpose": "voice"},
        )

    assert response.status_code == 200
    assert response.json()["provider"] == "groq"
    assert response.json()["text"] == "Groq response"
    assert groq.calls == [("A message the user submitted.", "groq-model", 1024)]
    assert nvidia.calls == []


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


def test_model_generation_reports_connection_failures_without_provider_details(tmp_path, monkeypatch):
    class OfflineProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise ModelProviderError("private upstream response", retryable=True)

    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(api_key="fake-key", provider=OfflineProvider()),
    )
    with make_client(tmp_path, monkeypatch) as client:
        response = client.post("/api/v1/models/generate", json={"prompt": "Hello"})

    assert response.status_code == 503
    assert response.json()["detail"] == "Could not connect to the model provider. Check network access from the MARS host and try again."
    assert "private upstream response" not in response.text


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
        def __init__(self, api_key, http_options):
            calls.append({"api_key": api_key, "retry_attempts": http_options.retry_options.attempts})
            self.interactions = FakeInteractions()

    monkeypatch.setattr(genai, "Client", FakeClient)

    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    result = GeminiProvider("fake-key").generate("Explain the API.", "test-model", 96, schema)

    assert result.text == "Generated text."
    assert result.usage == TokenUsage(input_tokens=3, output_tokens=5, total_tokens=8)
    assert calls == [
        {"api_key": "fake-key", "retry_attempts": 2},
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


def test_gemini_adapter_marks_sdk_connection_failures_as_retryable(monkeypatch):
    class APIConnectionError(Exception):
        pass

    class FakeInteractions:
        def create(self, **kwargs):
            raise APIConnectionError()

    class FakeClient:
        def __init__(self, api_key, http_options):
            self.interactions = FakeInteractions()

    monkeypatch.setattr(genai, "Client", FakeClient)

    with pytest.raises(ModelProviderError) as error:
        GeminiProvider("fake-key").generate("hello", "test-model", 8)

    assert error.value.status_code is None
    assert error.value.retryable is True


def test_groq_adapter_uses_openai_compatible_json_schema_and_usage(monkeypatch):
    calls = []
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}

    def fake_urlopen(request, timeout):
        calls.append((request, timeout, json.loads(request.data)))
        response = {
            "choices": [{"message": {"content": '{"ok":true}'}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9},
        }
        return BytesIO(json.dumps(response).encode("utf-8"))

    monkeypatch.setattr(model_adapters, "urlopen", fake_urlopen)
    result = GroqProvider("fake-groq-key").generate("Return JSON.", "groq-model", 80, schema)

    request, timeout, body = calls[0]
    assert request.full_url == GroqProvider.endpoint
    assert request.get_header("Authorization") == "Bearer fake-groq-key"
    assert timeout == 45
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "mars_response", "strict": True, "schema": schema},
    }
    assert result.text == '{"ok":true}'
    assert result.usage == TokenUsage(input_tokens=7, output_tokens=2, total_tokens=9)


def test_groq_rate_limit_exposes_retry_after_without_provider_details(monkeypatch):
    def rate_limited(request, timeout):
        raise HTTPError(request.full_url, 429, "rate limit", {"Retry-After": "3"}, None)

    monkeypatch.setattr(model_adapters, "urlopen", rate_limited)
    with pytest.raises(ModelProviderError) as error:
        GroqProvider("fake-groq-key").generate("Hello", "groq-model", 80)

    assert error.value.status_code == 429
    assert error.value.retry_after == 3
    assert error.value.retryable is True
    assert "fake-groq-key" not in str(error.value)


def test_gateway_uses_opt_in_fallback_only_for_retryable_primary_failures():
    class PrimaryProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise ModelProviderError("temporary issue", status_code=503, retryable=True)

    class FallbackProvider:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            self.calls.append((prompt, model, max_output_tokens))
            return ProviderResult(text="Fallback answer.", usage=TokenUsage(total_tokens=6))

    fallback = FallbackProvider()
    disabled = ModelGateway(
        api_key=None,
        model="primary-model",
        provider=PrimaryProvider(),
        fallback_provider=fallback,
        fallback_model="groq-model",
        fallback_enabled=False,
    )
    with pytest.raises(ModelProviderError):
        disabled.generate("hello")
    assert fallback.calls == []

    enabled = ModelGateway(
        api_key=None,
        model="primary-model",
        provider=PrimaryProvider(),
        fallback_provider=fallback,
        fallback_model="groq-model",
        fallback_enabled=True,
    )
    result = enabled.generate("hello")
    assert result.text == "Fallback answer."
    assert result.provider == "groq"
    assert result.model == "groq-model"
    assert fallback.calls == [("hello", "groq-model", 1024)]


def test_gateway_does_not_fallback_after_non_retryable_primary_error():
    class PrimaryProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise ModelProviderError("invalid credentials", status_code=401, retryable=False)

    class FallbackProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise AssertionError("Fallback must not run for an authentication failure.")

    gateway = ModelGateway(
        api_key=None,
        provider=PrimaryProvider(),
        fallback_provider=FallbackProvider(),
        fallback_model="groq-model",
        fallback_enabled=True,
    )
    with pytest.raises(ModelProviderError) as error:
        gateway.generate("hello")

    assert error.value.status_code == 401


def test_gateway_environment_configures_fallback_but_keeps_it_opt_in(monkeypatch):
    monkeypatch.delenv("MARS_PRIMARY_PROVIDER", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("MARS_NVIDIA_MODEL", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("MARS_GEMINI_MODEL", "primary-model")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setenv("MARS_GROQ_MODEL", "fallback-model")
    monkeypatch.setenv("MARS_ENABLE_PROVIDER_FALLBACK", "false")
    monkeypatch.setenv("MARS_MAX_OUTPUT_TOKENS", "512")
    monkeypatch.setenv("MARS_DAILY_TOKEN_LIMIT", "12000")

    gateway = ModelGateway.from_env()

    assert gateway.configured is True
    assert gateway.model == "primary-model"
    assert gateway.max_output_tokens == 512
    assert gateway.daily_token_limit == 12_000
    assert gateway.fallback_enabled is False
    assert gateway.providers_status()[1].configured is True
    assert gateway.providers_status()[1].enabled is False

    monkeypatch.setenv("MARS_ENABLE_PROVIDER_FALLBACK", "true")
    enabled_gateway = ModelGateway.from_env()
    assert enabled_gateway.fallback_enabled is True
    assert enabled_gateway.providers_status()[1].enabled is True


def test_nvidia_nim_adapter_uses_openai_compatible_endpoint_and_json_schema(monkeypatch):
    calls = []
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}

    def fake_urlopen(request, timeout):
        calls.append((request, timeout, json.loads(request.data)))
        response = {
            "choices": [{"message": {"content": '{"ok":true}'}}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11},
        }
        return BytesIO(json.dumps(response).encode("utf-8"))

    monkeypatch.setattr(model_adapters, "urlopen", fake_urlopen)
    result = NvidiaProvider("fake-nvidia-key").generate("Return JSON.", "meta/test-model", 80, schema)

    request, timeout, body = calls[0]
    assert request.full_url == NvidiaProvider.endpoint
    assert request.get_header("Authorization") == "Bearer fake-nvidia-key"
    assert timeout == 45
    assert body["model"] == "meta/test-model"
    assert body["stream"] is False
    assert body["response_format"]["json_schema"]["schema"] == schema
    assert result.text == '{"ok":true}'
    assert result.usage == TokenUsage(input_tokens=8, output_tokens=3, total_tokens=11)


def test_nvidia_is_only_selected_when_explicitly_configured_in_environment(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-nvidia-key")
    monkeypatch.setenv("MARS_PRIMARY_PROVIDER", "nvidia")
    monkeypatch.setenv("MARS_NVIDIA_MODEL", "meta/test-model")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("MARS_GROQ_MODEL", raising=False)

    gateway = ModelGateway.from_env()
    statuses = {provider.provider: provider for provider in gateway.providers_status()}

    assert gateway.active_provider == "nvidia"
    assert gateway.active_model == "meta/test-model"
    assert isinstance(gateway.provider, NvidiaProvider)
    assert statuses["nvidia"].configured is True
    assert statuses["nvidia"].enabled is True
    assert statuses["gemini"].configured is True
    assert statuses["gemini"].enabled is False


def test_nvidia_api_key_alone_does_not_route_voice_messages_to_nvidia(monkeypatch):
    monkeypatch.delenv("MARS_PRIMARY_PROVIDER", raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-nvidia-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("MARS_GROQ_MODEL", raising=False)

    gateway = ModelGateway.from_env()
    statuses = {provider.provider: provider for provider in gateway.providers_status()}

    assert gateway.configured is False
    assert gateway.provider is None
    assert gateway.active_provider == "gemini"
    assert statuses["nvidia"].configured is True
    assert statuses["nvidia"].enabled is False


def test_generation_enforces_daily_token_allowance_before_provider_call(tmp_path, monkeypatch):
    class CountingProvider:
        def __init__(self):
            self.calls = 0

        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            self.calls += 1
            return ProviderResult(
                text="Answer.",
                usage=TokenUsage(input_tokens=3, output_tokens=2, total_tokens=5),
            )

    provider = CountingProvider()
    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(
            api_key="fake-key",
            model="test-model",
            max_output_tokens=10,
            daily_token_limit=19,
            provider=provider,
        ),
    )
    with make_client(tmp_path, monkeypatch) as client:
        first = client.post("/api/v1/models/generate", json={"prompt": "hello"})
        second = client.post("/api/v1/models/generate", json={"prompt": "hello"})
        status = client.get("/api/v1/models")

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.headers["retry-after"]
    assert provider.calls == 1
    assert status.json()["tokens_today"] == 5
    assert status.json()["tokens_remaining_today"] == 14


def test_generation_estimates_usage_when_provider_omits_token_counts(tmp_path, monkeypatch):
    class NoUsageProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            return ProviderResult(text="Answer.", usage=TokenUsage())

    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(
            api_key="fake-key",
            model="test-model",
            max_output_tokens=4,
            daily_token_limit=50,
            provider=NoUsageProvider(),
        ),
    )
    with make_client(tmp_path, monkeypatch) as client:
        generated = client.post("/api/v1/models/generate", json={"prompt": "abc"})
        status = client.get("/api/v1/models")

    assert generated.status_code == 200
    assert generated.json()["usage_estimated"] is True
    assert generated.json()["usage"] == {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7}
    assert status.json()["tokens_today"] == 7


def test_api_surfaces_provider_retry_after_without_leaking_error(tmp_path, monkeypatch):
    class RateLimitedProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            raise ModelProviderError(
                "private provider error",
                status_code=429,
                retry_after=3,
                retryable=True,
            )

    monkeypatch.setattr(
        main,
        "model_gateway",
        ModelGateway(api_key="fake-key", provider=RateLimitedProvider()),
    )
    with make_client(tmp_path, monkeypatch) as client:
        response = client.post("/api/v1/models/generate", json={"prompt": "hello"})

    assert response.status_code == 429
    assert response.headers["retry-after"] == "3"
    assert "private" not in response.text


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
    assert created.json()["agent"] == "Not assigned"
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
