from fastapi.testclient import TestClient

from mars_api import main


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
