import httpx
from typer.testing import CliRunner

from mars_cli import main

runner = CliRunner()


def response(method, url, payload):
    return httpx.Response(200, json=payload, request=httpx.Request(method, url))


def test_status_calls_local_health_endpoint(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(method, url, {"service": "mars-local-api", "status": "ok"})

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["status"])

    assert result.exit_code == 0
    assert "mars-local-api" in result.stdout
    assert calls == [("GET", "http://127.0.0.1:8000/health")]


def test_task_add_posts_objective_to_local_api(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        return response(method, url, {"id": "TASK-1234ABCD", "title": "Review this project"})

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "add", "Review this project"])

    assert result.exit_code == 0
    assert "TASK-1234ABCD" in result.stdout
    assert calls == [
        ("POST", "http://127.0.0.1:8000/api/v1/tasks", {"objective": "Review this project"})
    ]


def test_task_list_displays_empty_state(monkeypatch):
    def fake_request(method, url, **kwargs):
        return response(method, url, [])

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "list"])

    assert result.exit_code == 0
    assert "No local tasks yet." in result.stdout


def test_task_inspect_fetches_and_displays_task_details(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(
            method,
            url,
            {
                "id": "TASK-1234ABCD",
                "title": "Review this project",
                "status": "queued",
                "agent": "Supervisor",
                "created_at": "2026-12-12T10:00:00+00:00",
                "detail": "Saved locally.",
            },
        )

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "inspect", "TASK-1234ABCD"])

    assert result.exit_code == 0
    assert "Review this project" in result.stdout
    assert "Saved locally." in result.stdout
    assert calls == [("GET", "http://127.0.0.1:8000/api/v1/tasks/TASK-1234ABCD")]
